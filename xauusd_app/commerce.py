from __future__ import annotations

import os
import re
import uuid
import json
import urllib.request
import urllib.parse
from decimal import Decimal, InvalidOperation, ROUND_UP
from datetime import datetime, timedelta, timezone
from typing import Generator

import jwt
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, create_engine, select, text, or_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

router = APIRouter(prefix="/api/commerce", tags=["commerce"])
password_hash = PasswordHash.recommended()
_engine = None
_SessionLocal = None

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "commerce_users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class Order(Base):
    __tablename__ = "commerce_orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("commerce_users.id"), index=True)
    product: Mapped[str] = mapped_column(String(80), default="ASTAR XAUUSD AI Analyst")
    price_usd: Mapped[float] = mapped_column(Float, default=19.0)
    plan: Mapped[str] = mapped_column(String(20), default="monthly")
    asset: Mapped[str] = mapped_column(String(12))
    network: Mapped[str] = mapped_column(String(20))
    amount_due: Mapped[str] = mapped_column(String(40))
    wallet_address: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default="awaiting_payment", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class Payment(Base):
    __tablename__ = "commerce_payments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id: Mapped[str] = mapped_column(ForeignKey("commerce_orders.id"), unique=True, index=True)
    tx_hash: Mapped[str | None] = mapped_column(String(180), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="not_submitted")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(254), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    explorer_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    confirmations: Mapped[int | None] = mapped_column(nullable=True)

class Entitlement(Base):
    __tablename__ = "commerce_entitlements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("commerce_users.id"), index=True)
    product: Mapped[str] = mapped_column(String(80), default="xauusd-dashboard")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("commerce_orders.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

def initialize_commerce() -> None:
    global _engine, _SessionLocal
    url = os.getenv("DATABASE_URL")
    if not url:
        return
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    _engine = create_engine(url, pool_pre_ping=True, pool_recycle=300)
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    Base.metadata.create_all(_engine)
    # Backward-compatible PostgreSQL migration for existing production tables.
    with _engine.begin() as conn:
        conn.execute(text("ALTER TABLE commerce_orders ADD COLUMN IF NOT EXISTS plan VARCHAR(20) NOT NULL DEFAULT 'monthly'"))
        conn.execute(text("ALTER TABLE commerce_entitlements ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ NULL"))
        conn.execute(text("UPDATE commerce_entitlements SET expires_at = created_at + INTERVAL '30 days' WHERE expires_at IS NULL AND active = TRUE"))
        conn.execute(text("ALTER TABLE commerce_payments ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ NULL"))
        conn.execute(text("ALTER TABLE commerce_payments ADD COLUMN IF NOT EXISTS reviewed_by VARCHAR(254) NULL"))
        conn.execute(text("ALTER TABLE commerce_payments ADD COLUMN IF NOT EXISTS review_note VARCHAR(500) NULL"))
        conn.execute(text("ALTER TABLE commerce_payments ADD COLUMN IF NOT EXISTS explorer_url VARCHAR(500) NULL"))
        conn.execute(text("ALTER TABLE commerce_payments ADD COLUMN IF NOT EXISTS confirmations INTEGER NULL"))

def get_db() -> Generator[Session, None, None]:
    if _SessionLocal is None:
        raise HTTPException(503, "Commerce database is not configured yet")
    db = _SessionLocal()
    try:
        yield db
    finally:
        db.close()

def issue_token(user: User) -> str:
    secret = os.getenv("AUTH_SECRET")
    if not secret:
        raise HTTPException(503, "Authentication is not configured")
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user.id, "email": user.email, "iat": now, "exp": now + timedelta(hours=24)},
                      secret, algorithm="HS256")

def current_user(authorization: str | None = Header(default=None), access_token: str | None = Cookie(default=None), db: Session = Depends(get_db)) -> User:
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else access_token
    if not token:
        raise HTTPException(401, "Login required")
    secret = os.getenv("AUTH_SECRET")
    if not secret:
        raise HTTPException(503, "Authentication is not configured")
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
        user = db.get(User, payload["sub"])
    except Exception:
        user = None
    if not user:
        raise HTTPException(401, "Invalid or expired session")
    return user

