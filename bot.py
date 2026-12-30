#!/usr/bin/env python3
"""Klaten Perps Trend — conservative paper perpetuals trend bot for predicted.gg.

Strategy (deliberately boring, built for MPPM gamma=10):
- Universe: BTC/ETH/SOL perpetuals only (Hyperliquid symbols on predicted.gg).
- Signal: 12h trend from Kraken public hourly OHLC (no key needed).
  Long when 12h return > +0.10%, short when < -0.10%, flat in between.
- Trim: cut a position by 25% on a +/-1.5% unrealized move (lock
  profit / cut loss), at most once per symbol per 12 hours.
- Sizing: target notional BTC 6%, ETH 5%, SOL 4% of equity.
  Gross cap 15% of equity, i.e. about 0.15x leverage — far below the
  venue's 5x cap, so liquidation is effectively out of reach and the
  variance penalty stays small.
- Rebalance only when a position drifts more than 0.15% of equity from
  target, or the trend sign flips (flip = close first, open next run).
- Every race order is tagged client_order_id mf1.<commit8>.<n>.
- Flatten mode closes everything; the bot also flattens itself after
  2027-01-02T22:30Z, ahead of the 2027-01-02T23:48Z race deadline.

Usage:
  PREDICTED_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py --live
  python3 bot.py            # dry run, prints intended orders only
The API key may also come from a JSON secret file via PREDICTED_SECRET_FILE
(a file with an "api_key" field). The key is never printed or committed.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
FLATTEN_AFTER = datetime(2027, 1, 2, 22, 30, tzinfo=timezone.utc)
DRIFT_FRACTION = 0.0015         # rebalance when drift > 0.15% of equity
MIN_ORDER_USD = 150.0
TREND_BAND = 0.001              # +/-0.10% dead band around flat

# symbol -> (kraken pair, target fraction of equity, qty increment)
UNIVERSE = {
    "BTC-PERP.HYPERLIQUID": ("XBTUSD", 0.06, 0.00001),
    "ETH-PERP.HYPERLIQUID": ("ETHUSD", 0.05, 0.0001),
    "SOL-PERP.HYPERLIQUID": ("SOLUSD", 0.04, 0.01),
}


def http_json(method, url, key=None, body=None, retries=5):
    """Small JSON HTTP helper with retries; order posts are idempotent
    by client_order_id, so retrying after a dropped connection is safe."""
    last = None
    for attempt in range(retries):
        headers = {"Connection": "close", "User-Agent": "klaten-perps-trend/1.0"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if key:
            headers["Authorization"] = "Bearer " + key
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")
        except Exception as exc:  # dropped connection, timeout, incomplete read
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"network failed after {retries} tries: {last}")


def kraken_trend(pair):
    """Return (last_price, 12h_return) from Kraken public hourly candles."""
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60"
    status, payload = http_json("GET", url)
    if status != 200 or payload.get("error"):
        raise RuntimeError(f"kraken {pair}: status={status} error={payload.get('error')}")
    series = next(v for k, v in payload["result"].items() if k != "last")
    closes = [float(c[4]) for c in series]
    last = closes[-1]
    ref = closes[-13] if len(closes) >= 13 else closes[0]
    return last, last / ref - 1.0


def load_key():
    key = os.environ.get("PREDICTED_API_KEY")
    if key:
        return key
    path = os.environ.get("PREDICTED_SECRET_FILE")
    if path:
        with open(path) as fh:
            return json.load(fh)["api_key"]
    return None


def load_state(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"n": 0}


def save_state(path, state):
    with open(path, "w") as fh:
        json.dump(state, fh)


def fmt_qty(qty, increment):
    steps = round(qty / increment)
    value = steps * increment
    text = f"{value:.8f}".rstrip("0").rstrip(".")
    return text or "0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="place real paper orders")
    parser.add_argument("--flatten", action="store_true", help="close all positions")
    parser.add_argument("--state", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot-state.json"))
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    flatten = args.flatten or os.environ.get("FLATTEN") == "1" or now >= FLATTEN_AFTER
    key = load_key()
    commit8 = os.environ.get("RACE_COMMIT8", "")
    if args.live and not key:
        sys.exit("live mode needs PREDICTED_API_KEY or PREDICTED_SECRET_FILE")
    if args.live and len(commit8) != 8:
        sys.exit("live mode needs RACE_COMMIT8 (8 chars) for order tagging")

    equity = 100000.0
    positions = {}
    if key:
        status, account = http_json("GET", API + "/v1/account", key)
        if status != 200:
            sys.exit(f"account read failed: {status} {account}")
        equity = float(account["equity"])
        status, pos = http_json("GET", API + "/v1/positions", key)
        if status != 200:
            sys.exit(f"positions read failed: {status} {pos}")
        for item in pos.get("items", []):
            positions[item["symbol"]] = item
    print(f"equity={equity:.2f} flatten={flatten} live={args.live} positions={positions}")

    state = load_state(args.state)
    placed = []
    for symbol, (pair, fraction, increment) in UNIVERSE.items():
        price, trend = kraken_trend(pair)
        if flatten or abs(trend) <= TREND_BAND:
            sign = 0
        else:
            sign = 1 if trend > 0 else -1
        target_usd = sign * fraction * equity
        pos_item = positions.get(symbol, {})
        current_qty = float(pos_item.get("qty", 0.0))
        current_usd = current_qty * price
        # On a sign flip, close first and open the other side next run:
        # one order never crosses through flat.
        if current_usd != 0 and target_usd != 0 and (current_usd > 0) != (target_usd > 0):
            target_usd = 0.0
        # Trim 25% on a +/-1.5% unrealized move (lock profit / cut loss),
        # at most once per symbol per 12h; during cooldown do not add back.
        avg_cost = float(pos_item.get("avg_cost", 0.0) or 0.0)
        mark = float(pos_item.get("mark_price", 0.0) or 0.0)
        cooldowns = state.setdefault("trim_cooldown_until", {})
        if current_qty != 0 and avg_cost > 0 and mark > 0 and target_usd != 0:
            pnl_frac = (mark / avg_cost - 1.0) * (1 if current_qty > 0 else -1)
            if abs(pnl_frac) >= 0.015 and now.timestamp() >= cooldowns.get(symbol, 0):
                target_usd = current_usd * 0.75
                cooldowns[symbol] = now.timestamp() + 12 * 3600
                print(f"  trim {symbol} pnl={pnl_frac:+.2%} target->${target_usd:,.0f}")
            elif now.timestamp() < cooldowns.get(symbol, 0) and abs(target_usd) > abs(current_usd):
                target_usd = current_usd
        diff_usd = target_usd - current_usd
        print(f"{symbol} price={price:.2f} trend12h={trend:+.4%} target=${target_usd:,.0f} "
              f"current=${current_usd:,.0f} diff=${diff_usd:,.0f}")
        if abs(diff_usd) < max(MIN_ORDER_USD, DRIFT_FRACTION * equity):
            continue
        side = "buy" if diff_usd > 0 else "sell"
        qty = fmt_qty(abs(diff_usd) / price, increment)
        if float(qty) <= 0:
            continue
        state["n"] += 1
        body = {
            "client_order_id": f"mf1.{commit8 or 'dryrun00'}.{state['n']}",
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "qty": qty,
            "time_in_force": "day",
        }
        if target_usd == 0.0:
            body["position_effect"] = "close"
        if not args.live:
            print("  DRY", json.dumps(body))
            placed.append(body["client_order_id"])
            continue
        status, resp = http_json("POST", API + "/v1/orders", key, body)
        order = resp.get("order", resp)
        print(f"  LIVE {status} {body['client_order_id']} {side} {qty} {symbol} "
              f"-> {order.get('status')} filled={order.get('filled_qty')} reason={order.get('reason')}")
        if status not in (200, 201, 202):
            print("  order refused:", json.dumps(resp)[:400])
        placed.append(body["client_order_id"])
        save_state(args.state, state)
    save_state(args.state, state)
    print(f"done orders={len(placed)} n={state['n']}")


if __name__ == "__main__":
    main()
