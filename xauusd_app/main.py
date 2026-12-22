from __future__ import annotations

import json
import os
import time
from datetime import timedelta
from typing import Any
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from fastapi import Depends
from xauusd_app.commerce import router as commerce_router, initialize_commerce, require_access

app = FastAPI(title="ASTAR XAUUSD AI Analyst", version="0.2.0")
os.makedirs("xauusd_app/static", exist_ok=True)

# Protect the dashboard file itself: a plain StaticFiles mount would otherwise
# let unauthenticated visitors bypass the protected "/" route.
@app.get("/static/index.html", response_class=HTMLResponse)
def protected_dashboard_file(user = Depends(require_access)):
    with open("xauusd_app/static/index.html", encoding="utf-8") as f:
        return f.read()

app.mount("/static", StaticFiles(directory="xauusd_app/static"), name="static")
app.include_router(commerce_router)

@app.on_event("startup")
def startup_commerce() -> None:
    initialize_commerce()

_cache: dict[str, tuple[float, pd.DataFrame]] = {}
_tv_latest: dict[str, Any] | None = None

INTERVALS = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "60m"}
PERIODS = {"1m": "5d", "5m": "30d", "15m": "60d", "1h": "730d"}

def fetch_biquote_ohlc(interval: str) -> pd.DataFrame:
    """Fetch closed XAUUSD bars from the public Biquote MT5 reference feed."""
    url = f"https://biquote.io/api/XAUUSD/ohlc?interval={interval}&limit=500"
    request = Request(url, headers={"User-Agent": "XAUUSD-AI-Analyst/0.2"})
    with urlopen(request, timeout=12) as response:
        payload = json.loads(response.read().decode("utf-8"))
    rows = []
    for bar in payload.get("bars", []):
        if bar.get("isOpen", False):
            continue
        rows.append({"time": pd.Timestamp(bar["openTime"]), "open": float(bar["open"]),
                     "high": float(bar["high"]), "low": float(bar["low"]), "close": float(bar["close"]),
                     "volume": float(bar.get("tickVolume", bar.get("volume", 0)) or 0)})
    if len(rows) < 55:
        raise ValueError(f"Biquote returned only {len(rows)} closed candles")
    df = pd.DataFrame(rows).set_index("time").sort_index()
    df.attrs["source"] = "Biquote XAUUSD (MT5 reference feed; not broker-specific Trendo prices)"
    df.attrs["candle_status"] = "Closed candles only"
    return df

def market_data(interval: str) -> pd.DataFrame:
    if interval not in INTERVALS:
        raise HTTPException(400, "Unsupported interval")
    cached = _cache.get(interval)
    if cached and time.time() - cached[0] < 20:
        return cached[1].copy()
    errors = []
    try:
        df = fetch_biquote_ohlc(interval)
        _cache[interval] = (time.time(), df)
        return df.copy()
    except Exception as exc:
        errors.append(f"Biquote: {exc}")
    try:
        import yfinance as yf
        df = yf.download("XAUUSD=X", period=PERIODS[interval], interval=INTERVALS[interval],
                         auto_adjust=True, progress=False, threads=False)
        if df is None or df.empty:
            raise ValueError("No market data returned")
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df.rename(columns={col: str(col).lower() for col in df.columns})
        required = ["open", "high", "low", "close"]
        if not all(col in df.columns for col in required):
            raise ValueError("Market feed did not contain OHLC fields")
        df = df[required + (["volume"] if "volume" in df.columns else [])].dropna()
        df.attrs["source"] = "Yahoo Finance XAUUSD=X (fallback; may be delayed)"
        df.attrs["candle_status"] = "The latest candle may still be forming"
        _cache[interval] = (time.time(), df)
        return df.copy()
    except Exception as exc:
        errors.append(f"Yahoo Finance: {exc}")
        raise HTTPException(503, "All market feeds unavailable: " + " | ".join(errors)) from exc

