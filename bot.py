#!/usr/bin/env python3
"""Sign-of-21-day-momentum crypto perps bot for predicted.gg (paper).

Strategy
--------
Nine Hyperliquid perps on predicted.gg (BTC, ETH, SOL, XRP, ZEC, NEAR,
DOGE, HYPE, AAVE). UNI is excluded: UNI-PERP.HYPERLIQUID appears in
``/v1/assets``, but a live order on 29 Dec was rejected with HTTP 422
``close_only`` ("off the venue's list"), while the other nine perps
filled in full. ADA, LINK, AVAX and SUI are spot-only on predicted.gg
(orders came back ``unknown_symbol``), so in the earlier universe only
7 of 11 legs ever filled and effective gross was ~0.96x instead of 1.5x.
Equal weight, gross exposure 2.0x equity: each symbol's target is
+2.0/9 = +22.2% of equity when its trailing 21-day return (from
completed Kraken daily candles) is positive and -22.2% when it is
negative: a pure long/short sign-of-momentum book, rebalanced daily.

Safety rails
------------
* Every order is sliced to at most 0.6% of equity.
* Every order carries the tag ``mf1.<RACE_COMMIT8>.<seq>`` where ``seq`` is a
  persistent counter in STATE_FILE, incremented and saved to disk *before*
  the order is sent, so a crash can never reuse a sequence number.
* Drawdown guard: equity 8% below its recorded peak flattens the book and
  halts the bot (the halt flag persists in STATE_FILE).
* The API key comes from the CT_API_KEY environment variable and is never
  printed. Connection errors are retried with backoff; HTTP 409/422
  responses skip that slice instead of aborting the run.

Modes (MODE env var or first CLI argument): rebalance | guard | flatten.
DRY_RUN=1 prints the planned orders and sends nothing.
"""

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

SYMBOLS = ["BTC", "ETH", "SOL", "XRP", "ZEC", "NEAR",
           "DOGE", "HYPE", "AAVE"]

# Kraken spot pairs used only as the daily-close signal source.
KRAKEN_PAIRS = {
    "BTC": "XBTUSD",
    "ETH": "ETHUSD",
    "SOL": "SOLUSD",
    "XRP": "XRPUSD",
    "ZEC": "ZECUSD",
    "NEAR": "NEARUSD",
    "DOGE": "XDGUSD",
    "HYPE": "HYPEUSD",
    "AAVE": "AAVEUSD",
}

GROSS = 2.0                 # total gross exposure, multiple of equity
MOMENTUM_DAYS = 21          # trailing return window for the sign signal
MAX_SLICE_FRAC = 0.006      # one order <= 0.6% of equity
DRAWDOWN_LIMIT = 0.08       # flatten + halt at -8% from peak equity
MIN_TRADE_FRAC = 0.001      # ignore target drifts below 0.1% of equity
MAX_SLICES_PER_SYMBOL = 60  # hard cap per symbol per run

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KRAKEN_BASE = "https://api.kraken.com/0/public/OHLC"
STATE_FILE = os.environ.get(
    "STATE_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json"),
)
DRY_RUN = os.environ.get("DRY_RUN", "") == "1"
ORDER_DELAY_SEC = float(os.environ.get("ORDER_DELAY_SEC", "0.2"))


def perp_symbol(base):
    return base + "-PERP.HYPERLIQUID"


def log(msg):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {msg}", flush=True)


# --------------------------------------------------------------------------
# Persistent state: sequence counter, peak equity, halt flag
# --------------------------------------------------------------------------

def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    state.setdefault("seq", 0)
    state.setdefault("peak_equity", 0.0)
    state.setdefault("halted", False)
    return state


def save_state(state):
    directory = os.path.dirname(os.path.abspath(STATE_FILE))
    os.makedirs(directory, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(STATE_FILE, 0o600)


# --------------------------------------------------------------------------
# HTTP with connection retries
# --------------------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body


def http_json(method, url, payload=None, headers=None, retries=4):
    """JSON request; retries connection errors and 5xx with backoff."""
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": "predicted-crypto-week02-bot/1.0"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    last_exc = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace") if exc.fp else ""
            if exc.code >= 500 and attempt < retries - 1:
                last_exc = ApiError(exc.code, body)
                time.sleep(2 ** attempt)
                continue
            raise ApiError(exc.code, body) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise
    raise last_exc  # pragma: no cover - loop always returns or raises


# --------------------------------------------------------------------------
# predicted.gg API (key from env, never printed)
# --------------------------------------------------------------------------

def api_headers():
    key = os.environ.get("CT_API_KEY", "")
    if not key:
        raise SystemExit("CT_API_KEY env var is required (never hard-code it)")
    return {"Authorization": "Bearer " + key}


def _to_number(val):
    """float for int/float/numeric-string values (API sends '100000'), else None."""
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip().replace(",", "").removeprefix("$"))
        except ValueError:
            return None
    return None


