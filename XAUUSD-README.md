# XAUUSD AI Analyst

A Persian-language, analysis-only XAUUSD dashboard.

## Market data

- Primary: Biquote public XAUUSD OHLC endpoint, using its MT5 reference-feed aggregation.
- Fallback: Yahoo Finance `XAUUSD=X`; it can be delayed, incomplete, unavailable, or different from broker quotes.
- Biquote's API documents M1/M5/M15/H1 OHLC candles and marks the currently open candle with `isOpen`. This app excludes open candles from its calculations and chart.
- The primary feed is a reference feed, **not the user's Trendo broker feed**. Broker-specific spread and quote differences must be checked before any operational use.
- API responses expose source, latest candle timestamp, candle age and freshness. A stale feed must not be treated as a live signal.

## Analysis

- EMA20/EMA50, RSI(14), ATR(14)
- Swing pivots with two left and two right candles; pivots are confirmed with a two-candle delay.
- HH/HL/LH/LL labels, BOS/CHOCH only on a fresh close crossing a confirmed pivot, and heuristic liquidity sweeps.
- FVG and order-block candidates are simple candle-based heuristics, not exchange order-book or institutional order-flow data.
- Multi-timeframe EMA context for 1m, 5m, 15m and 1h.

## Commerce foundation

- PostgreSQL persistence for users, orders, submitted transaction hashes and access entitlements.
- Email/password registration and login, Argon2 password hashing and 24-hour signed JWT sessions.
- Initial one-time price: USD 100.
- Supported asset/network combinations: USDT (TRC20/ERC20/BEP20), TRX (TRON), ETH (Ethereum), BNB (BSC).
- Wallet addresses and exact payment amounts are environment variables; no wallet address is hardcoded.
- Customer submits a transaction hash; an administrator verifies it before paid status and dashboard access are granted.
- Automatic blockchain verification and a third-party crypto gateway are NOT enabled yet. Do not accept public payments until payment verification, admin controls, legal requirements and refund handling are reviewed.

Required app-service variables: DATABASE_URL, AUTH_SECRET, ADMIN_API_KEY, wallet variables WALLET_USDT_TRC20, WALLET_USDT_ERC20, WALLET_USDT_BEP20, WALLET_TRX_TRON, WALLET_ETH_ETHEREUM, WALLET_BNB_BSC and matching AMOUNT variables. Never store private keys or seed phrases.

## Commerce routes

- /store customer storefront
- /api/commerce/register, /api/commerce/login, /api/commerce/me, /api/commerce/orders
- /api/commerce/orders/{id}/transaction
- /api/commerce/admin/orders/{id}/verify (X-Admin-Key)
- /api/commerce/payment-options

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn xauusd_app.main:app --reload --port 8080
```

## Endpoints

- `GET /`: Persian dashboard
- `GET /health`: health check
- `GET /api/market?interval=1m|5m|15m|1h`: candles and technical context
- `GET /api/multi-timeframe`: multi-timeframe EMA context
- `GET /api/status`: feed configuration and cached intervals
- `POST /api/tradingview/webhook`: optional webhook receiver

## TradingView webhook

Set `TV_WEBHOOK_SECRET` as a Railway variable. The receiver currently expects the secret in the `X-Webhook-Secret` header and records only the latest payload in process memory. TradingView alert webhooks generally do not let users set arbitrary request headers, so this endpoint is not yet a plug-and-play TradingView webhook. Do not put secrets in a public Pine script.

## Limitations

- Biquote and Yahoo are third-party reference feeds, not Trendo broker data. No claim is made that their candles exactly match the user's broker.
- Yahoo fallback can be delayed or fail. If all feeds fail, the API returns 503 rather than fabricating prices.
- The latest completed candle is used for analysis; the current open candle is excluded from the primary feed.
- No backtest, verified win rate, persistent signal history, authenticated access, or order execution is implemented.
- This is not a trading bot and places no orders. Do not use it as the sole basis for a real-money trade.
