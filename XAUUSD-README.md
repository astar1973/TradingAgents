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