def _first_number(obj, keys):
    if isinstance(obj, dict):
        for key in keys:
            found = _to_number(obj.get(key))
            if found is not None:
                return found
        for val in obj.values():
            found = _first_number(val, keys)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for val in obj:
            found = _first_number(val, keys)
            if found is not None:
                return found
    return None


def fetch_equity():
    # Account shape: {cash: '100000', domains: [{domain: 'crypto',
    # domain_equity: '100000'}, ...]}. Prefer the crypto/perp domain's
    # domain_equity, then cash, then a plain equity field.
    data = http_json("GET", API_BASE + "/v1/account", headers=api_headers())
    equity = None
    if isinstance(data, dict):
        domains = data.get("domains")
        if isinstance(domains, list):
            for needle in ("crypto", "perp"):
                for row in domains:
                    if not isinstance(row, dict):
                        continue
                    if needle in str(row.get("domain", "")).lower():
                        equity = _to_number(row.get("domain_equity"))
                        if equity is not None and equity > 0:
                            break
                        equity = None
                if equity is not None:
                    break
        if equity is None:
            equity = _to_number(data.get("cash"))
            if equity is not None and equity <= 0:
                equity = None
    if equity is None:
        equity = _first_number(data, ["equity", "equity_usd", "account_value",
                                       "portfolio_value", "balance_usd", "balance"])
    if equity is None or equity <= 0:
        raise SystemExit(f"could not read a positive equity from account response: {data!r:.300}")
    return equity


def fetch_positions():
    """Return {perp_symbol: signed notional USD} for open positions."""
    data = http_json("GET", API_BASE + "/v1/positions", headers=api_headers())
    rows = data
    if isinstance(data, dict):
        for key in ("positions", "data", "items", "results"):
            if isinstance(data.get(key), list):
                rows = data[key]
                break
        else:
            rows = [data] if data.get("symbol") else []
    positions = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        symbol = row.get("symbol") or row.get("instrument") or row.get("market")
        if not symbol:
            continue
        notional = None
        for key in ("notional_usd", "signed_notional", "market_value_usd",
                    "market_value", "value_usd", "exposure_usd"):
            notional = _to_number(row.get(key))  # items send market_value as string
            if notional is not None:
                break
        if notional is None:
            qty = _first_number(row, ["quantity", "qty", "size", "amount", "contracts"])
            price = _first_number(row, ["mark_price", "price", "current_price", "entry_price"])
            if qty is not None and price is not None:
                notional = qty * price
        if notional is None:
            continue
        side = str(row.get("side", "")).lower()
        if side in ("short", "sell") and notional > 0:
            notional = -notional
        positions[symbol] = positions.get(symbol, 0.0) + notional
    return positions


def send_order(state, sym, side, chunk):
    """Send one slice. The seq is persisted BEFORE the request goes out."""
    commit8 = os.environ.get("RACE_COMMIT8", "").strip()
    if len(commit8) != 8:
        raise SystemExit("RACE_COMMIT8 env var must be the 8-char submitted commit")
    state["seq"] = int(state.get("seq", 0)) + 1
    seq = state["seq"]
    save_state(state)  # persist first: a crash must never reuse this seq
    tag = f"mf1.{commit8}.{seq}"
    payload = {"client_order_id": tag, "symbol": sym, "asset_class": "crypto", "side": side, "type": "market", "notional": f"{chunk:.2f}", "time_in_force": "gtc"}
    if DRY_RUN:
        log(f"DRY_RUN order {tag} {side} {sym} ${chunk:,.2f}")
        return True
    try:
        resp = http_json("POST", API_BASE + "/v1/orders", payload=payload,
                         headers=api_headers())
    except ApiError as exc:
        if exc.status in (409, 422):
            log(f"skip {tag} {side} {sym} ${chunk:,.2f}: HTTP {exc.status}")
            return False
        raise
    order_id = ""
    if isinstance(resp, dict):
        order_id = str(resp.get("id") or resp.get("order_id") or "")
    log(f"order {tag} {side} {sym} ${chunk:,.2f} accepted {order_id}".rstrip())
    if ORDER_DELAY_SEC > 0:
        time.sleep(ORDER_DELAY_SEC)
    return True


# --------------------------------------------------------------------------
# Kraken daily signal
# --------------------------------------------------------------------------

def kraken_daily_closes(pair):
    """Completed daily closes (oldest first) from Kraken public OHLC."""
    url = f"{KRAKEN_BASE}?pair={pair}&interval=1440"
    data = http_json("GET", url)
    if data.get("error"):
        raise SystemExit(f"Kraken error for {pair}: {data['error']}")
    result = data.get("result") or {}
    candles = None
    for key, val in result.items():
        if key != "last" and isinstance(val, list):
            candles = val
            break
    if not candles:
        raise SystemExit(f"Kraken returned no candles for {pair}")
    today_utc = datetime.now(timezone.utc).date()
    closes = []
    for candle in candles:
        # candle: [time, open, high, low, close, vwap, volume, count]
        ts = int(candle[0])
        if datetime.fromtimestamp(ts, timezone.utc).date() >= today_utc:
            continue  # today's candle is still forming; use completed days only
        closes.append(float(candle[4]))
    return closes


