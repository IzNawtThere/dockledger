import base64
import hashlib
import hmac
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from dockledger.exporters import export_landed_audit_csv, export_xero_bill_csv
from dockledger.shopify_client import verify_shopify_oauth_hmac, verify_shopify_webhook_hmac
from dockledger.storage import DockLedgerStore


class TestStorageAndSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.sqlite3"
        self.store = DockLedgerStore(db_path=self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sample_sync_preserves_live_sales_on_rollback(self):
        before = self.store.get_catalog_map()
        kettle_before = before["KETTLE-MATTE-BLK"]
        self.assertEqual(kettle_before.on_hand_qty, Decimal("42"))
        self.assertEqual(kettle_before.current_unit_cost, Decimal("24.80"))

        batch = self.store.create_sample_packet()
        self.assertTrue(batch["calculation"]["can_sync"])
        self.assertTrue(batch["calculation"]["reconciliation"]["passed"])

        # Commit batch (+120 kettles: 20 ctns * 6 pcs/ctn)
        synced = self.store.sync_batch_to_sandbox(batch["id"])
        self.assertEqual(synced["status"], "synced")

        after_sync = self.store.get_catalog_map()["KETTLE-MATTE-BLK"]
        self.assertEqual(after_sync.on_hand_qty, Decimal("162"))
        self.assertNotEqual(after_sync.current_unit_cost, Decimal("24.80"))

        # Simulate 5 live Shopify customer orders selling kettles AFTER sync
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE sandbox_inventory SET on_hand_qty = '157' WHERE sku = 'KETTLE-MATTE-BLK'"
            )

        # Rollback must subtract ONLY our +120 delta (leaving 157 - 120 = 37, NOT overwriting to 42!)
        # AND restore prior unitCost ($24.80)
        rolled = self.store.rollback_batch(batch["id"])
        self.assertEqual(rolled["status"], "rolled_back")
        after_rollback = self.store.get_catalog_map()["KETTLE-MATTE-BLK"]
        self.assertEqual(after_rollback.on_hand_qty, Decimal("37"))
        self.assertEqual(after_rollback.current_unit_cost, Decimal("24.80"))

    def test_supplier_sku_memory_auto_maps_second_invoice(self):
        b1 = self.store.create_batch_from_payload(
            {
                "supplier_name": "Kobe Ceramic Works",
                "invoice_number": "KCW-101",
                "lines": [
                    {
                        "supplier_sku": "KC-99-BLK",
                        "description": "Unrecognized factory code",
                        "ordered_qty": "5",
                        "pack_size": "1",
                        "unit_price_doc": "120.00",
                        "line_total_doc": "600.00",
                    }
                ],
            }
        )
        self.assertEqual(b1["lines"][0]["match_source"], "unmatched")

        # User maps once + sets pack_size=12
        self.store.update_line(
            b1["id"],
            b1["lines"][0]["id"],
            {"shopify_sku": "SCALE-FLOW-PRO", "pack_size": "12"},
        )

        # Second invoice from same supplier auto-maps with 100% memory + remembers pack_size=12
        b2 = self.store.create_batch_from_payload(
            {
                "supplier_name": "  kobe   ceramic works ",
                "invoice_number": "KCW-102",
                "lines": [
                    {
                        "supplier_sku": "kc-99-blk",
                        "description": "Repeat shipment",
                        "ordered_qty": "3",
                        "pack_size": "1",
                        "unit_price_doc": "120.00",
                        "line_total_doc": "360.00",
                    }
                ],
            }
        )
        self.assertEqual(b2["lines"][0]["shopify_sku"], "SCALE-FLOW-PRO")
        self.assertEqual(b2["lines"][0]["match_source"], "memory")
        self.assertEqual(b2["lines"][0]["pack_size"], "12")
        self.assertEqual(b2["lines"][0]["receive_units"], "36")

    def test_exporters_produce_valid_csv(self):
        batch = self.store.create_sample_packet()
        audit_csv = export_landed_audit_csv(batch)
        xero_csv = export_xero_bill_csv(batch)
        self.assertIn("KETTLE-MATTE-BLK", audit_csv)
        self.assertIn("NewWACUnitCost", audit_csv)
        self.assertIn("*ContactName,*InvoiceNumber", xero_csv)
        self.assertIn("Shenzhen Apex Appliances Co., Ltd.", xero_csv)

    def test_shopify_hmac_verifiers(self):
        hmac_key = "unit-test-hmac"
        params = {"code": "abc123", "shop": "demo.myshopify.com", "timestamp": "1733900000"}
        msg = "code=abc123&shop=demo.myshopify.com&timestamp=1733900000"
        sig = hmac.new(hmac_key.encode(), msg.encode(), hashlib.sha256).hexdigest()
        params["hmac"] = sig
        self.assertTrue(verify_shopify_oauth_hmac(params, hmac_key))
        self.assertFalse(verify_shopify_oauth_hmac({**params, "shop": "evil.myshopify.com"}, hmac_key))

        body = b'{"id": 12345}'
        wh_sig = base64.b64encode(hmac.new(hmac_key.encode(), body, hashlib.sha256).digest()).decode()
        self.assertTrue(verify_shopify_webhook_hmac(body, wh_sig, hmac_key))
        self.assertFalse(verify_shopify_webhook_hmac(body, "bad_sig", hmac_key))


if __name__ == "__main__":
    unittest.main()
