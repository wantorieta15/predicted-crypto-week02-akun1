#!/usr/bin/env python3
"""Reproduce the README measurement from Kraken daily closes.

Method
------
* Universe: BTC ETH SOL XRP ZEC NEAR DOGE ADA LINK AVAX SUI (Kraken spot
  pairs XBTUSD, ETHUSD, SOLUSD, XRPUSD, ZECUSD, NEARUSD, XDGUSD, ADAUSD,
  LINKUSD, AVAXUSD, SUIUSD), daily closes, last 721 completed days common
  to all eleven series.
* Every rolling 7-day window: each day the book holds equal weight at the
  chosen gross, direction = sign of the trailing 21-day return known at
  the previous close (no lookahead), rebalanced daily.
* Window score is MPPM with gamma=10 over the 7 daily portfolio returns:
  the certainty-equivalent return  [mean((1+r)^(1-gamma))]^(1/(1-gamma)) - 1,
  expressed in percent. Fees, funding and slippage are excluded.

Reference numbers (README): gross 1.5 median MPPM -1.87, p90 4.94,
P(MPPM>0) 34.3%, P(MPPM>2) 22.1%; gross 1.0 P(MPPM>2) 17.6%. Small drift
is expected as the 721-day window rolls forward.
"""

import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PAIRS = {
    "BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD", "XRP": "XRPUSD",
    "ZEC": "ZECUSD", "NEAR": "NEARUSD", "DOGE": "XDGUSD", "ADA": "ADAUSD",
    "LINK": "LINKUSD", "AVAX": "AVAXUSD", "SUI": "SUIUSD",
}
DAYS = 721
WINDOW = 7
MOMENTUM = 21
GAMMA = 10.0


def http_json(url, retries=4):
    req = urllib.request.Request(
        url, headers={"Accept": "application/json",
                      "User-Agent": "predicted-crypto-week02-backtest/1.0"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)


def kraken_closes(pair, need):
    """Daily closes by timestamp; pages with `since` until `need` days."""
    by_ts = {}
    since = int(time.time()) - (need + 60) * 86400
    today = datetime.now(timezone.utc).date()
    while len(by_ts) < need + MOMENTUM + WINDOW:
        url = (f"https://api.kraken.com/0/public/OHLC"
               f"?pair={pair}&interval=1440&since={since}")
        data = http_json(url)
        if data.get("error"):
            raise SystemExit(f"Kraken error for {pair}: {data['error']}")
        result = data.get("result") or {}
        candles = next((v for k, v in result.items()
                        if k != "last" and isinstance(v, list)), [])
        if not candles:
            break
        newest = since
        for candle in candles:
            ts = int(candle[0])
            newest = max(newest, ts)
            if datetime.fromtimestamp(ts, timezone.utc).date() < today:
                by_ts[ts] = float(candle[4])  # completed days only
        if newest <= since:
            break
        since = newest
        time.sleep(0.3)  # stay polite with the public endpoint
    return by_ts


def aligned_closes():
    series = {base: kraken_closes(pair, DAYS) for base, pair in PAIRS.items()}
    common = sorted(set.intersection(*(set(s) for s in series.values())))
    common = common[-DAYS:]
    if len(common) < DAYS:
        print(f"warning: only {len(common)} common days available")
    return {base: [series[base][ts] for ts in common] for base in PAIRS}, len(common)


def daily_portfolio_returns(closes, gross):
    """Return for day t (t>=1) using signs known at close t-1."""
    bases = list(closes)
    n = len(closes[bases[0]])
    out = [None] * n
    for t in range(MOMENTUM + 1, n):
        total = 0.0
        for base in bases:
            c = closes[base]
            sign = 1.0 if c[t - 1] >= c[t - 1 - MOMENTUM] else -1.0
            total += sign * (c[t] / c[t - 1] - 1.0)
        out[t] = gross * total / len(bases)
    return out


def mppm(returns, gamma=GAMMA):
    """Certainty-equivalent return in percent, gamma risk aversion."""
    mean_pow = sum((1.0 + r) ** (1.0 - gamma) for r in returns) / len(returns)
    return 100.0 * (mean_pow ** (1.0 / (1.0 - gamma)) - 1.0)


def percentile(sorted_vals, q):
    if not sorted_vals:
        return float("nan")
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def summarise(label, scores):
    s = sorted(scores)
    p_pos = 100.0 * sum(1 for v in s if v > 0) / len(s)
    p_two = 100.0 * sum(1 for v in s if v > 2) / len(s)
    print(f"{label}: windows={len(s)} median MPPM {percentile(s, 0.50):+.2f} "
          f"p90 {percentile(s, 0.90):+.2f} P(MPPM>0) {p_pos:.1f}% "
          f"P(MPPM>2) {p_two:.1f}%")


def main():
    closes, days = aligned_closes()
    print(f"Kraken daily closes: {days} common completed days, "
          f"{len(closes)} symbols, rolling {WINDOW}d windows, "
          f"sign of {MOMENTUM}d momentum, MPPM gamma={GAMMA:g}")
    for gross in (1.5, 1.0):
        daily = daily_portfolio_returns(closes, gross)
        scores = []
        for start in range(MOMENTUM + 1, days - WINDOW + 1):
            window = daily[start:start + WINDOW]
            if all(r is not None for r in window):
                scores.append(mppm(window))
        summarise(f"gross {gross:.1f}x", scores)
    print("reference (README): gross 1.5 median -1.87 p90 4.94 "
          "P>0 34.3% P>2 22.1%; gross 1.0 P>2 17.6%")


if __name__ == "__main__":
    main()