def momentum_signs():
    """{base: +1/-1} from the sign of the trailing 21-day return."""
    signs = {}
    for base in SYMBOLS:
        closes = kraken_daily_closes(KRAKEN_PAIRS[base])
        if len(closes) <= MOMENTUM_DAYS:
            raise SystemExit(f"not enough Kraken history for {base}: {len(closes)} days")
        ret = closes[-1] / closes[-1 - MOMENTUM_DAYS] - 1.0
        signs[base] = 1 if ret >= 0 else -1
        log(f"signal {base}: 21d return {ret:+.2%} -> {'LONG' if signs[base] > 0 else 'SHORT'}")
    return signs


# --------------------------------------------------------------------------
# Trading logic
# --------------------------------------------------------------------------

def trade_toward(state, equity, positions, targets):
    """Slice every symbol from its current notional toward its target."""
    max_slice = MAX_SLICE_FRAC * equity
    min_trade = MIN_TRADE_FRAC * equity
    sent = skipped = 0
    for symbol in sorted(set(targets) | set(positions)):
        delta = targets.get(symbol, 0.0) - positions.get(symbol, 0.0)
        if abs(delta) < min_trade:
            continue
        side = "buy" if delta > 0 else "sell"
        remaining = abs(delta)
        slices = 0
        while remaining >= min_trade and slices < MAX_SLICES_PER_SYMBOL:
            slice_usd = min(max_slice, remaining)
            if send_order(state, symbol, side, slice_usd):
                sent += 1
            else:
                skipped += 1
            remaining -= slice_usd
            slices += 1
        log(f"{symbol}: delta ${delta:+,.2f} in {slices} slice(s) of <= ${max_slice:,.2f}")
    log(f"done: {sent} order(s) sent, {skipped} skipped (409/422)")
    return sent


def update_peak_and_check_guard(state, equity):
    """Record peak equity; return True when the -8% guard has tripped."""
    if equity > float(state.get("peak_equity", 0.0)):
        state["peak_equity"] = equity
        save_state(state)
    peak = float(state["peak_equity"])
    drawdown = equity / peak - 1.0 if peak > 0 else 0.0
    log(f"equity ${equity:,.2f} peak ${peak:,.2f} drawdown {drawdown:.2%}")
    return drawdown <= -DRAWDOWN_LIMIT


def flatten(state, equity, positions, reason):
    log(f"flattening all positions ({reason})")
    trade_toward(state, equity, positions, {s: 0.0 for s in positions})


def main(argv):
    mode = (argv[1] if len(argv) > 1 else os.environ.get("MODE", "rebalance")).lower()
    if mode not in ("rebalance", "guard", "flatten"):
        raise SystemExit("MODE must be rebalance, guard or flatten")
    state = load_state()

    if DRY_RUN and not os.environ.get("CT_API_KEY"):
        equity, positions = 100_000.0, {}
        log("DRY_RUN without CT_API_KEY: assuming $100,000 equity, flat book")
    else:
        equity = fetch_equity()
        positions = fetch_positions()
    log(f"mode={mode} dry_run={DRY_RUN} open positions={len(positions)} "
        f"gross=${sum(abs(v) for v in positions.values()):,.2f}")

    tripped = update_peak_and_check_guard(state, equity)
    if tripped and not state.get("halted"):
        state["halted"] = True
        save_state(state)
        log(f"drawdown guard tripped at -{DRAWDOWN_LIMIT:.0%} from peak: flatten + halt")

    if mode == "flatten":
        flatten(state, equity, positions, "MODE=flatten")
        return 0

    if state.get("halted"):
        if positions:
            flatten(state, equity, positions, "halted by drawdown guard")
        else:
            log("halted by drawdown guard and already flat; no orders")
        return 0

    if mode == "guard":
        log("guard check passed; no orders in guard mode")
        return 0

    # rebalance: equal-weight sign-of-momentum targets at 2.0x gross
    signs = momentum_signs()
    per_symbol = GROSS * equity / len(SYMBOLS)
    targets = {perp_symbol(base): signs[base] * per_symbol for base in SYMBOLS}
    log(f"targets: {len(targets)} symbols at ${per_symbol:,.2f} each "
        f"(gross {GROSS}x, {sum(1 for v in targets.values() if v > 0)} long / "
        f"{sum(1 for v in targets.values() if v < 0)} short)")
    trade_toward(state, equity, positions, targets)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
