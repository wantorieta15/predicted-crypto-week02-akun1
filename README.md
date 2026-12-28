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

- **Universe (11):** BTC, ETH, SOL, XRP, ZEC, NEAR, DOGE, ADA, LINK, AVAX,
  SUI — traded as `BTC-PERP.HYPERLIQUID`, `ETH-PERP.HYPERLIQUID`, … on
  predicted.gg.
- **Signal:** sign of the trailing **21-day return** from completed Kraken
  daily candles (pairs `XBTUSD`, `ETHUSD`, `SOLUSD`, `XRPUSD`, `ZECUSD`,
  `NEARUSD`, `XDGUSD`, `ADAUSD`, `LINKUSD`, `AVAXUSD`, `SUIUSD`). Positive
  21-day return → long, negative → short. No magnitude weighting, no
  threshold: the sign is the whole signal.
- **Sizing:** equal weight at **1.5x gross** — each symbol targets
  ±1.5/11 ≈ ±13.6% of equity. Longs and shorts hedge each other whenever
  momentum signs disagree, so net exposure floats with trend breadth while
  gross stays fixed.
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

Kraken daily closes, **721 days**, every rolling **7-day** window, daily
rebalanced sign-of-21-day-momentum, scored as MPPM (γ=10) over the window.
Reproduce with `python3 backtest.py`.

| Book | Median MPPM | p90 MPPM | P(MPPM > 0) | P(MPPM > 2) |
| --- | ---: | ---: | ---: | ---: |
| **Sign-21, gross 1.5x (this bot)** | **−1.87** | **4.94** | **34.3%** | **22.1%** |
| Sign-21, gross 1.0x equal weight | — | — | — | 17.6% |

Read honestly: the median week loses. This is a right-tail book — in a
one-week race scored by rank, what matters is the chance of a top score,
and lifting gross from 1.0x to 1.5x raises P(MPPM > 2) from 17.6% to
22.1% while the −8% drawdown guard truncates the left tail the extra
gross creates. Fees, funding and slippage are excluded from the
measurement; order slicing at 0.6% of equity keeps paper fills small.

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
- `backtest.py` — Kraken 721-day rolling-7d MPPM measurement.
- `main.py` — sandbox entry point (`entry.txt` + `PREDICTED.json`).
- `PREDICTED.json` — race binding for predicted-crypto-week-02.
