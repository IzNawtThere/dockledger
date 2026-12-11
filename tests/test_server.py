import json
import tempfile
import unittest
from pathlib import Path

from dockledger.server import dispatch_request
from dockledger.shopify_client import ShopifyGraphQLClient
from dockledger.storage import DockLedgerStore


class TestServerAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "server_test.sqlite3"
        self.store = DockLedgerStore(db_path=self.db_path)
        self.shopify = ShopifyGraphQLClient(shop_domain="", access_token="")

    def tearDown(self):
        self.tmp.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None):
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        status, headers, payload = dispatch_request(method, path, raw, self.store, self.shopify)
        text = payload.decode("utf-8")
        if "application/json" in headers.get("Content-Type", ""):
            return status, json.loads(text)
        return status, text

    def test_full_http_lifecycle(self):
        # UI & health
        status, html = self._req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("DockLedger", html)

        status, health = self._req("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])

        # Load sample 3-doc packet
        status, batch = self._req("POST", "/api/batches/sample", {})
        self.assertEqual(status, 201)
        batch_id = batch["id"]
        self.assertEqual(batch["status"], "draft")
        self.assertEqual(len(batch["lines"]), 4)
        self.assertEqual(len(batch["extra_charges"]), 2)

        # Add a third extra charge (local trucking)
        status, batch = self._req(
            "POST",
            f"/api/batches/{batch_id}/charges",
            {
                "label": "Port Drayage Trucking",
                "category": "handling",
                "amount_doc": "150.00",
                "currency": "USD",
                "fx_rate_to_base": "1",
                "allocation_method": "equal",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(len(batch["extra_charges"]), 3)

        # Update allocation method via PATCH
        charge_id = batch["extra_charges"][2]["id"]
        status, batch = self._req(
            "PATCH",
            f"/api/batches/{batch_id}/charges/{charge_id}",
            {"allocation_method": "value"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(batch["extra_charges"][2]["allocation_method"], "value")

        # Sync to Shopify sandbox
        status, synced = self._req("POST", f"/api/batches/{batch_id}/sync", {})
        self.assertEqual(status, 200)
        self.assertEqual(synced["status"], "synced")

        # Export Xero CSV & Audit CSV
        status, xero_csv = self._req("GET", f"/api/batches/{batch_id}/export?format=xero")
        self.assertEqual(status, 200)
        self.assertIn("*ContactName", xero_csv)

        status, audit_csv = self._req("GET", f"/api/batches/{batch_id}/export?format=audit")
        self.assertEqual(status, 200)
        self.assertIn("NewWACUnitCost", audit_csv)

        # 1-Click Rollback
        status, rolled = self._req("POST", f"/api/batches/{batch_id}/rollback", {})
        self.assertEqual(status, 200)
        self.assertEqual(rolled["status"], "rolled_back")

        # Usage tracker
        status, usage = self._req("GET", "/api/usage")
        self.assertEqual(status, 200)
        self.assertEqual(usage["monthly_credit_usd"], 200.0)
        self.assertGreater(usage["est_batches_remaining_on_credits"], 1000)


if __name__ == "__main__":
    unittest.main()
