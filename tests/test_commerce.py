import unittest

from xauusd_app.commerce import NETWORKS, AMOUNT_ENV, Credentials, OrderRequest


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
