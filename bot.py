#!/usr/bin/env python3
"""Low-exposure paper-trading bot for the make.fun predicted.gg races.

One file, two variants selected by the ASSET_CLASS environment variable:

    ASSET_CLASS=crypto   BTC-USD, ETH-USD, SOL-USD, XRP-USD
    ASSET_CLASS=stock    SPY, QQQ, AAPL, MSFT

Strategy
--------
Each symbol is topped up (buy only, never sold, never shorted, no leverage)
to a target of 3% of account equity, with a hard cap of 5% of equity per
symbol. With four symbols that is at most ~12% total exposure and ~88% cash,
which keeps variance and drawdown small under the races' MPPM(gamma=10)
scoring. The top-up for each symbol is split into 4 equal slices, so a fresh
account produces 16 market buy orders. Every order is tagged
``client_order_id = mf1.<commit8>.<n>`` so race fills can be attributed to
this commit.

predicted.gg serves no market quotes, so prices come from public feeds:
Coinbase spot for crypto, Yahoo Finance chart ``regularMarketPrice`` for
stocks. Account equity and current positions come from the predicted.gg API
when CT_API_KEY is set; without a key equity defaults to 100000 and positions
are assumed empty (useful for dry runs).

Safety
------
DRY_RUN defaults to 1: the bot prints the planned orders and places nothing.
Live mode (DRY_RUN=0) requires CT_API_KEY and an 8-character RACE_COMMIT8,
otherwise the bot exits before doing anything. The API key is read from the
environment only and is never printed.

Standard library only. Python 3.10+.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

# --- Strategy parameters -----------------------------------------------------

SYMBOLS: dict[str, list[str]] = {
    "crypto": ["BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD"],
    "stock": ["SPY", "QQQ", "AAPL", "MSFT"],
}
TARGET_PCT = 0.03  # target position size per symbol, fraction of equity
HARD_CAP_PCT = 0.05  # never top a symbol up beyond this fraction of equity
SLICES = 4  # orders per symbol (4 symbols x 4 slices = 16 orders)
MIN_TOPUP_USD = 1.00  # skip dust top-ups below this notional
DEFAULT_EQUITY = 100_000.0  # assumed equity when no API key is available
HTTP_TIMEOUT = 15  # seconds, for every outbound request
USER_AGENT = "northstar-paper-bot/1.0 (stdlib urllib)"


# --- Small HTTP helpers ------------------------------------------------------


def http_get_json(url: str, headers: dict[str, str] | None = None) -> object:
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, **(headers or {})}
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_post_json(url: str, payload: dict, headers: dict[str, str]) -> object:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            **headers,
        },
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        text = resp.read().decode("utf-8")
        return json.loads(text) if text.strip() else {}


# --- External prices (predicted.gg serves no quotes) -------------------------


def fetch_crypto_price(symbol: str) -> float:
    """Coinbase spot price, e.g. BTC-USD -> data.amount."""
    data = http_get_json(f"https://api.coinbase.com/v2/prices/{symbol}/spot")
    return float(data["data"]["amount"])  # type: ignore[index]


def fetch_stock_price(symbol: str) -> float:
    """Yahoo Finance chart regularMarketPrice for a ticker."""
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        "?interval=1d&range=1d"
    )
    data = http_get_json(url)
    meta = data["chart"]["result"][0]["meta"]  # type: ignore[index]
    return float(meta["regularMarketPrice"])


def fetch_price(asset_class: str, symbol: str) -> float:
    if asset_class == "crypto":
        return fetch_crypto_price(symbol)
    return fetch_stock_price(symbol)


# --- predicted.gg account state ----------------------------------------------


class PredictedClient:
    def __init__(self, base_url: str, api_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {api_key}"}

    def get_account(self) -> dict:
        data = http_get_json(f"{self.base_url}/v1/account", self.headers)
        return data if isinstance(data, dict) else {}

    def get_positions(self) -> list[dict]:
        data = http_get_json(f"{self.base_url}/v1/positions", self.headers)
        if isinstance(data, list):
            return [p for p in data if isinstance(p, dict)]
        if isinstance(data, dict):
            for key in ("positions", "data", "items"):
                value = data.get(key)
                if isinstance(value, list):
                    return [p for p in value if isinstance(p, dict)]
        return []

    def place_market_buy(
        self, symbol: str, asset_class: str, qty: str, client_order_id: str
    ) -> object:
        payload = {
            "symbol": symbol,
            "asset_class": asset_class,
            "side": "buy",
            "type": "market",
            "time_in_force": "gtc",
            "qty": qty,
            "client_order_id": client_order_id,
        }
        return http_post_json(f"{self.base_url}/v1/orders", payload, self.headers)


def parse_equity(account: dict) -> float | None:
    for key in ("equity", "portfolio_value", "account_value", "cash", "buying_power"):
        value = account.get(key)
        if value is not None:
            try:
                equity = float(value)
            except (TypeError, ValueError):
                continue
            if equity > 0:
                return equity
    return None


def position_value_usd(position: dict, price: float) -> float:
    """Current USD value of one position, from market_value or qty x price."""
    for key in ("market_value", "value_usd", "notional"):
        value = position.get(key)
        if value is not None:
            try:
                return abs(float(value))
            except (TypeError, ValueError):
                pass
    for key in ("qty", "quantity", "shares", "amount"):
        value = position.get(key)
        if value is not None:
            try:
                return abs(float(value)) * price
            except (TypeError, ValueError):
                pass
    return 0.0


# --- Configuration -----------------------------------------------------------


def parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    lowered = raw.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    sys.exit(f"error: {name}={raw!r} is not a boolean (use 1 or 0)")


def load_config() -> dict:
    asset_class = os.environ.get("ASSET_CLASS", "crypto").strip().lower()
    if asset_class == "stocks":  # tolerate the plural spelling
        asset_class = "stock"
    if asset_class not in SYMBOLS:
        sys.exit(
            f"error: ASSET_CLASS={asset_class!r} not supported "
            f"(use 'crypto' or 'stock')"
        )

    dry_run = parse_bool_env("DRY_RUN", default=True)
    api_key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip()

    if not dry_run:
        if not api_key:
            sys.exit("error: live mode (DRY_RUN=0) requires CT_API_KEY in the environment")
        if len(commit8) != 8:
            sys.exit(
                "error: live mode (DRY_RUN=0) requires RACE_COMMIT8 "
                "set to the 8-character commit prefix"
            )
    elif commit8 and len(commit8) != 8:
        sys.exit("error: RACE_COMMIT8 must be exactly 8 characters when set")
    if commit8 and not commit8.isalnum():
        # A dot or space here would corrupt every mf1.<commit8>.<n> tag.
        sys.exit("error: RACE_COMMIT8 must be alphanumeric (a commit hash prefix)")
    if not commit8:
        commit8 = "dryrun00"  # placeholder tag, dry runs place no orders

    counter_raw = os.environ.get("ORDER_COUNTER_START", "1").strip()
    try:
        counter_start = int(counter_raw)
    except ValueError:
        sys.exit(f"error: ORDER_COUNTER_START={counter_raw!r} is not an integer")
    if counter_start < 1:
        sys.exit("error: ORDER_COUNTER_START must be >= 1")

    return {
        "asset_class": asset_class,
        "dry_run": dry_run,
        "api_key": api_key,
        "commit8": commit8,
        "counter_start": counter_start,
        "api_url": os.environ.get("PREDICTED_API_URL", "https://predicted.gg"),
    }


# --- Planning ----------------------------------------------------------------


def fmt_price(price: float) -> str:
    """Readable price: 2 decimals for large prices, more for sub-dollar ones."""
    if price >= 100:
        return f"{price:,.2f}"
    if price >= 1:
        return f"{price:,.4f}"
    return f"{price:,.6f}"


def plan_orders(
    asset_class: str,
    equity: float,
    prices: dict[str, float],
    current_values: dict[str, float],
    commit8: str,
    counter_start: int,
) -> list[dict]:
    """Buy-only top-ups to target, split into slices, tagged mf1.<commit8>.<n>."""
    orders: list[dict] = []
    n = counter_start
    for symbol in SYMBOLS[asset_class]:
        price = prices.get(symbol)
        if price is None or price <= 0:
            print(f"  {symbol}: no usable price, skipped")
            continue
        target_value = min(TARGET_PCT, HARD_CAP_PCT) * equity
        current_value = current_values.get(symbol, 0.0)
        topup = target_value - current_value
        print(
            f"  {symbol}: price={fmt_price(price)} current=${current_value:,.2f} "
            f"target=${target_value:,.2f} ({TARGET_PCT:.0%} of equity, "
            f"cap {HARD_CAP_PCT:.0%}) top-up=${max(topup, 0.0):,.2f}"
        )
        if topup < MIN_TOPUP_USD:
            print(f"  {symbol}: already at/above target, no orders")
            continue
        slice_value = topup / SLICES
        for _ in range(SLICES):
            qty = slice_value / price
            qty_str = f"{qty:.6f}"
            if float(qty_str) <= 0:
                print(f"  {symbol}: slice qty rounds to zero, skipped")
                continue
            orders.append(
                {
                    "symbol": symbol,
                    "asset_class": asset_class,
                    "side": "buy",
                    "type": "market",
                    "time_in_force": "gtc",
                    "qty": qty_str,
                    "client_order_id": f"mf1.{commit8}.{n}",
                    "est_notional_usd": slice_value,
                    "est_price": price,
                }
            )
            n += 1
    return orders


# --- Main --------------------------------------------------------------------


def main() -> int:
    cfg = load_config()
    asset_class: str = cfg["asset_class"]
    dry_run: bool = cfg["dry_run"]
    symbols = SYMBOLS[asset_class]

    mode = "DRY RUN (no orders will be placed)" if dry_run else "LIVE"
    print(f"predicted.gg paper bot | asset_class={asset_class} | mode={mode}")
    print(f"symbols={', '.join(symbols)}")
    print(
        f"target={TARGET_PCT:.0%}/symbol cap={HARD_CAP_PCT:.0%}/symbol "
        f"slices={SLICES} max_exposure~{TARGET_PCT * len(symbols):.0%}"
    )

    # Prices first: planning needs them, and position values may too.
    prices: dict[str, float] = {}
    for symbol in symbols:
        try:
            prices[symbol] = fetch_price(asset_class, symbol)
        except Exception as exc:  # network, HTTP, or payload shape
            print(f"warning: price fetch failed for {symbol}: {exc}")

    # Account state: real values with a key, defaults without one.
    equity = DEFAULT_EQUITY
    current_values: dict[str, float] = {}
    client: PredictedClient | None = None
    if cfg["api_key"]:
        client = PredictedClient(cfg["api_url"], cfg["api_key"])
        try:
            account = client.get_account()
            parsed = parse_equity(account)
            if parsed is not None:
                equity = parsed
            else:
                print("warning: no equity field in /v1/account, using default")
            for position in client.get_positions():
                symbol = str(position.get("symbol", ""))
                if symbol in symbols and symbol in prices:
                    current_values[symbol] = position_value_usd(
                        position, prices[symbol]
                    )
        except Exception as exc:
            if not dry_run:
                print(f"error: could not read account state: {exc}")
                return 1
            print(f"warning: account read failed ({exc}); dry run uses defaults")
    else:
        print("no CT_API_KEY set: equity defaults to 100000, positions assumed empty")
    print(f"equity=${equity:,.2f}")

    print("plan:")
    orders = plan_orders(
        asset_class,
        equity,
        prices,
        current_values,
        cfg["commit8"],
        cfg["counter_start"],
    )

    total_notional = sum(o["est_notional_usd"] for o in orders)
    print(f"planned orders: {len(orders)} (est. notional ${total_notional:,.2f})")
    for order in orders:
        print(
            f"  {order['client_order_id']}  BUY {order['qty']} {order['symbol']} "
            f"@ ~{fmt_price(order['est_price'])} (~${order['est_notional_usd']:,.2f}) "
            f"market gtc asset_class={order['asset_class']}"
        )

    if equity > 0:
        print(
            f"est. new exposure ${total_notional:,.2f} "
            f"({total_notional / equity:.1%} of equity); "
            f"cash stays ~{max(1 - total_notional / equity, 0):.0%}"
        )
    missing_prices = [s for s in symbols if s not in prices]
    if missing_prices:
        print(f"warning: no price for {', '.join(missing_prices)}; basket is partial")
        if not dry_run:
            # Never place a partial basket live: fix the feed and re-run, so
            # the counter sequence and exposure stay as planned.
            print("error: aborting live run, no orders placed")
            return 1

    if dry_run:
        print("dry run complete: nothing was placed. Set DRY_RUN=0 to go live.")
        return 0

    assert client is not None  # live mode requires a key, checked in load_config
    placed = 0
    failures = 0
    for order in orders:
        try:
            result = client.place_market_buy(
                order["symbol"],
                order["asset_class"],
                order["qty"],
                order["client_order_id"],
            )
            order_id = result.get("id", "?") if isinstance(result, dict) else "?"
            status = result.get("status", "?") if isinstance(result, dict) else "?"
            print(f"placed {order['client_order_id']}: id={order_id} status={status}")
            placed += 1
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            print(f"FAILED {order['client_order_id']}: HTTP {exc.code} {body}")
            failures += 1
        except Exception as exc:
            print(f"FAILED {order['client_order_id']}: {exc}")
            failures += 1
    print(f"live run complete: {placed} placed, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
