# XAUUSD AI Analyst: Technical and Handover Notes

## Product scope

A web-based, analysis-only dashboard for XAUUSD. It displays 1m, 5m, 15m and 1h charts and technical context. It does not connect to a broker for order execution and does not place trades.

## Market data

- Primary source: Biquote public XAUUSD OHLC endpoint.
- Fallback: Yahoo Finance `XAUUSD=X`.
- Third-party reference prices can differ from Trendo/TrendX broker quotes, spreads and candle construction.
- The application exposes feed source and freshness metadata. Stale or unavailable data must not be interpreted as a live signal.
- The primary feed excludes the currently open candle from calculations.
- If all feeds fail, the API should report an unavailable-data response rather than inventing prices.

## Analysis

- EMA20 / EMA50, RSI(14), ATR(14).
- Swing pivots with two left and two right candles; pivots are confirmed with a two-candle delay.
- HH / HL / LH / LL market-structure labels.
- BOS / CHOCH based on confirmed pivots and candle closes.
- Heuristic liquidity-sweep markers.
- Candle-based FVG and Order Block candidates; these are not order-book or institutional order-flow data.
- Multi-timeframe EMA context for 1m, 5m, 15m and 1h.

## Subscription model

- Monthly: USD 19 / 30 days.
- Quarterly: USD 49 / 90 days.
- Access is time-limited and expires according to the entitlement expiry timestamp.
- Renewal extends from the later of the current expiry or the new activation time.
- PostgreSQL stores users, orders, submitted transaction hashes, payment-review audit fields and access entitlements.
- Passwords are hashed; authentication uses signed JWT sessions.

## Payment status and controls

- Public checkout is controlled by `PAYMENTS_ENABLED`. Do not assume it is disabled: confirm the live payment-options endpoint and keep it disabled until the operational launch checklist is satisfied.
- Never accept payments while `PAYMENTS_ENABLED=false`.
- The current administrator verification path is a manual review workflow. It is not an automated blockchain scanner or payment gateway.
- Use `/admin` with the private admin key to list pending reviews and independently inspect each transaction. The customer can resume an awaiting-payment order from the account order list after returning to the site.
- Local checkout tests simulate order submission, duplicate hashes, manual attestation, entitlement activation and renewal with an isolated database. They do not prove receipt of real blockchain funds or wallet ownership.
- Before enabling checkout, test: correct asset/network, recipient, amount, transaction hash, explorer URL, minimum confirmations, audit record creation, entitlement activation and 30/90-day expiry.
- Do not expose `ADMIN_API_KEY`, `AUTH_SECRET`, database credentials, private keys or seed phrases.
- Wallet addresses must be checked independently on the correct network before use.

## Relevant routes

- `GET /`: dashboard
- `GET /store`: storefront
- `GET /health`: health check
- `GET /api/market?interval=1m|5m|15m|1h`
- `GET /api/multi-timeframe`
- `GET /api/status`
- `POST /api/tradingview/webhook`
- Commerce routes under `/api/commerce/`

The TradingView webhook currently expects an `X-Webhook-Secret` header. TradingView alerts generally do not provide arbitrary custom headers, so this is not plug-and-play without adapting the webhook contract.

## Local development

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn xauusd_app.main:app --reload --port 8080
```

## Production services

- Railway project: ASTAR XAUUSD Analyst
- Environment: production
- Application service: xauusd-ai-analyst
- Database: PostgreSQL
- Store: https://xauusd-ai-analyst-production-e0920d1a.up.railway.app/store
- Dashboard: https://xauusd-ai-analyst-production-e0920d1a.up.railway.app/static/index.html

## Backup status

No PostgreSQL backups were listed at handover. A manual backup attempt was rejected because manual backups are restricted to Railway Pro workspaces. Arrange an independent automated backup and perform a restore test before using the database for real customer or payment records.

## Launch checklist

1. Keep public checkout disabled until all payment tests pass.
2. Confirm wallet addresses, networks, pricing conversion and confirmation thresholds.
3. Verify administrator access and rotate secrets if they may have been exposed.
4. Test signup, login, order creation, transaction submission, admin review, entitlement activation and expiry.
5. Establish and test database backup and restore.
6. Publish real seller/jurisdiction information, Terms, Privacy and Refund policy.
7. Confirm legal, tax, consumer-protection and advertising requirements for the actual seller location and target markets.
8. Decide whether the repository should remain public. It is currently public, so the source is visible.
9. Do not claim a verified win rate or market-beating performance without a reproducible backtest and forward test.

## Risk disclaimer

This software provides technical market information only, not personalized investment advice. It is not a trading bot and does not guarantee profits. Market-data feeds may be delayed or differ from broker quotes. Users remain responsible for verifying prices and managing their own risk.

