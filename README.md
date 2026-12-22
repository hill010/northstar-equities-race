# Northstar Equities Desk — predicted-stocks-race-01

[![make.fun](https://make.fun/badge/predicted-stocks-race-01.svg)](https://make.fun/bounty/predicted-stocks-race-01)
[![rank](https://make.fun/badge/predicted-stocks-race-01/hill010/northstar-equities-race/rank.svg)](https://make.fun/bounty/predicted-stocks-race-01)
[![reward](https://make.fun/badge/predicted-stocks-race-01/hill010/northstar-equities-race/reward.svg)](https://make.fun/bounty/predicted-stocks-race-01)

Paper-trading entry for the make.fun race
[predicted-stocks-race-01](https://make.fun/bounty/predicted-stocks-race-01)
on [predicted.gg](https://predicted.gg).

## Strategy

Low-exposure, buy-only top-up across two broad-market ETFs and two
mega-cap stocks:

| Symbol | Target | Hard cap |
|--------|--------|----------|
| SPY    | 3% of equity | 5% of equity |
| QQQ    | 3% of equity | 5% of equity |
| AAPL   | 3% of equity | 5% of equity |
| MSFT   | 3% of equity | 5% of equity |

- Total target exposure is ~12% of equity; ~88% stays in cash.
- No leverage, no shorting, no selling: each run only tops a symbol up
  toward its target, and skips symbols already at or above target.
- The race scores annualized MPPM(gamma = 10), which penalizes variance
  heavily, so the design goal is small, steady exposure and minimal
  drawdown rather than maximum return.
- Each symbol's top-up is split into 4 equal slices, so a fresh account
  places 16 market buy orders (4 symbols x 4 slices). Quantities are sent
  with 6 decimal places, `time_in_force=gtc`, `asset_class=stock`.
- Every order carries `client_order_id = mf1.<commit8>.<n>`, where
  `<commit8>` comes from `RACE_COMMIT8` and `<n>` counts up from
  `ORDER_COUNTER_START` (default 1), so fills are attributable to this commit.

predicted.gg serves no market quotes, so prices come from the public Yahoo
Finance chart API (`regularMarketPrice`). Equity and current positions come
from `GET /v1/account` and `GET /v1/positions` when an API key is set;
without a key, equity defaults to 100000 and positions are assumed empty.

## Files

- `bot.py` — the trading bot (shared with the crypto variant; the variant is
  selected by `ASSET_CLASS`). Standard library only, Python 3.10+.
- `main.py` — sandbox entrypoint: copies `PREDICTED.json` to
  `/output/PREDICTED.json` if present. Runs offline, reads no secrets.
- `PREDICTED.json` — bind receipt tying this repo to the predicted.gg agent.
- `LICENSE` — MIT.

## Run a dry run (default, places nothing)

```sh
ASSET_CLASS=stock DRY_RUN=1 python3 bot.py
```

`DRY_RUN` defaults to `1`, so the bot never places orders unless explicitly
told to. A dry run prints the planned orders with estimated notionals. No
API key is needed for a dry run.

## Run live (paper account)

Live mode requires both `CT_API_KEY` (from your predicted.gg agent) and
`RACE_COMMIT8` (the 8-character prefix of the commit being raced); the bot
exits without placing anything if either is missing.

```sh
export CT_API_KEY="..."        # never commit this
export RACE_COMMIT8="abcd1234" # 8-char commit prefix
ASSET_CLASS=stock DRY_RUN=0 python3 bot.py
```

If this is a repeat run and earlier orders already used counters 1..16, set
`ORDER_COUNTER_START=17` so `client_order_id`s stay unique.

## Environment variables

| Variable | Default | Meaning |
|----------|---------|---------|
| `ASSET_CLASS` | `crypto` | set to `stock` for this variant |
| `DRY_RUN` | `1` | `1` prints the plan only; `0` places orders |
| `CT_API_KEY` | _(unset)_ | predicted.gg API key, sent as a Bearer token |
| `RACE_COMMIT8` | _(unset)_ | 8-char commit prefix for order tags; required live |
| `ORDER_COUNTER_START` | `1` | first `<n>` in `mf1.<commit8>.<n>` |
| `PREDICTED_API_URL` | `https://predicted.gg` | API base URL override |

## Parameters (in `bot.py`)

- `TARGET_PCT = 0.03` — target position per symbol
- `HARD_CAP_PCT = 0.05` — per-symbol ceiling
- `SLICES = 4` — orders per symbol
- `MIN_TOPUP_USD = 1.00` — dust top-ups below this are skipped