def require_access(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
    now = datetime.now(timezone.utc)
    entitlements = db.scalars(select(Entitlement).where(
        Entitlement.user_id == user.id,
        Entitlement.product == "xauusd-dashboard",
        Entitlement.active.is_(True),
        Entitlement.expires_at.is_not(None),
        Entitlement.expires_at > now
    )).all()
    if not entitlements:
        raise HTTPException(403, "Paid dashboard access required or subscription expired")
    return user

def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(key="access_token", value=token, httponly=True, secure=True,
                        samesite="lax", max_age=86400, path="/")

class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    captcha_token: str | None = Field(default=None, max_length=4096)


def verify_turnstile(token: str | None, request: Request) -> None:
    secret = os.getenv("TURNSTILE_SECRET_KEY", "").strip()
    site_key = os.getenv("TURNSTILE_SITE_KEY", "").strip()
    if not secret or not site_key:
        if os.getenv("TURNSTILE_REQUIRED", "false").strip().lower() == "true":
            raise HTTPException(503, "Human verification is required but Turnstile is not configured. Please try again later.")
        return
    if not token:
        raise HTTPException(422, "Complete the human verification challenge")
    payload = urllib.parse.urlencode({
        "secret": secret,
        "response": token,
        "remoteip": request.client.host if request.client else "",
    }).encode()
    challenge = urllib.request.Request(
        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(challenge, timeout=8) as response:
            result = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise HTTPException(503, "Human verification is temporarily unavailable. Please try again.") from exc
    if not result.get("success"):
        raise HTTPException(403, "Human verification failed. Please try again.")


class OrderRequest(BaseModel):
    asset: str
    network: str
    plan: str = "monthly"

class TxRequest(BaseModel):
    tx_hash: str = Field(min_length=20, max_length=180)

class VerificationRequest(BaseModel):
    asset: str = Field(min_length=2, max_length=12)
    network: str = Field(min_length=2, max_length=20)
    amount_received: str = Field(min_length=1, max_length=40)
    confirmations: int = Field(ge=1, le=100000)
    recipient_matches: bool
    explorer_url: str = Field(min_length=12, max_length=500)
    review_note: str = Field(min_length=5, max_length=500)

def canonical_tx_hash(value: str) -> str:
    value = value.strip().lower()
    if value.startswith("0x"):
        value = value[2:]
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise HTTPException(422, "Enter a valid 64-character hexadecimal transaction hash")
    return value

def matching_tx_hash(value: str):
    # Older records may include an EVM 0x prefix or uppercase letters.
    return func.lower(Payment.tx_hash).in_([value, "0x" + value])

def require_admin(x_admin_key: str | None = Header(default=None)):
    expected = os.getenv("ADMIN_API_KEY")
    if not expected or not x_admin_key or not __import__("hmac").compare_digest(x_admin_key, expected):
        raise HTTPException(401, "Admin authorization required")

def amounts_match(received: str, due: str) -> bool:
    try:
        actual, expected = Decimal(received.strip()), Decimal(due.strip())
        return actual.is_finite() and expected.is_finite() and actual > 0 and actual == expected
    except (InvalidOperation, ValueError):
        return False

NETWORKS = {
    "USDT": {"TRC20": "WALLET_USDT_TRC20", "ERC20": "WALLET_USDT_ERC20", "BEP20": "WALLET_USDT_BEP20"},
    "TRX": {"TRON": "WALLET_TRX_TRON"},
    "ETH": {"ETHEREUM": "WALLET_ETH_ETHEREUM"},
    "BNB": {"BSC": "WALLET_BNB_BSC"},
}
AMOUNT_ENV = {
    ("USDT", "TRC20"): "AMOUNT_USDT_TRC20",
    ("USDT", "ERC20"): "AMOUNT_USDT_ERC20",
    ("USDT", "BEP20"): "AMOUNT_USDT_BEP20",
    ("TRX", "TRON"): "AMOUNT_TRX_TRON",
    ("ETH", "ETHEREUM"): "AMOUNT_ETH_ETHEREUM",
    ("BNB", "BSC"): "AMOUNT_BNB_BSC",
}

@router.get("/security-config")
def security_config():
    site_key = os.getenv("TURNSTILE_SITE_KEY", "").strip()
    secret_key = os.getenv("TURNSTILE_SECRET_KEY", "").strip()
    return {"captcha_required": bool(site_key and secret_key), "turnstile_site_key": site_key if site_key and secret_key else None}


@router.post("/register")
def register(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    verify_turnstile(body.captcha_token, request)
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "Invalid email address")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    user = User(email=email, password_hash=password_hash.hash(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    token = issue_token(user)
    set_auth_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "email": user.email}

@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    verify_turnstile(body.captcha_token, request)
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not password_hash.verify(body.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect")
    token = issue_token(user)
    set_auth_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "email": user.email}

@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    entitlements = db.scalars(select(Entitlement).where(
        Entitlement.user_id == user.id,
        Entitlement.product == "xauusd-dashboard",
        Entitlement.active.is_(True),
        Entitlement.expires_at.is_not(None),
        Entitlement.expires_at > now
    )).all()
    return {"email": user.email, "access": [{"product": e.product, "active": e.active, "expires_at": e.expires_at.isoformat() if e.expires_at else None} for e in entitlements]}

@router.post("/orders")
def create_order(body: OrderRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if os.getenv("PAYMENTS_ENABLED", "false").lower() != "true":
        raise HTTPException(503, "Checkout is temporarily closed while subscription and payment verification setup is completed")
    asset, network = body.asset.upper(), body.network.upper()
    plan = body.plan.lower().strip()
    if plan not in ("monthly", "quarterly"):
        raise HTTPException(422, "Unsupported subscription plan")
    if asset not in NETWORKS or network not in NETWORKS[asset]:
        raise HTTPException(422, "Unsupported asset/network combination")
    wallet_env = NETWORKS[asset][network]
    wallet = os.getenv(wallet_env)
    if not wallet:
        raise HTTPException(503, f"Payments for {asset} on {network} are not configured yet")
    price_usd = float(os.getenv("MONTHLY_PRICE_USD", "19") if plan == "monthly" else os.getenv("QUARTERLY_PRICE_USD", "49"))
    if price_usd <= 0:
        raise HTTPException(503, "Product price is not configured correctly")
    if asset == "USDT":
        amount = f"{price_usd:.2f}"
    else:
        symbol = f"{asset}USDT"
        try:
            request = urllib.request.Request(f"https://api.binance.com/api/v3/ticker/price?symbol={symbol}", headers={"User-Agent": "ASTAR-XAUUSD-Commerce/1.0"})
            with urllib.request.urlopen(request, timeout=6) as response:
                market_price = Decimal(json.loads(response.read().decode("utf-8"))["price"])
            if market_price <= 0:
                raise ValueError("Invalid market price")
            precision = 6 if asset == "TRX" else 8
            quantum = Decimal("1").scaleb(-precision)
            amount = str((Decimal(str(price_usd)) / market_price).quantize(quantum, rounding=ROUND_UP))
        except Exception as exc:
            raise HTTPException(503, f"Live {asset}/USDT quote is temporarily unavailable. Please try again.") from exc
    order = Order(user_id=user.id, price_usd=price_usd, plan=plan, asset=asset, network=network, amount_due=amount, wallet_address=wallet)
    db.add(order)
    db.flush()
    db.add(Payment(order_id=order.id))
    db.commit()
    return {"order_id": order.id, "plan": plan, "duration_days": 30 if plan == "monthly" else 90, "price_usd": price_usd, "asset": asset, "network": network,
            "amount_due": amount, "wallet_address": wallet, "status": order.status,
            "warning": "Send only the exact asset on the selected network. Payment is not complete until the transaction is verified."}

@router.post("/orders/{order_id}/transaction")
def submit_transaction(order_id: str, body: TxRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not order or order.user_id != user.id:
        raise HTTPException(404, "Order not found")
    if order.status == "paid":
        raise HTTPException(409, "Order already paid")
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id))
    if not payment:
        raise HTTPException(404, "Payment record not found")
    normalized_hash = canonical_tx_hash(body.tx_hash)
    if payment.tx_hash and payment.tx_hash.strip().lower().removeprefix("0x") == normalized_hash:
        return {"order_id": order.id, "status": order.status, "message": "Transaction already submitted for review."}
    if db.scalar(select(Payment).where(matching_tx_hash(normalized_hash))):
        raise HTTPException(409, "Transaction hash already submitted")
    payment.tx_hash = normalized_hash
    payment.status = "submitted_for_review"
    payment.submitted_at = datetime.now(timezone.utc)
    order.status = "under_review"
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Transaction hash already submitted")
    return {"order_id": order.id, "status": order.status, "message": "Transaction submitted. Access is not activated until verification."}

@router.get("/orders")
def list_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc())).all()
    return [{"order_id": o.id, "plan": o.plan, "duration_days": 30 if o.plan == "monthly" else 90, "price_usd": o.price_usd, "asset": o.asset, "network": o.network,
             "amount_due": o.amount_due, "wallet_address": o.wallet_address, "status": o.status, "created_at": o.created_at.isoformat()} for o in orders]

@router.get("/admin/orders")
def pending_orders(_admin=Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(select(Order, Payment).join(Payment, Payment.order_id == Order.id)
                      .where(Order.status == "under_review", Payment.tx_hash.is_not(None))
                      .order_by(Payment.submitted_at.asc()).limit(100)).all()
    return [{"order_id": o.id, "asset": o.asset, "network": o.network, "plan": o.plan,
             "amount_due": o.amount_due, "wallet_address": o.wallet_address,
             "tx_hash": p.tx_hash, "created_at": o.created_at.isoformat(),
             "submitted_at": p.submitted_at.isoformat() if p.submitted_at else None}
            for o, p in rows]

@router.post("/admin/orders/{order_id}/verify")
def verify_order(order_id: str, body: VerificationRequest, x_admin_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    require_admin(x_admin_key)
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not order:
        raise HTTPException(404, "Order not found")
    if order.status == "paid":
        return {"order_id": order.id, "status": "paid", "already_verified": True}
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id))
    if not payment or not payment.tx_hash:
        raise HTTPException(409, "No transaction hash submitted")
    if body.asset.upper() != order.asset or body.network.upper() != order.network:
        raise HTTPException(422, "Verified asset/network does not match the order")
    if not amounts_match(body.amount_received, order.amount_due):
        raise HTTPException(422, "Verified amount does not match the order amount")
    if not body.recipient_matches:
        raise HTTPException(422, "Recipient address must be confirmed before activation")
    minimum_confirmations = int(os.getenv("MIN_PAYMENT_CONFIRMATIONS", "12"))
    if body.confirmations < minimum_confirmations:
        raise HTTPException(422, f"At least {minimum_confirmations} confirmations are required")
    if not body.explorer_url.startswith("https://"):
        raise HTTPException(422, "A secure public block-explorer URL is required")
    normalized_hash = canonical_tx_hash(payment.tx_hash)
    if normalized_hash not in body.explorer_url.lower():
        raise HTTPException(422, "Explorer URL must point to the exact submitted transaction hash")
    if db.scalar(select(Payment).where(Payment.id != payment.id,
                                      matching_tx_hash(normalized_hash), Payment.status == "verified")):
        raise HTTPException(409, "Transaction has already been verified for another order")
    # This endpoint is a manual admin attestation, not automatic chain verification.
    # The administrator must independently inspect the explorer URL and confirm all fields.
    order.status = "paid"
    payment.status = "verified"
    payment.verified_at = datetime.now(timezone.utc)
    payment.reviewed_by = "admin"
    payment.review_note = body.review_note.strip()
    payment.explorer_url = body.explorer_url.strip()
    payment.confirmations = body.confirmations
    if not db.scalar(select(Entitlement).where(Entitlement.order_id == order.id)):
        # Serialize renewals for the same customer to prevent lost subscription time.
        db.scalar(select(User).where(User.id == order.user_id).with_for_update())
        now = datetime.now(timezone.utc)
        duration_days = 30 if order.plan == "monthly" else 90
        existing = db.scalars(select(Entitlement).where(
            Entitlement.user_id == order.user_id,
            Entitlement.product == "xauusd-dashboard",
            Entitlement.active.is_(True),
            Entitlement.expires_at.is_not(None),
            Entitlement.expires_at > now
        )).all()
        base_expiry = max((e.expires_at if e.expires_at.tzinfo else e.expires_at.replace(tzinfo=timezone.utc)
                           for e in existing if e.expires_at), default=now)
        db.add(Entitlement(user_id=order.user_id, order_id=order.id,
                           created_at=now, expires_at=base_expiry + timedelta(days=duration_days)))
    db.commit()
    return {"order_id": order.id, "status": "paid", "access_activated": True, "reviewed_asset": order.asset, "reviewed_network": order.network, "confirmations": body.confirmations, "explorer_url": body.explorer_url, "review_note": body.review_note}

@router.get("/payment-options")
def payment_options():
    enabled = os.getenv("PAYMENTS_ENABLED", "false").lower() == "true"
    options = []
    for asset, networks in NETWORKS.items():
        for network, wallet_env in networks.items():
            options.append({"asset": asset, "network": network, "configured": enabled and bool(os.getenv(wallet_env))})
    return {"monthly_price_usd": float(os.getenv("MONTHLY_PRICE_USD", "19")), "quarterly_price_usd": float(os.getenv("QUARTERLY_PRICE_USD", "49")), "options": options, "verification": "manual_review",
            "note": "Automatic blockchain verification is not enabled. Never trust screenshots; transaction hashes are reviewed before access is granted."}


@router.get("/guide")
def download_product_guide(user: User = Depends(require_access)):
    """Deliver the product guide only to customers with an active entitlement."""
    from fastapi.responses import Response as FileResponse
    guide = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ASTAR XAUUSD AI Analyst - Customer Guide</title>
<style>body{font:16px/1.7 Arial,sans-serif;max-width:920px;margin:32px auto;padding:0 22px;color:#182438}h1,h2,h3{color:#8b641b}h1{font-size:30px}h2{border-bottom:1px solid #e6dfd0;padding-bottom:7px;margin-top:32px}.note{background:#fff7e5;border-left:4px solid #d5a63d;padding:12px 16px}.step{background:#f5f7fa;border-radius:10px;padding:12px 16px;margin:10px 0}code{background:#eef1f5;padding:2px 5px;border-radius:4px}li{margin:6px 0}a{color:#245ca8}</style></head>
<body><h1>ASTAR XAUUSD AI Analyst</h1><p><b>Customer guide · Version 1.1</b><br>Online XAUUSD market-analysis dashboard</p>
<div class="note"><b>Important:</b> ASTAR is an analysis and education tool, not an automated trading robot, broker, investment adviser or guaranteed signal service. It does not place or manage trades. Gold and leveraged trading are high risk.</div>
<h2>1. What you purchased</h2><p>Your purchase provides an account with access to the ASTAR XAUUSD analysis dashboard for the plan duration selected at checkout: 30 days for Monthly or 90 days for Quarterly. The expiry date is shown in your account. Renewals extend from the current expiry date when you already have active time remaining. Your purchase also includes this customer guide. The application runs in your web browser. You do not need to install an expert advisor, terminal plugin or source-code package. The application source code and ownership rights are not included.</p>
<h2>2. What the dashboard does</h2><ul><li><b>Four chart intervals:</b> 1 minute (M1), 5 minutes (M5), 15 minutes (M15) and 1 hour (H1).</li><li><b>Candlestick chart:</b> displays completed OHLC candles and EMA 20 / EMA 50 overlays.</li><li><b>Trend context:</b> compares EMA 20 and EMA 50 to label a simple bullish, bearish or neutral bias.</li><li><b>Momentum:</b> displays RSI(14) and a basic momentum label.</li><li><b>Volatility:</b> displays ATR(14), which estimates recent price range and does not predict direction.</li><li><b>Multi-timeframe context:</b> shows the EMA-based bias and RSI for M1, M5, M15 and H1, plus a consensus label.</li><li><b>Market structure:</b> classifies confirmed swing highs/lows as HH, HL, LH and LL and displays detected BOS / CHOCH events.</li><li><b>Liquidity sweep candidates:</b> flags selected wick-and-close patterns around recent swing levels.</li><li><b>FVG and Order Block candidates:</b> shows basic candle-pattern zones for further manual review.</li><li><b>Nearby levels:</b> displays the nearest calculated support and resistance levels for the selected interval.</li></ul>
<h2>3. Purchase and account activation</h2>
<div class="step"><b>Step 1 · Create an account.</b><br>Open the official store page, choose English (or another available language), enter an email address and create a strong password of at least 12 characters. Keep your login details private.</div>
<div class="step"><b>Step 2 · Create an order.</b><br>Sign in, select one of the payment assets and networks that the store explicitly shows as configured, then create an order. The order page displays the exact asset, network, amount and destination wallet address.</div>
<div class="step"><b>Step 3 · Send the exact payment.</b><br>From your own wallet or exchange, send the exact amount to the displayed address on the exact selected network. Check the first and last characters of the address and the network before confirming. A transfer on the wrong network or to the wrong address may be irreversible. Allow for the network fee separately.</div>
<div class="step"><b>Step 4 · Submit the transaction hash.</b><br>After the transfer is broadcast, copy its transaction ID / hash (TxID) from your wallet or exchange and submit it in your order page. A screenshot is not proof of payment. Never submit your wallet password, private key or recovery phrase.</div>
<div class="step"><b>Step 5 · Wait for manual review.</b><br>The order status changes to Under review. The seller checks the public blockchain record, including the transaction, recipient, asset, network, amount and confirmations. Submitting a hash does not activate access automatically.</div>
<div class="step"><b>Step 6 · Open your product.</b><br>After the order is approved, sign in and refresh the account/order status. The dashboard link and customer-guide download become available to the account that made the purchase. If approval is not visible yet, do not pay a second time; check the order status first.</div>
<h2>4. Open and set up the dashboard</h2><ol><li>Use the dashboard link shown in your activated account. Sign in with the same account used for the purchase if prompted.</li><li>Open the dashboard in a current version of Chrome, Edge, Firefox or Safari with JavaScript enabled and a stable internet connection.</li><li>Choose your interface language from the language selector: English, Persian, Arabic or Turkish, where available. Persian and Arabic use right-to-left layout.</li><li>Choose the chart interval from the selector. M5 is the default view. Change to M1, M15 or H1 to inspect another interval.</li><li>Press <b>Refresh</b> to request the latest available data. The dashboard also refreshes automatically about once per minute.</li><li>No broker login, API key, wallet connection, MetaTrader installation or TradingView subscription is required to view the dashboard.</li></ol>
<h2>5. How to read each panel</h2>
<h3>Last price and percentage change</h3><p>The displayed last price and percentage change summarize the selected interval's latest available market response. They are reference-feed values and may differ from your broker's bid/ask, spread and execution price.</p>
<h3>EMA 20 / EMA 50 and trend bias</h3><p>EMA means Exponential Moving Average. When EMA 20 is above EMA 50, the dashboard may label the bias bullish; when it is below, bearish; otherwise neutral or corrective. This is a simple trend filter, not a buy/sell instruction. Moving averages lag price and can whipsaw in sideways markets.</p>
<h3>RSI (14)</h3><p>RSI is a momentum oscillator ranging from 0 to 100. Readings above 70 are commonly described as overbought and below 30 as oversold, but these conditions can persist in strong trends. Do not automatically sell above 70 or buy below 30.</p>
<h3>ATR (14)</h3><p>Average True Range estimates recent volatility. A larger ATR means price has recently moved more; it does not say whether price will rise or fall. It can help you understand changing market conditions, but it does not set a safe stop-loss by itself.</p>
<h3>Multi-timeframe confluence</h3><p>The M1, M5, M15 and H1 rows show the direction label and RSI for each interval. The consensus is based on EMA 20 / EMA 50 alignment only. It is not a weighted AI prediction and is not an entry signal. When short and higher intervals disagree, treat the market as mixed rather than forcing a trade idea.</p>
<h3>Market structure: HH, HL, LH, LL, BOS and CHOCH</h3><ul><li><b>HH:</b> higher high; a confirmed swing high above the previous confirmed swing high.</li><li><b>HL:</b> higher low; a confirmed swing low above the previous confirmed swing low.</li><li><b>LH:</b> lower high; a confirmed swing high below the previous confirmed swing high.</li><li><b>LL:</b> lower low; a confirmed swing low below the previous confirmed swing low.</li><li><b>BOS:</b> break of structure, a fresh completed-candle close beyond a confirmed swing level in the prevailing structural direction.</li><li><b>CHOCH:</b> change of character, a fresh completed-candle break that may warn of a change in the prior structural direction.</li></ul><p class="note">Pivot points are confirmed using two candles on each side. This means the swing label is delayed by two candles by design. A late confirmation is not a real-time prediction.</p>
<h3>Liquidity sweep candidates</h3><p>The dashboard looks for selected candle wicks that move beyond a recent swing level and then close back inside. This is a heuristic pattern flag. It cannot see the full order book, resting orders, dealer positioning or actual institutional order flow.</p>
<h3>FVG and Order Block candidates</h3><p>FVG (Fair Value Gap) and Order Block labels are generated from simple candle-based rules. They are candidate zones, not verified institutional footprints. A zone can fail, be invalidated or be irrelevant in the broader context. Always inspect the candles and surrounding structure yourself.</p>
<h3>Support, resistance and data status</h3><p>Nearest support and resistance are calculated from available recent price structure. The data panel shows the feed source, latest candle time (UTC), whether the latest candle is closed and the freshness note. If data is stale, unavailable or inconsistent with your broker, do not treat it as current trade information.</p>
<h2>6. A cautious analysis workflow</h2><ol><li>Start with H1 to understand the broader direction and important structure.</li><li>Check M15 to see whether the intermediate structure agrees or is correcting.</li><li>Use M5 for the main short-term view and M1 only for closer inspection, not as a substitute for context.</li><li>Compare EMA bias and RSI across intervals. Mixed readings mean uncertainty, not an invitation to guess.</li><li>Review confirmed swing points, fresh BOS / CHOCH and nearby support/resistance.</li><li>Inspect any FVG / OB or sweep candidate manually and check whether it has already been invalidated.</li><li>Verify the live quote and spread on your own broker. Define your own entry, invalidation, position size and maximum loss before any trade.</li><li>If anything is unclear, stay out. No dashboard can remove market risk.</li></ol>
<h2>7. Market data and technical limitations</h2><p>The current application uses third-party reference feeds (Biquote as the primary source and Yahoo Finance as a fallback). These are not a dedicated feed from your broker and may differ, lag or become unavailable. The dashboard does not guarantee tick-by-tick accuracy. If all feeds fail, data may be unavailable rather than fabricated.</p><p>Some detections are intentionally simplified. The app does not currently provide a validated backtest, verified win rate, historical signal-performance report, automatic entry/exit alerts, broker execution, trade management or personalized investment recommendations. The multi-timeframe consensus is EMA alignment, not a machine-learning forecast.</p>
<h2>8. Troubleshooting</h2><ul><li><b>Dashboard says access is required:</b> confirm you are signed in with the purchasing email and that the order status is Paid / access active. Refresh the account page.</li><li><b>Order is Under review:</b> wait for the manual review. Do not submit a second payment or a duplicate order without checking first.</li><li><b>Chart is blank or data unavailable:</b> refresh once, check your internet connection and try again later. A third-party feed may be temporarily unavailable.</li><li><b>Price differs from your broker:</b> compare feed source and timestamp, then use your broker's own quote for any actual trade decision.</li><li><b>Language looks wrong:</b> select the desired language again. Clear the page's cached site data only if the language selector does not respond.</li><li><b>Do not share secrets:</b> support staff do not need your wallet seed phrase, private key, exchange password or broker password.</li></ul>
<h2>9. Responsible use and risk disclosure</h2><p>Trading XAUUSD, CFDs and leveraged products can cause rapid losses. Past market behavior does not predict future results. ASTAR is provided for technical analysis and educational purposes only. It is not financial, investment, tax or legal advice, and it does not recommend any specific transaction. No profits, returns, accuracy, win rate or trading outcome are promised. You are responsible for your decisions and for complying with the rules that apply in your jurisdiction.</p>
<h2>10. Product scope</h2><p>Included: online dashboard access for an approved account and this customer guide. Not included: source code, a downloadable trading robot, broker connection, automated orders, personalized trade calls, guaranteed support response times or guaranteed data uptime.</p>
<hr><p><b>ASTAR XAUUSD AI Analyst</b> · Customer guide · Keep this document for reference.</p></body></html>"""
    return FileResponse(content=guide, media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="ASTAR-XAUUSD-Product-Guide.html"',
                                 "Cache-Control": "private, no-store"})

