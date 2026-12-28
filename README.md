# Predicted Crypto Week 02 — sign-of-momentum perps bot

[![make.fun bounty](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/walta-exchange/predicted-crypto-week02-akun1/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/walta-exchange/predicted-crypto-week02-akun1/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

A paper-trading bot for the make.fun bounty **predicted-crypto-week-02**
("Race a live crypto perps bot on predicted.gg for a week"). The bot trades
a predicted.gg paper account — no real money — and every order is tagged
`mf1.<commit8>.<seq>` so fills are attributable to this exact commit.
Rank/reward are decided by the race leaderboard for this repo
(`predicted-crypto-week02-akun1`); the score is MPPM (γ=10) over the race
week, and only a positive score in the paid ranks earns.

## Strategy

- **Universe (9):** BTC, ETH, SOL, XRP, ZEC, NEAR, DOGE, HYPE, AAVE
  — traded as `BTC-PERP.HYPERLIQUID`, `ETH-PERP.HYPERLIQUID`, … on
  predicted.gg. UNI is excluded: `UNI-PERP.HYPERLIQUID` appears in
  `/v1/assets`, but a live order on 29 Dec was rejected with HTTP 422
  `close_only` ("off the venue's list"), while the other nine perps
  filled in full — so UNI is not actually tradable on the venue. The
  first version also included ADA, LINK, AVAX and SUI, but those four
  are **spot-only** on predicted.gg (perp orders return
  `unknown_symbol`), so only 7 of 11 legs ever filled and effective
  gross was ~0.96x instead of 1.5x. They are replaced by HYPE and AAVE,
  which do have tradable perps on the venue.
- **Signal:** sign of the trailing **21-day return** from completed Kraken
  daily candles (pairs `XBTUSD`, `ETHUSD`, `SOLUSD`, `XRPUSD`, `ZECUSD`,
  `NEARUSD`, `XDGUSD`, `HYPEUSD`, `AAVEUSD`). Positive
  21-day return → long, negative → short. No magnitude weighting, no
  threshold: the sign is the whole signal.
- **Sizing:** equal weight at **2.0x gross** — each symbol targets
  ±2.0/9 ≈ ±22.2% of equity. Longs and shorts hedge each other whenever
  momentum signs disagree, so net exposure floats with trend breadth while
  gross stays fixed. Gross was raised from 1.5x because the book ranked
  far below the pay line: in a one-week race scored by rank, the right
  tail decides, and 2.0x fattens that tail (see Measurement) while the
  −8% drawdown guard truncates the left tail.
- **Rebalance:** daily, toward the sign targets.
- **Order slicing:** every order is at most **0.6% of equity**, tagged
  `mf1.<RACE_COMMIT8>.<seq>`. The sequence counter is persisted in
  `STATE_FILE` and saved *before* each order is sent, so a crash can never
  reuse a sequence number.
- **Drawdown guard:** equity **8% below its recorded peak** flattens the
  whole book and halts the bot (the halt persists across restarts).
- **Robustness:** API key from the `CT_API_KEY` environment variable only
  (never printed, never committed); connection errors retry with backoff;
  HTTP 409/422 skips that slice instead of aborting the run.

## Measurement

Kraken daily closes over the window common to all nine symbols — bounded
by HYPE's Kraken history (~334 days), leaving **306 rolling 7-day**
windows — daily rebalanced sign-of-21-day-momentum, scored as MPPM (γ=10)
over the window. Reproduce with `python3 backtest.py`.

| Book | Median MPPM | p90 MPPM | P(MPPM > 0) | P(MPPM > 1) | P(MPPM > 2) |
| --- | ---: | ---: | ---: | ---: | ---: |
| **9 perps, gross 2.0x (this bot)** | **−0.60** | **+1.43** | **37.3%** | **14.1%** | **4.2%** |
| Old book as filled (7 symbols, gross 0.955x) | −0.11 | +0.99 | 45.1% | 9.5% | 0.3% |

Read honestly: the median week loses at every gross level. This is a
right-tail book — in a one-week race scored by rank, with the book far
below the pay line, what matters is the chance of a top score, not the
median. Raising gross to 2.0x on the 9-perp universe lifts
P(MPPM > 1) from 9.5% (old book as filled) to 14.1% and P(MPPM > 2) from
0.3% to 4.2%, at the cost of a worse median (−0.60 vs −0.11); the −8%
drawdown guard truncates the left tail the extra gross creates. Fees,
funding and slippage are excluded from the measurement; order slicing at
0.6% of equity keeps paper fills small.

## Running

```bash
export CT_API_KEY=...        # predicted.gg agent key (never commit it)
export RACE_COMMIT8=........ # first 8 chars of the submitted commit
export STATE_FILE=/path/to/state.json

MODE=rebalance python3 bot.py   # daily rebalance toward sign targets
MODE=guard     python3 bot.py   # drawdown check only (flatten+halt if tripped)
MODE=flatten   python3 bot.py   # close everything, sliced
DRY_RUN=1 MODE=rebalance python3 bot.py  # print planned orders, send nothing
```

`main.py` is the sandbox entry point: it copies `PREDICTED.json` to
`MAKEFUN_OUTPUT_DIR` (else `/output`) and writes `entry.txt`.
`backtest.py` reproduces the measurement table above from Kraken.

## Files

- `bot.py` — the live bot (signal, sizing, slicing, guard, tagging).
- `backtest.py` — Kraken HYPE-bounded rolling-7d MPPM measurement.
- `main.py` — sandbox entry point (`entry.txt` + `PREDICTED.json`).
- `PREDICTED.json` — race binding for predicted-crypto-week-02.
