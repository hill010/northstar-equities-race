"""Conservative predicted.gg race bot (paper only, stdlib only).

Strategy for MPPM(gamma=10): tiny diversified long exposure, no leverage,
no shorts. Target ~3% of equity per symbol across 4 symbols (~12% invested,
88% cash) so daily variance and drawdown stay minimal while still beating
cash par if markets drift up. Orders are sliced so the race reaches >=10
fills across >=3 symbols; every order is tagged mf1.<commit8>.<n>.

Env: CT_API_KEY, RACE_COMMIT8, ASSET_CLASS (crypto|stock), DRY_RUN=1 default.
Prices: external public feeds (Binance ticker / Stooq), predicted.gg has none.
"""
from __future__ import annotations
import json, os, sys, time, urllib.request, urllib.error

BASE = os.environ.get("PREDICTED_API_URL", "https://predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "")
ASSET = os.environ.get("ASSET_CLASS", "crypto")
DRY = os.environ.get("DRY_RUN", "1") == "1"
TARGET_FRAC = 0.03          # per symbol, of equity
MAX_FRAC = 0.05             # hard cap per symbol (gate allows 80%, we stay far below)
SLICES = 4                  # orders per symbol to reach fill count gently
SYMBOLS = {
    "crypto": ["BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD"],
    "stock": ["SPY", "QQQ", "AAPL", "MSFT"],
}[ASSET]
BINANCE = {"BTC-USD": "BTCUSDT", "ETH-USD": "ETHUSDT", "SOL-USD": "SOLUSDT", "XRP-USD": "XRPUSDT"}

def http(url, payload=None, auth=False):
    data = None if payload is None else json.dumps(payload).encode()
    h = {"Accept": "application/json", "Content-Type": "application/json",
         "User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"}
    if auth:
        h["Authorization"] = f"Bearer {KEY}"
    req = urllib.request.Request(url, data=data, headers=h,
                                 method="GET" if payload is None else "POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode()
        return json.loads(body) if body.strip().startswith(("{", "[")) else body

def prices():
    out = {}
    if ASSET == "crypto":
        for sym in SYMBOLS:
            d = http(f"https://api.coinbase.com/v2/prices/{sym}/spot")
            out[sym] = float(d["data"]["amount"])
    else:
        for sym in SYMBOLS:
            d = http(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=1d")
            meta = d["chart"]["result"][0]["meta"]
            out[sym] = float(meta["regularMarketPrice"])
    return out

def main():
    if not DRY and (not KEY or len(COMMIT8) != 8):
        sys.exit("live mode needs CT_API_KEY and 8-char RACE_COMMIT8")
    px = prices()
    print("prices", px)
    equity = 100000.0
    held = {}
    if KEY:
        acct = http(f"{BASE}/v1/account", auth=True)
        equity = float(acct.get("equity") or acct.get("cash") or equity)
        pos = http(f"{BASE}/v1/positions", auth=True)
        for p in pos.get("positions", pos if isinstance(pos, list) else []):
            held[p.get("symbol")] = float(p.get("qty") or 0)
    print(f"equity={equity} held={held} dry={DRY}")
    n = int(os.environ.get("ORDER_COUNTER_START", "1"))
    plan = []
    for sym in SYMBOLS:
        if sym not in px:
            print("skip no price", sym); continue
        target_qty = equity * TARGET_FRAC / px[sym]
        have = held.get(sym, 0.0)
        # cap check
        if have * px[sym] / equity > MAX_FRAC:
            print("over cap, skip", sym); continue
        delta = target_qty - have
        if delta <= 0:
            print("at/above target", sym); continue
        per = delta / SLICES
        for _ in range(SLICES):
            plan.append((sym, per, px[sym]))
    for sym, qty, price in plan:
        cid = f"mf1.{COMMIT8 or 'dryrun00'}.{n}"; n += 1
        order = {"client_order_id": cid, "symbol": sym, "asset_class": ASSET,
                 "side": "buy", "qty": f"{qty:.6f}", "type": "market",
                 "time_in_force": "gtc"}
        if DRY:
            print("DRY order", order, "notional~", round(qty * price, 2))
        else:
            res = http(f"{BASE}/v1/orders", payload=order, auth=True)
            print("placed", cid, json.dumps(res)[:300])
            time.sleep(2)
    print(f"planned {len(plan)} orders, next counter {n}")

if __name__ == "__main__":
    main()
