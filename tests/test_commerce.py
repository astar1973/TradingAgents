import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from xauusd_app.commerce import (Base, User, Entitlement, require_access, NETWORKS, AMOUNT_ENV, Credentials, OrderRequest)




class PaidAccessEnforcementTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.Session()
        self.user = User(email="paid@example.com", password_hash="test-hash")
        self.db.add(self.user)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_registration_without_entitlement_does_not_grant_access(self):
        with self.assertRaises(HTTPException) as raised:
            require_access(user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 403)

    def test_active_paid_entitlement_grants_access_until_expiry(self):
        self.db.add(Entitlement(
            user_id=self.user.id,
            order_id="order-future",
            product="xauusd-dashboard",
            active=True,
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        ))
        self.db.commit()
        self.assertEqual(require_access(user=self.user, db=self.db).id, self.user.id)

    def test_expired_or_missing_expiry_never_grants_access(self):
        self.db.add(Entitlement(
            user_id=self.user.id,
            order_id="order-no-expiry",
            product="xauusd-dashboard",
            active=True,
            expires_at=None,
        ))
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            require_access(user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 403)

    def test_expired_entitlement_does_not_grant_access(self):
        self.db.add(Entitlement(
            user_id=self.user.id,
            order_id="order-expired",
            product="xauusd-dashboard",
            active=True,
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ))
        self.db.commit()
        with self.assertRaises(HTTPException) as raised:
            require_access(user=self.user, db=self.db)
        self.assertEqual(raised.exception.status_code, 403)


class CommerceSchemaTests(unittest.TestCase):
    def test_only_supported_asset_network_pairs_exist(self):
        self.assertEqual(NETWORKS["USDT"], {
            "TRC20": "WALLET_USDT_TRC20",
            "ERC20": "WALLET_USDT_ERC20",
            "BEP20": "WALLET_USDT_BEP20",
        })
        self.assertEqual(NETWORKS["TRX"], {"TRON": "WALLET_TRX_TRON"})
        self.assertEqual(NETWORKS["ETH"], {"ETHEREUM": "WALLET_ETH_ETHEREUM"})
        self.assertEqual(NETWORKS["BNB"], {"BSC": "WALLET_BNB_BSC"})

    def test_every_supported_network_has_an_amount_setting(self):
        for asset, networks in NETWORKS.items():
            for network in networks:
                self.assertIn((asset, network), AMOUNT_ENV)

    def test_password_policy_requires_twelve_characters(self):
        with self.assertRaises(Exception):
            Credentials(email="user@example.com", password="short")

    def test_order_request_accepts_asset_and_network(self):
        request = OrderRequest(asset="USDT", network="TRC20", plan="quarterly")
        self.assertEqual((request.asset, request.network, request.plan), ("USDT", "TRC20", "quarterly"))

    def test_default_order_plan_is_monthly(self):
        self.assertEqual(OrderRequest(asset="USDT", network="TRC20").plan, "monthly")


if __name__ == "__main__":
    unittest.main()
