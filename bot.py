#!/usr/bin/env python3
"""Plan one cash-funded basket per race commit. Dry runs never access the broker."""
import json
import os
import re
import sys
from decimal import Decimal, ROUND_DOWN
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASKETS = {
    "crypto": ("BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD"),
    "stock": ("SPY", "QQQ", "AAPL", "MSFT"),
}
CENT = Decimal("0.01")
TARGET = Decimal("0.03")
CAP = Decimal("0.05")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, *, key=None, order=None):
    headers = {"User-Agent": "NorthstarRace/4"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = None
    if order is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(order).encode()
    request = Request(url, data=data, headers=headers)
    with build_opener(NoRedirect()).open(request, timeout=12) as response:
        return json.load(response, parse_float=Decimal)


def amount(value):
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError("expected a finite nonnegative amount")
    return result


def quote(kind, symbol):
    if kind == "crypto":
        raw = fetch(f"https://api.coinbase.com/v2/prices/{symbol}/spot")["data"]["amount"]
    else:
        chart = fetch(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d")
        raw = chart["chart"]["result"][0]["meta"]["regularMarketPrice"]
    return amount(raw)


def plan(kind, commit, equity, cash, positions, prices):
    orders = []
    reserve = equity * (1 - len(BASKETS[kind]) * TARGET)
    spendable = max(Decimal(0), cash - reserve)
    for index, symbol in enumerate(BASKETS[kind]):
        price = amount(prices[symbol])
        if price == 0:
            raise ValueError("zero quote")
        held = positions.get(symbol, 0) * price
        budget = min(equity * TARGET - held, equity * CAP - held, spendable)
        part = (max(0, budget) / Decimal(4)).quantize(CENT, rounding=ROUND_DOWN)
        if part == 0:
            continue
        for offset in range(1, 5):
            orders.append({
                "client_order_id": f"mf1.{commit}.{index * 4 + offset}",
                "symbol": symbol, "asset_class": kind, "side": "buy",
                "type": "market", "notional": str(part),
                "time_in_force": "gtc" if kind == "crypto" else "day",
            })
        spendable -= 4 * part
    return orders


def main():
    kind = os.environ.get("ASSET_CLASS", "stock")
    mode = os.environ.get("DRY_RUN", "1")
    commit = os.environ.get("RACE_COMMIT8", "")
    if kind not in BASKETS or mode not in {"0", "1"} or not re.fullmatch("[0-9a-f]{8}", commit):
        raise ValueError("check ASSET_CLASS, DRY_RUN and RACE_COMMIT8")
    dry = mode == "1"
    broker = "https://api.predicted.gg/v1"
    positions = {}
    if dry:
        equity = cash = Decimal(100000)
        fixture = os.environ.get("DRY_RUN_PRICES")
    else:
        key = os.environ["PREDICTED_API_KEY"].strip()
        if not key:
            raise ValueError("empty broker credential")
        account = fetch(broker + "/account", key=key)
        equity, cash = amount(account["equity"]), amount(account["cash"])
        rows = fetch(broker + "/positions", key=key)["items"]
        for row in rows:
            symbol = row["symbol"]
            positions[symbol] = positions.get(symbol, 0) + amount(row["qty"])
        fixture = None
    prices = json.loads(fixture) if fixture else {s: quote(kind, s) for s in BASKETS[kind]}
    orders = plan(kind, commit, equity, cash, positions, prices)
    for order in orders:
        if dry:
            print(json.dumps(order))
        else:
            fetch(broker + "/orders", key=key, order=order)
            print("submitted", order["client_order_id"])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Stopped ({type(exc).__name__})", file=sys.stderr)
        sys.exit(1)
