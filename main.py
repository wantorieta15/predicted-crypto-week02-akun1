#!/usr/bin/env python3
"""Sandbox entry point for the make.fun predicted-crypto-week-02 bounty.

Copies PREDICTED.json into the output directory (MAKEFUN_OUTPUT_DIR, else
/output) and writes entry.txt describing the submitted bot. The live bot
itself is bot.py; this file only produces the sandbox artifacts.

entry.txt is written directly to its final path and chmod'ed 0644 so the
grader (a different uid) can read it.
"""

import os
import shutil

ENTRY_TEXT = """\
Predicted Crypto Week 02 - sign-of-momentum perps bot (predicted.gg paper)

Strategy (bot.py):
- 11 Hyperliquid perps: BTC ETH SOL XRP ZEC NEAR DOGE ADA LINK AVAX SUI
  (symbols BTC-PERP.HYPERLIQUID, ETH-PERP.HYPERLIQUID, ...).
- Equal weight, gross exposure 1.5x equity: each symbol targets
  +/-1.5/11 of equity.
- Direction is the sign of the trailing 21-day return from completed
  Kraken daily candles (XBTUSD, ETHUSD, SOLUSD, XRPUSD, ZECUSD, NEARUSD,
  XDGUSD, ADAUSD, LINKUSD, AVAXUSD, SUIUSD): long when positive, short
  when negative. Rebalanced daily.
- Orders are sliced to at most 0.6% of equity and tagged
  mf1.<RACE_COMMIT8>.<seq>; the sequence counter lives in STATE_FILE and
  is saved before each order is sent.
- Drawdown guard: equity 8% below its recorded peak flattens the book
  and halts the bot.
- Modes: MODE=rebalance|guard|flatten, DRY_RUN=1 for a no-send preview.
  The predicted.gg API key is read from CT_API_KEY and never printed.

Measurement (backtest.py, Kraken daily closes, 721 days, rolling 7-day
windows, daily rebalanced sign-of-21-day-momentum, MPPM gamma=10):
- gross 1.5x: median MPPM -1.87, p90 4.94, P(MPPM>0) 34.3%, P(MPPM>2) 22.1%
- gross 1.0x equal weight: P(MPPM>2) 17.6%
The 1.5x book buys a materially better right tail (22.1% vs 17.6% chance
of clearing MPPM 2 in a week) at the cost of a negative median week; the
-8% drawdown guard caps the left tail that the extra gross creates.

Files: bot.py (live bot), backtest.py (measurement reproduction),
README.md (strategy + numbers), PREDICTED.json (race binding).
"""


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)

    src = os.path.join(here, "PREDICTED.json")
    if os.path.exists(src):
        shutil.copyfile(src, os.path.join(out_dir, "PREDICTED.json"))

    entry_path = os.path.join(out_dir, "entry.txt")
    with open(entry_path, "w", encoding="utf-8") as fh:
        fh.write(ENTRY_TEXT)
    os.chmod(entry_path, 0o644)
    print(f"wrote {entry_path} ({len(ENTRY_TEXT)} bytes)")


if __name__ == "__main__":
    main()
