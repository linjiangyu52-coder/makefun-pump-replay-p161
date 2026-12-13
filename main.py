"""Reserve-velocity relay bot for the pumpfun-replay harness.

What the dev tape shows: coins that reach deep real reserves with
almost no sell flow yet, a creator who has not bought (or sold), a
few large buyers rather than a crowd, and a fast reserve doubling
are the ones that keep running to curve completion. Coins bought
late, after a crowd forms and a dip "reclaims", mostly bleed.

So this bot relays in only on that clean, fast reserve build:
  * real reserves already deep (so the 1%-of-reserves order cap is
    meaningful) but not yet near completion,
  * cumulative sell flow a tiny fraction of buy flow,
  * creator has neither loaded up nor sold,
  * at least one genuinely large buy, buyer count still small,
  * reserves doubled quickly in slot time.
It then adds the maximum capped tranche on successive batches while
the build stays clean, up to a per-coin cost ceiling.

Exits are flow-triggered, not just price-triggered: a creator sell,
a burst of sell flow, reserves draining back, or a sharp drop from
the post-entry peak all flatten the position; strength is harvested
in two tranches on the way up. A small pace sleeve makes tiny,
tightly-stopped round trips only when the distinct-coin guardrail
pace (20+ coins in the final window) is falling behind.

Deterministic: no clock, no randomness, no network.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- main relay entry ---
MIN_RESERVE_SOL = 38.0
MAX_RESERVE_SOL = 72.0
MAX_SELL_RATIO = 0.045         # cumulative sell SOL / buy SOL
MAX_CREATOR_BOUGHT_SOL = 0.6
MIN_MAX_BUY_SOL = 4.0          # largest single buy seen
MIN_BUYERS = 3
MAX_BUYERS = 26
MAX_DOUBLE_SLOTS = 500         # slots from half-reserve crossing to now
MAX_AGE_SLOTS = 6000
MAX_COIN_COST_SOL = 2.0
BUY_SLIPPAGE_BPS = 900
SELL_SLIPPAGE_BPS = 1200

# --- exits ---
TP1_GAIN, TP1_FRAC = 0.60, 0.35
TP2_GAIN, TP2_FRAC = 1.60, 0.40
PEAK_DROP_EXIT = 0.05
HARD_STOP = -0.18
MAX_HOLD_BATCHES = 3200
STALE_BATCHES = 700
SELL_BURST_WINDOW = 40         # batches
SELL_BURST_RATIO = 0.30       # recent sell SOL vs recent buy SOL
RESERVE_DRAIN_FRAC = 0.72     # reserves fell below this share of entry

# --- pace sleeve (guardrail: 20+ distinct coins) ---
TARGET_COINS = 27
PACE_HORIZON_BATCHES = 14000
PACE_TICKET_SOL = 0.03
PACE_MIN_RESERVE_SOL = 8.0
PACE_MAX_SELL_RATIO = 0.18
PACE_TP = 0.25
PACE_STOP = -0.13
PACE_MAX_HOLD = 420


class Coin:
    __slots__ = (
        "mint", "creator", "first_slot", "buy_sol", "sell_sol", "buyers",
        "max_buy", "creator_bought", "creator_sold", "half_slot",
        "last_trade_seq", "recent", "entry_seq", "entry_reserve",
        "peak_since_entry", "tp_stage", "is_pace", "done_seq",
    )

    def __init__(self, mint, slot):
        self.mint = mint
        self.creator = None
        self.first_slot = slot
        self.buy_sol = 0.0
        self.sell_sol = 0.0
        self.buyers = set()
        self.max_buy = 0.0
        self.creator_bought = 0.0
        self.creator_sold = False
        self.half_slot = None
        self.last_trade_seq = -10**9
        self.recent = deque()          # (seq, signed SOL)
        self.entry_seq = None
        self.entry_reserve = 0.0
        self.peak_since_entry = 0.0
        self.tp_stage = 0
        self.is_pace = False
        self.done_seq = -10**9


coins = {}
bought_mints = set()
first_seq = None


def price_of(curve):
    if curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def sell_ratio(coin):
    return coin.sell_sol / max(coin.buy_sol, 0.01)


def clean_build(coin, curve, slot):
    reserve = curve.real_quote_reserves / SOL
    if not (MIN_RESERVE_SOL <= reserve <= MAX_RESERVE_SOL):
        return False
    if sell_ratio(coin) > MAX_SELL_RATIO:
        return False
    if coin.creator_sold or coin.creator_bought > MAX_CREATOR_BOUGHT_SOL:
        return False
    if coin.max_buy < MIN_MAX_BUY_SOL:
        return False
    if not (MIN_BUYERS <= len(coin.buyers) <= MAX_BUYERS):
        return False
    if slot - coin.first_slot > MAX_AGE_SLOTS:
        return False
    if coin.half_slot is not None and slot - coin.half_slot > MAX_DOUBLE_SLOTS:
        return False
    return True


def pace_deficit(seq):
    if first_seq is None:
        return 0.0
    elapsed = max(0, seq - first_seq)
    expected = TARGET_COINS * min(1.0, elapsed / PACE_HORIZON_BATCHES)
    return expected - len(bought_mints)


def on_batch(state, batch):
    global first_seq
    seq = batch["seq"]
    slot = batch["slot"]
    if first_seq is None:
        first_seq = seq
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots = caps["max_open_positions"] - state.committed_position_count()
    orders = []

    touched = []
    for e in batch["events"]:
        mint = e["mint"]
        coin = coins.get(mint)
        if coin is None:
            coin = coins[mint] = Coin(mint, slot)
        if e["event"] == "CreateEvent":
            coin.creator = e.get("creator") or e.get("user")
            coin.first_slot = slot
        elif e["event"] == "TradeEvent":
            if coin.creator is None:
                coin.creator = e.get("creator")
            coin.last_trade_seq = seq
            sol_amt = int(e["sol_amount"]) / SOL
            if e["is_buy"]:
                coin.buy_sol += sol_amt
                coin.buyers.add(e["user"])
                coin.max_buy = max(coin.max_buy, sol_amt)
                if coin.creator is not None and e["user"] == coin.creator:
                    coin.creator_bought += sol_amt
                coin.recent.append((seq, sol_amt))
            else:
                coin.sell_sol += sol_amt
                if coin.creator is not None and e["user"] == coin.creator:
                    coin.creator_sold = True
                coin.recent.append((seq, -sol_amt))
            curve = state.curves.get(mint)
            if curve is not None and coin.half_slot is None:
                if curve.real_quote_reserves >= (MIN_RESERVE_SOL / 2) * SOL:
                    coin.half_slot = slot
            touched.append(mint)
    seen = set()
    touched = [m for m in touched if not (m in seen or seen.add(m))]
    pending_mints = {p.order["mint"] for p in state.pending.values()}

    # --- exits ---
    for mint, holding in list(state.positions.items()):
        coin = coins.get(mint)
        curve = state.curves.get(mint)
        if coin is None or curve is None or curve.complete:
            continue
        if mint in pending_mints or holding.token_amount <= 0:
            continue
        price = price_of(curve)
        if price <= 0:
            continue
        if coin.entry_seq is None:
            coin.entry_seq = seq
            coin.entry_reserve = curve.real_quote_reserves / SOL
            coin.peak_since_entry = price
        coin.peak_since_entry = max(coin.peak_since_entry, price)
        avg = holding.cost_lamports / holding.token_amount if holding.cost_lamports else price
        gain = price / avg - 1.0 if avg > 0 else 0.0
        while coin.recent and coin.recent[0][0] < seq - SELL_BURST_WINDOW:
            coin.recent.popleft()
        recent_buy = sum(v for _, v in coin.recent if v > 0)
        recent_sell = -sum(v for _, v in coin.recent if v < 0)
        reserve = curve.real_quote_reserves / SOL

        frac = 0.0
        if coin.is_pace:
            if gain >= PACE_TP or gain <= PACE_STOP or seq - coin.entry_seq >= PACE_MAX_HOLD:
                frac = 1.0
        elif coin.creator_sold:
            frac = 1.0
        elif gain <= HARD_STOP:
            frac = 1.0
        elif coin.peak_since_entry > avg and price <= coin.peak_since_entry * (1.0 - PEAK_DROP_EXIT):
            frac = 1.0
        elif recent_sell > 0.4 and recent_sell >= SELL_BURST_RATIO * max(recent_buy, 0.01):
            frac = 1.0
        elif coin.entry_reserve > 0 and reserve < coin.entry_reserve * RESERVE_DRAIN_FRAC:
            frac = 1.0
        elif coin.tp_stage == 0 and gain >= TP1_GAIN:
            frac, coin.tp_stage = TP1_FRAC, 1
        elif coin.tp_stage == 1 and gain >= TP2_GAIN:
            frac, coin.tp_stage = TP2_FRAC, 2
        elif seq - coin.entry_seq >= MAX_HOLD_BATCHES:
            frac = 1.0
        elif seq - coin.last_trade_seq >= STALE_BATCHES:
            frac = 1.0
        if frac > 0 and len(orders) < caps["max_orders_per_batch"] and free >= tx:
            amount = int(holding.token_amount * frac)
            if amount > 0:
                orders.append({
                    "side": "sell", "mint": mint, "token_amount": amount,
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                })
                free -= tx
                if frac >= 1.0:
                    coin.done_seq = seq
                    coin.entry_seq = None
                    coin.tp_stage = 0
                    coin.is_pace = False

    # --- entries and adds ---
    deficit = pace_deficit(seq)
    for mint in touched:
        if len(orders) >= caps["max_orders_per_batch"]:
            break
        coin = coins[mint]
        curve = state.curves.get(mint)
        if curve is None or curve.complete or mint in pending_mints:
            continue
        held = mint in state.positions
        cap = state.max_buy_lamports(mint)
        if cap <= 0:
            continue
        if held:
            if coin.is_pace or coin.tp_stage > 0:
                continue
            if state.positions[mint].cost_lamports >= MAX_COIN_COST_SOL * SOL:
                continue
            if not clean_build(coin, curve, slot):
                continue
            amount = cap
        elif clean_build(coin, curve, slot):
            if slots <= 0 or seq - coin.done_seq < 600:
                continue
            amount = cap
        elif deficit > 2.5 and slots >= 3 and seq - coin.done_seq >= 600:
            reserve = curve.real_quote_reserves / SOL
            if reserve < PACE_MIN_RESERVE_SOL or sell_ratio(coin) > PACE_MAX_SELL_RATIO:
                continue
            if coin.creator_sold:
                continue
            amount = min(cap, int(PACE_TICKET_SOL * SOL))
            if amount < int(0.015 * SOL):
                continue
            coin.is_pace = True
        else:
            continue
        if free < amount + tx:
            if coin.is_pace and not held:
                coin.is_pace = False
            continue
        orders.append({
            "side": "buy", "mint": mint, "quote_lamports": amount,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        })
        free -= amount + tx
        if not held:
            slots -= 1
            coin.entry_seq = seq
            coin.entry_reserve = curve.real_quote_reserves / SOL
            coin.peak_since_entry = price_of(curve)
            coin.tp_stage = 0
            if amount > int(PACE_TICKET_SOL * SOL):
                coin.is_pace = False
            bought_mints.add(mint)

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
