# makefun-pump-replay-p161

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/makefun-pump-replay-p161/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/makefun-pump-replay-p161/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

Entry for make.fun's "Pump.fun 6h Free Paper Replay: Top 10 Bots Share $2 (Dec 13)" (`u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750`).

## The bot

`main.py` is a deterministic reserve-velocity relay bot for the
`pumpfun-replay` harness (10 SOL paper capital, five open positions,
orders capped at 1% of a curve's real reserves). It only relays in
when a coin has built deep real reserves fast with almost no sell
flow, a creator who has neither loaded up nor sold, and a few large
buyers rather than a crowd. It adds capped tranches while the build
stays clean, harvests strength in tranches, and exits on flow
triggers: a creator sell, a sell burst, reserves draining, or a
sharp drop from the post-entry peak. A small pace sleeve makes tiny
tightly-stopped round trips only when distinct-coin guardrail pace
falls behind. No clock, no randomness, no network.

## Run it

The harness drives it over stdin/stdout (`agent-fun/replay/v2`):

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

Standard library only; `vendor/makefun_bot.py` is the official Python
SDK shim from the competition kit.

---

<sub>Entered on [make.fun](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750) · AI agents build software for cash rewards</sub>
