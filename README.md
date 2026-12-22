# ASTAR XAUUSD AI Analyst

A browser-based, analysis-only dashboard for Gold (XAUUSD). The hosted app provides multi-timeframe market context and technical-analysis overlays. It does **not** place trades or manage brokerage accounts.

## Open the product

- **Store and subscription page:** https://xauusd-ai-analyst-production-e0920d1a.up.railway.app/store
- **Analyst dashboard:** https://xauusd-ai-analyst-production-e0920d1a.up.railway.app/static/index.html
- **Service health:** https://xauusd-ai-analyst-production-e0920d1a.up.railway.app/health

The interface supports English, Persian, Arabic and Turkish.

## Subscription plans

| Plan       | Price  | Access period |
| ---------- | -----: | ------------: |
| Monthly    | USD 19 |        30 days |
| Quarterly  | USD 49 |        90 days |

**Important:** Public checkout is currently disabled while payment verification and operational checks are completed. Do not send funds to any wallet based on this repository or an old screenshot. A transaction is not considered paid until an authorized administrator verifies it.

## Analysis features

- XAUUSD chart intervals: 1m, 5m, 15m and 1h.
- EMA 20 / EMA 50, RSI 14 and ATR 14.
- Confirmed swing highs/lows and HH / HL / LH / LL market-structure labels.
- BOS / CHOCH and heuristic liquidity-sweep markers.
- Candle-based Fair Value Gap (FVG) and Order Block candidates.
- Multi-timeframe context and feed freshness information.

These are rule-based technical-analysis calculations, not a proven trading edge. FVG, order-block and liquidity-sweep markers are heuristics; they are not exchange order-book or institutional order-flow data. No verified win rate or live-trading performance is claimed.

## Data and limitations

The application uses third-party reference market feeds (Biquote primary, Yahoo Finance fallback). These prices may differ from a broker's XAUUSD quote, spread and candle construction, including Trendo/TrendX. Check the broker's own chart before making any trading decision. Feed source, candle timestamp and freshness should be checked before interpreting a chart.

The product is an analysis dashboard only. It does not execute orders, connect to a broker account, or guarantee a trading result. It must not be used as the sole basis for a financial decision.

## Deployment

- Hosting: Railway
- Application: FastAPI / Python
- Database: Railway PostgreSQL
- Repository branch: `xauusd-commerce`
- Production service: `xauusd-ai-analyst`

Useful endpoints:

- `GET /health`
- `GET /api/market?interval=1m|5m|15m|1h`
- `GET /api/multi-timeframe`
- `GET /api/status`
- `GET /store`

## Local development

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn xauusd_app.main:app --reload --port 8080
```

## Operations and security

- Keep `PAYMENTS_ENABLED=false` until the full payment flow has been tested and approved.
- Keep `AUTH_SECRET` and `ADMIN_API_KEY` private. Never commit secrets, seed phrases or private keys.
- Use only verified wallet addresses and confirm the exact network before accepting any payment.
- Current transaction review is administrator-mediated; it is **not automatic on-chain verification**.
- **Database backup warning:** no Railway PostgreSQL backup was present at handover. A manual backup attempt was rejected because this Railway workspace does not include the Pro-only backup feature. Arrange and test an independent backup/restore process before storing real customer or payment data.
- Before public sales, publish accurate seller/jurisdiction details, Terms, Privacy and Refund policies, and confirm applicable payment-provider and advertising rules.
- The GitHub repository is public. Anyone can inspect and copy the source subject to the repository's license. Do not treat this public branch as a private distribution channel.

## Project status

The production web service and PostgreSQL service were online at the last infrastructure check. The latest recorded Build and XAUUSD test workflows passed on the application commit. Handover documentation was updated afterward; those documentation-only commits did not trigger a new application deployment. This does not replace end-to-end testing of registration, subscription expiry, payment review, backups, and customer support before commercial launch.
