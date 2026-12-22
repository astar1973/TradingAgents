# XAUUSD AI Analyst

A Persian-language, analysis-only XAUUSD dashboard. The initial version uses Yahoo Finance's `XAUUSD=X` feed as a prototype data adapter, calculates EMA20/EMA50, RSI(14), ATR(14), and recent local swing levels, and renders candles in a web dashboard.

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
- `GET /api/market?interval=1m|5m|15m|1h`: candles and basic technical context
- `GET /api/multi-timeframe`: EMA-based 1m/5m/15m/1h context\n- `GET /api/status`: feed and webhook configuration status
- `POST /api/tradingview/webhook`: optional webhook receiver

## TradingView webhook
Set `TV_WEBHOOK_SECRET` as a Railway variable. Send a JSON payload matching `TVPayload` and the same value in the `X-Webhook-Secret` header. Never put secrets in source control or a public Pine script. The first release only records the latest webhook payload in memory; it does not persist or yet merge webhook candles into chart history.

## Important limitations
- Yahoo Finance data can be delayed, incomplete, unavailable, or different from a broker's XAUUSD feed. Verify price alignment before relying on it.
- TradingView does not provide a general public unauthenticated market-data API. The webhook is an optional inbound route, not a direct TradingView historical-data connection.
- This is not a trading bot and places no orders. No performance or win-rate is claimed.
- BOS/CHOCH events are emitted only on a fresh close crossing a confirmed pivot level. A pivot uses two candles on each side, so it is confirmed with a two-candle delay.\n- The latest Yahoo Finance candle may still be forming; the API labels it as potentially incomplete and includes its UTC timestamp. Do not treat an intrabar sweep as a confirmed close.\n- FVG and order-block outputs are heuristic candidates, not institutional order-flow data. No backtest, win-rate evidence, persistent signal history, or order execution is implemented.
