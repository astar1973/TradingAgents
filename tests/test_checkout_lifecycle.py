import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from xauusd_app import commerce


class CheckoutLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                    poolclass=StaticPool)
        commerce.Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        app = FastAPI()
        app.include_router(commerce.router)

        def db_override():
            with self.Session() as session:
                yield session

        app.dependency_overrides[commerce.get_db] = db_override
        self.client = TestClient(app, base_url="https://testserver")
        self.env = patch.dict(os.environ, {
            "AUTH_SECRET": "only-a-test-secret-not-production",
            "ADMIN_API_KEY": "test-admin-only",
            "PAYMENTS_ENABLED": "true",
            "MONTHLY_PRICE_USD": "19",
            "QUARTERLY_PRICE_USD": "49",
            "MIN_PAYMENT_CONFIRMATIONS": "12",
            "WALLET_USDT_TRC20": "TEST-NOT-A-REAL-WALLET",
            "TURNSTILE_SECRET_KEY": "",
            "TURNSTILE_SITE_KEY": "",
        })
        self.env.start()
        self.admin = {"X-Admin-Key": "test-admin-only"}
        self.auth = self.register("customer@example.com")
        self.other_auth = self.register("other@example.com")
        self.tx = "ab" * 32

    def tearDown(self):
        self.env.stop()
        self.client.close()
        self.engine.dispose()

    def register(self, email):
        response = self.client.post("/api/commerce/register", json={
            "email": email, "password": "test-password-123"})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def order(self, auth=None, plan="monthly"):
        response = self.client.post("/api/commerce/orders", headers=auth or self.auth,
                                    json={"asset": "USDT", "network": "TRC20", "plan": plan})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def submit(self, order, tx, auth=None):
        return self.client.post(f"/api/commerce/orders/{order['order_id']}/transaction",
                                headers=auth or self.auth, json={"tx_hash": tx})

    def verify(self, order, tx=None, **changes):
        body = {"asset": order["asset"], "network": order["network"],
                "amount_received": order["amount_due"], "confirmations": 12,
                "recipient_matches": True, "explorer_url": "https://example.test/tx/" + (tx or self.tx),
                "review_note": "Simulated manual verification in a unit test"}
        body.update(changes)
        return self.client.post(f"/api/commerce/admin/orders/{order['order_id']}/verify",
                                headers=self.admin, json=body)

    def test_monthly_resume_and_manual_payment_activation(self):
        order = self.order()
        self.assertEqual(order["amount_due"], "19.00")
        self.assertEqual(self.client.get("/api/commerce/guide", headers=self.auth).status_code, 403)
        restored = self.client.get("/api/commerce/orders", headers=self.auth).json()[0]
        self.assertEqual(restored["wallet_address"], order["wallet_address"])
        self.assertEqual(restored["order_id"], order["order_id"])
        self.assertEqual(self.client.get("/api/commerce/orders", headers=self.other_auth).json(), [])
        self.assertEqual(self.submit(order, self.tx, self.other_auth).status_code, 404)
        self.assertEqual(self.submit(order, "bad" * 20).status_code, 422)
        self.assertEqual(self.submit(order, "0x" + self.tx.upper()).status_code, 200)
        self.assertEqual(self.submit(order, self.tx).status_code, 200)
        self.assertEqual(self.client.get("/api/commerce/admin/orders").status_code, 401)
        pending = self.client.get("/api/commerce/admin/orders", headers=self.admin).json()
        self.assertEqual(pending[0]["tx_hash"], self.tx)
        self.assertEqual(pending[0]["wallet_address"], order["wallet_address"])
        before = datetime.now(timezone.utc)
        for invalid in [{"amount_received": "18.99"}, {"amount_received": "NaN"},
                        {"network": "BEP20"}, {"recipient_matches": False}, {"confirmations": 11},
                        {"explorer_url": "https://example.test/another"}]:
            self.assertEqual(self.verify(order, **invalid).status_code, 422, invalid)
        response = self.verify(order, amount_received="19")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/commerce/guide", headers=self.auth).status_code, 200)
        self.assertEqual(self.client.get("/api/commerce/guide", headers=self.other_auth).status_code, 403)
        self.assertEqual(self.client.get("/api/commerce/admin/orders", headers=self.admin).json(), [])
        self.assertTrue(self.verify(order).json()["already_verified"])
        with self.Session() as db:
            ents = db.scalars(select(commerce.Entitlement)).all()
            self.assertEqual(len(ents), 1)
            expiry = ents[0].expires_at.replace(tzinfo=timezone.utc)
            self.assertGreaterEqual(expiry, before + timedelta(days=30))
            self.assertLess(expiry, before + timedelta(days=30, seconds=10))

    def test_duplicate_hash_and_quarterly_renewal(self):
        monthly = self.order()
        quarterly = self.order(plan="quarterly")
        self.assertEqual(quarterly["amount_due"], "49.00")
        self.assertEqual(self.submit(monthly, self.tx).status_code, 200)
        self.assertEqual(self.submit(quarterly, "0x" + self.tx.upper()).status_code, 409)
        self.assertEqual(self.verify(monthly).status_code, 200)
        tx2 = "cd" * 32
        self.assertEqual(self.submit(quarterly, tx2).status_code, 200)
        self.assertEqual(self.verify(quarterly, tx=tx2).status_code, 200)
        with self.Session() as db:
            ends = sorted(e.expires_at for e in db.scalars(select(commerce.Entitlement)).all())
            self.assertEqual(ends[1] - ends[0], timedelta(days=90))

    def test_turnstile_required_fails_closed_when_keys_are_missing(self):
        with patch.dict(os.environ, {"TURNSTILE_REQUIRED": "true",
                                     "TURNSTILE_SECRET_KEY": "",
                                     "TURNSTILE_SITE_KEY": ""}):
            response = self.client.post("/api/commerce/register", json={
                "email": "blocked@example.com", "password": "test-password-123"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("Turnstile is not configured", response.json()["detail"])

    def test_closed_checkout_still_allows_existing_order_submission(self):
        order = self.order()
        with patch.dict(os.environ, {"PAYMENTS_ENABLED": "false"}):
            response = self.client.post("/api/commerce/orders", headers=self.auth,
                                        json={"asset": "USDT", "network": "TRC20"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(self.submit(order, self.tx).status_code, 200)


if __name__ == "__main__":
    unittest.main()