def enrich(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    x["ema20"] = x.close.ewm(span=20, adjust=False).mean()
    x["ema50"] = x.close.ewm(span=50, adjust=False).mean()
    delta = x.close.diff()
    gain, loss = delta.clip(lower=0), -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    x["rsi"] = (100 - 100 / (1 + rs)).fillna(50)
    prev = x.close.shift(1)
    tr = pd.concat([(x.high-x.low), (x.high-prev).abs(), (x.low-prev).abs()], axis=1).max(axis=1)
    x["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    return x.dropna()

def detect_zones(x: pd.DataFrame) -> dict[str, Any]:
    recent = x.tail(100).reset_index(drop=True)
    atr = float(recent.atr.iloc[-1])
    gaps = []
    for i in range(2, len(recent)):
        a, b = recent.iloc[i-2], recent.iloc[i]
        if float(b.low) > float(a.high):
            gaps.append({"type": "bullish_fvg", "low": round(float(a.high), 3), "high": round(float(b.low), 3), "bar": i})
        elif float(b.high) < float(a.low):
            gaps.append({"type": "bearish_fvg", "low": round(float(b.high), 3), "high": round(float(a.low), 3), "bar": i})
    obs = []
    for i in range(2, len(recent)):
        prev, impulse = recent.iloc[i-1], recent.iloc[i]
        body = abs(float(impulse.close) - float(impulse.open))
        if body >= max(atr * 1.2, 1e-9):
            if float(prev.close) < float(prev.open) and float(impulse.close) > float(impulse.open):
                obs.append({"type": "bullish_ob_candidate", "low": round(float(prev.low), 3), "high": round(float(prev.high), 3), "bar": i-1})
            elif float(prev.close) > float(prev.open) and float(impulse.close) < float(impulse.open):
                obs.append({"type": "bearish_ob_candidate", "low": round(float(prev.low), 3), "high": round(float(prev.high), 3), "bar": i-1})
    return {"fvg": gaps[-5:], "order_block_candidates": obs[-5:],
            "method_note": "Basic candle-based algorithmic detection; requires validation and market-structure filters."}

def trend_label(x: pd.DataFrame) -> str:
    last = x.iloc[-1]
    if last.close > last.ema20 > last.ema50:
        return "Bullish"
    if last.close < last.ema20 < last.ema50:
        return "Bearish"
    return "Neutral / corrective"

def structure(x: pd.DataFrame) -> dict[str, Any]:
    tail = x.tail(80)
    highs, lows = tail.high.to_numpy(), tail.low.to_numpy()
    swing_highs, swing_lows = [], []
    for i in range(2, len(tail)-2):
        if highs[i] == max(highs[i-2:i+3]):
            swing_highs.append(float(highs[i]))
        if lows[i] == min(lows[i-2:i+3]):
            swing_lows.append(float(lows[i]))
    return {"recent_swing_highs": swing_highs[-4:], "recent_swing_lows": swing_lows[-4:]}

def analyze_structure(x: pd.DataFrame) -> dict[str, Any]:
    """Deterministic 2-left/2-right pivot structure; pivots are confirmed, not predictive."""
    tail = x.tail(160).reset_index(drop=True)
    highs, lows = tail.high.to_numpy(), tail.low.to_numpy()
    piv_h, piv_l = [], []
    for i in range(2, len(tail) - 2):
        if highs[i] >= max(highs[i-2:i+3]) and np.count_nonzero(highs[i] == highs[i-2:i+3]) == 1:
            piv_h.append({"index": i, "price": float(highs[i])})
        if lows[i] <= min(lows[i-2:i+3]) and np.count_nonzero(lows[i] == lows[i-2:i+3]) == 1:
            piv_l.append({"index": i, "price": float(lows[i])})
    def label_pair(points: list[dict[str, Any]], high_side: bool) -> list[dict[str, Any]]:
        selected, out = points[-4:], []
        for j, p in enumerate(selected):
            label = "Initial"
            if j > 0:
                prev = selected[j-1]["price"]
                label = ("HH" if p["price"] > prev else "LH") if high_side else ("HL" if p["price"] > prev else "LL")
            out.append({"price": round(p["price"], 3), "label": label})
        return out
    last = tail.iloc[-1]
    last_high = piv_h[-1] if piv_h else None
    last_low = piv_l[-1] if piv_l else None
    high_points, low_points = piv_h[-4:], piv_l[-4:]
    up = len(high_points) >= 2 and len(low_points) >= 2 and high_points[-1]["price"] > high_points[-2]["price"] and low_points[-1]["price"] > low_points[-2]["price"]
    down = len(high_points) >= 2 and len(low_points) >= 2 and high_points[-1]["price"] < high_points[-2]["price"] and low_points[-1]["price"] < low_points[-2]["price"]
    prior_trend = "Bullish" if up else "Bearish" if down else "Undetermined"
    event, event_level = "No fresh break", None
    close, previous_close = float(last.close), float(tail.iloc[-2].close)
    if last_high and previous_close <= last_high["price"] and close > last_high["price"]:
        event, event_level = ("Bullish BOS" if prior_trend != "Bearish" else "Bullish CHOCH"), round(last_high["price"], 3)
    elif last_low and previous_close >= last_low["price"] and close < last_low["price"]:
        event, event_level = ("Bearish BOS" if prior_trend != "Bullish" else "Bearish CHOCH"), round(last_low["price"], 3)
    sweeps = []
    if last_high and float(last.high) > last_high["price"] and close < last_high["price"]:
        sweeps.append({"type": "sweep_buy_side", "level": round(last_high["price"], 3), "note": "Wick above the high, close back below it"})
    if last_low and float(last.low) < last_low["price"] and close > last_low["price"]:
        sweeps.append({"type": "sweep_sell_side", "level": round(last_low["price"], 3), "note": "Wick below the low, close back above it"})
    return {"trend_from_swings": prior_trend, "swing_highs": label_pair(piv_h, True), "swing_lows": label_pair(piv_l, False),
            "latest_structure_event": event, "break_level": event_level, "liquidity_sweeps": sweeps,
            "method_note": "Pivots are confirmed with two candles on each side. BOS/CHOCH is recorded only on a fresh close through the level. This is educational detection, not an entry signal by itself."}

@app.get("/", response_class=HTMLResponse)
def home(user = Depends(require_access)):
    with open("xauusd_app/static/index.html", encoding="utf-8") as f:
        return f.read()

@app.get("/store", response_class=HTMLResponse)
def store():
    with open("xauusd_app/static/store.html", encoding="utf-8") as f:
        return f.read()

@app.get("/admin", response_class=HTMLResponse)
def admin_review_page():
    # This page is only a form; it never exposes order listings or customer data.
    # Every state-changing review request still requires X-Admin-Key in the API.
    with open("xauusd_app/static/admin.html", encoding="utf-8") as f:
        return f.read()

@app.get("/health")
def health():
    return {"status": "ok", "service": "xauusd-ai-analyst", "version": app.version}

@app.get("/api/market")
def market(interval: str = "5m", user = Depends(require_access)):
    df = enrich(market_data(interval))
    if len(df) < 55:
        raise HTTPException(503, "Not enough candles for analysis")
    rows = []
    for idx, row in df.tail(240).iterrows():
        rows.append({"time": int(pd.Timestamp(idx).timestamp()), "open": round(float(row.open), 3),
                     "high": round(float(row.high), 3), "low": round(float(row.low), 3),
                     "close": round(float(row.close), 3), "ema20": round(float(row.ema20), 3),
                     "ema50": round(float(row.ema50), 3)})
    last = df.iloc[-1]
    bias = "Bullish" if last.close > last.ema20 > last.ema50 else "Bearish" if last.close < last.ema20 < last.ema50 else "Neutral / corrective"
    rsi, atr = float(last.rsi), float(last.atr)
    levels = structure(df)
    resistance = [v for v in levels["recent_swing_highs"] if v > float(last.close)]
    support = [v for v in levels["recent_swing_lows"] if v < float(last.close)]
    candle_time = pd.Timestamp(df.index[-1])
    candle_time = candle_time.tz_localize("UTC") if candle_time.tzinfo is None else candle_time.tz_convert("UTC")
    interval_seconds = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}[interval]
    candle_close_time = candle_time + timedelta(seconds=interval_seconds)
    candle_age = max(0, int(time.time() - candle_close_time.timestamp()))
    freshness = "Fresh" if candle_age <= interval_seconds * 2 else f"Stale; {candle_age} seconds since candle close"
    return {"symbol": "XAUUSD", "interval": interval, "source": df.attrs.get("source", "Unknown"),
            "last_candle_time_utc": candle_time.isoformat(), "latest_candle_status": df.attrs.get("candle_status", "Undetermined"),
            "data_freshness": freshness, "candle_age_seconds": candle_age, "price": round(float(last.close), 3),
            "change_pct": round(float((last.close/df.close.iloc[-2]-1)*100), 3), "bias": bias,
            "rsi": round(rsi, 1), "momentum": "Overbought" if rsi >= 70 else "Oversold" if rsi <= 30 else "Neutral",
            "atr": round(atr, 3), "nearest_resistance": min(resistance) if resistance else None,
            "nearest_support": max(support) if support else None, "structure": levels,
            "market_structure": analyze_structure(df), "zones": detect_zones(df), "candles": rows,
            "note": "Educational analysis based on received data; not a definitive signal or trading recommendation."}

@app.get("/api/multi-timeframe")
def multi_timeframe(user = Depends(require_access)):
    results = []
    for tf in ["1m", "5m", "15m", "1h"]:
        data = enrich(market_data(tf))
        if len(data) < 55:
            results.append({"interval": tf, "bias": "Insufficient data", "price": None, "rsi": None})
            continue
        last = data.iloc[-1]
        results.append({"interval": tf, "bias": trend_label(data), "price": round(float(last.close), 3),
                        "rsi": round(float(last.rsi), 1), "atr": round(float(last.atr), 3)})
    usable = [v for v in results if v["bias"] in ["Bullish", "Bearish"]]
    ups, downs = sum(v["bias"] == "Bullish" for v in usable), sum(v["bias"] == "Bearish" for v in usable)
    consensus = "Bullish" if ups >= 3 else "Bearish" if downs >= 3 else "Mixed / no confluence"
    return {"timeframes": results, "consensus": consensus,
            "note": "Confluence is based only on EMA20/EMA50 and is not an entry signal by itself."}

class TVPayload(BaseModel):
    symbol: str = "XAUUSD"
    interval: str
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None

@app.post("/api/tradingview/webhook")
def tradingview_webhook(payload: TVPayload, x_webhook_secret: str | None = Header(default=None)):
    secret = os.getenv("TV_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "TradingView webhook is not configured")
    if x_webhook_secret != secret:
        raise HTTPException(401, "Invalid webhook secret")
    global _tv_latest
    _tv_latest = payload.model_dump()
    return {"accepted": True, "symbol": payload.symbol, "interval": payload.interval}

@app.get("/api/status")
def status():
    return {"market_feed": "Biquote XAUUSD MT5 reference feed with Yahoo Finance fallback",
            "cached_intervals": list(_cache.keys()),
            "tradingview_webhook_configured": bool(os.getenv("TV_WEBHOOK_SECRET")),
            "tradingview_last_payload": _tv_latest,
            "commerce_database_configured": bool(os.getenv("DATABASE_URL")),
            "crypto_payment_mode": "manual_transaction_review_until_gateway_and_onchain_verification_are_configured"}
