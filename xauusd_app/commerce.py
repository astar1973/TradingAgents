from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Generator

import jwt
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, create_engine, select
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
    price_usd: Mapped[float] = mapped_column(Float, default=100.0)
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

class Entitlement(Base):
    __tablename__ = "commerce_entitlements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("commerce_users.id"), index=True)
    product: Mapped[str] = mapped_column(String(80), default="xauusd-dashboard")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("commerce_orders.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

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
    entitlement = db.scalar(select(Entitlement).where(
        Entitlement.user_id == user.id,
        Entitlement.product == "xauusd-dashboard",
        Entitlement.active.is_(True)
    ))
    if not entitlement:
        raise HTTPException(403, "Paid dashboard access required")
    return user

def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(key="access_token", value=token, httponly=True, secure=True,
                        samesite="lax", max_age=86400, path="/")

class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=128)

class OrderRequest(BaseModel):
    asset: str
    network: str

class TxRequest(BaseModel):
    tx_hash: str = Field(min_length=20, max_length=180)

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

@router.post("/register")
def register(body: Credentials, response: Response, db: Session = Depends(get_db)):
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
def login(body: Credentials, response: Response, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not password_hash.verify(body.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect")
    token = issue_token(user)
    set_auth_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "email": user.email}

@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    entitlements = db.scalars(select(Entitlement).where(Entitlement.user_id == user.id, Entitlement.active.is_(True))).all()
    return {"email": user.email, "access": [{"product": e.product, "active": e.active} for e in entitlements]}

@router.post("/orders")
def create_order(body: OrderRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    asset, network = body.asset.upper(), body.network.upper()
    if asset not in NETWORKS or network not in NETWORKS[asset]:
        raise HTTPException(422, "Unsupported asset/network combination")
    wallet_env = NETWORKS[asset][network]
    wallet = os.getenv(wallet_env)
    amount = os.getenv(AMOUNT_ENV[(asset, network)])
    if not wallet or not amount:
        raise HTTPException(503, f"Payments for {asset} on {network} are not configured yet")
    order = Order(user_id=user.id, asset=asset, network=network, amount_due=amount, wallet_address=wallet)
    db.add(order)
    db.flush()
    db.add(Payment(order_id=order.id))
    db.commit()
    return {"order_id": order.id, "price_usd": 100, "asset": asset, "network": network,
            "amount_due": amount, "wallet_address": wallet, "status": order.status,
            "warning": "Send only the exact asset on the selected network. Payment is not complete until the transaction is verified."}

@router.post("/orders/{order_id}/transaction")
def submit_transaction(order_id: str, body: TxRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise HTTPException(404, "Order not found")
    if order.status == "paid":
        raise HTTPException(409, "Order already paid")
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id))
    if not payment:
        raise HTTPException(404, "Payment record not found")
    if db.scalar(select(Payment).where(Payment.tx_hash == body.tx_hash.strip())):
        raise HTTPException(409, "Transaction hash already submitted")
    payment.tx_hash = body.tx_hash.strip()
    payment.status = "submitted_for_review"
    payment.submitted_at = datetime.now(timezone.utc)
    order.status = "under_review"
    db.commit()
    return {"order_id": order.id, "status": order.status, "message": "Transaction submitted. Access is not activated until verification."}

@router.get("/orders")
def list_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc())).all()
    return [{"order_id": o.id, "price_usd": o.price_usd, "asset": o.asset, "network": o.network,
             "amount_due": o.amount_due, "status": o.status, "created_at": o.created_at.isoformat()} for o in orders]

@router.post("/admin/orders/{order_id}/verify")
def verify_order(order_id: str, x_admin_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    expected = os.getenv("ADMIN_API_KEY")
    if not expected or not x_admin_key or not __import__("hmac").compare_digest(x_admin_key, expected):
        raise HTTPException(401, "Admin authorization required")
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    if order.status == "paid":
        return {"order_id": order.id, "status": "paid", "already_verified": True}
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id))
    if not payment or not payment.tx_hash:
        raise HTTPException(409, "No transaction hash submitted")
    order.status = "paid"
    payment.status = "verified"
    if not db.scalar(select(Entitlement).where(Entitlement.order_id == order.id)):
        db.add(Entitlement(user_id=order.user_id, order_id=order.id))
    db.commit()
    return {"order_id": order.id, "status": "paid", "access_activated": True}

@router.get("/payment-options")
def payment_options():
    options = []
    for asset, networks in NETWORKS.items():
        for network, wallet_env in networks.items():
            options.append({"asset": asset, "network": network, "configured": bool(os.getenv(wallet_env) and os.getenv(AMOUNT_ENV[(asset, network)]))})
    return {"price_usd": 100, "options": options, "verification": "manual_review",
            "note": "Automatic blockchain verification is not enabled. Never trust screenshots; transaction hashes are reviewed before access is granted."}
