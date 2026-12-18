import base64
import hashlib
import hmac
import importlib
import json
import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from dockledger.server import dispatch_request
from dockledger.shopify_client import ShopifyGraphQLClient
from dockledger.storage import DockLedgerStore


def _sign_oauth(params: dict[str, str], secret: str) -> str:
    pairs = sorted((k, v) for k, v in params.items() if k not in {"hmac", "signature"})
    msg = urllib.parse.urlencode(pairs)
    return hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()


def _sign_webhook(raw_body: bytes, secret: str) -> str:
    return base64.b64encode(
        hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    ).decode("ascii")


class TestShopifyLaunchReadiness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "launch_test.sqlite3"
        self.store = DockLedgerStore(db_path=self.db_path)
        self.shopify = ShopifyGraphQLClient(shop_domain="", access_token="")
        self.hmac_key = "unit-launch-hmac-value"
        self.client_id = "unit-shopify-client-id"

    def tearDown(self):
        self.tmp.cleanup()

    def _env(self):
        return patch.dict(
            os.environ,
            {
                "SHOPIFY_API_KEY": self.client_id,
                "SHOPIFY_API_SECRET": self.hmac_key,
                "DOCKLEDGER_APP_URL": "https://dockledger.fly.dev",
            },
            clear=False,
        )

    def _complete_oauth(self, shop: str = "acme-roasters.myshopify.com") -> str:
        with self._env():
            status, headers, _ = dispatch_request(
                "GET", f"/auth/shopify?shop={shop}", b"", self.store, self.shopify
            )
            self.assertEqual(status, 302)
            loc = headers["Location"]
            parsed = urllib.parse.urlparse(loc)
            qs = urllib.parse.parse_qs(parsed.query)
            state = qs["state"][0]

            cb_params = {
                "code": "auth_code_777",
                "shop": shop,
                "state": state,
                "timestamp": "1797000000",
            }
            cb_params["hmac"] = _sign_oauth(cb_params, self.hmac_key)
            cb_query = urllib.parse.urlencode(cb_params)

            def fake_exchange(s, code, key, sec):
                self.assertEqual(s, shop)
                self.assertEqual(code, "auth_code_777")
                return {
                    "access_token": "unit-oauth-tok",
                    "scope": "read_products,read_inventory,write_inventory,read_locations",
                    "location_id": "gid://shopify/Location/1001",
                }

            st2, hdr2, _ = dispatch_request(
                "GET",
                f"/auth/callback?{cb_query}",
                b"",
                self.store,
                self.shopify,
                oauth_exchanger=fake_exchange,
            )
            self.assertEqual(st2, 302)
            self.assertIn(f"/app?shop={shop}&installed=1", hdr2["Location"])
            cookie_hdr = hdr2["Set-Cookie"]
            cookie_pair = cookie_hdr.split(";")[0]
            return cookie_pair

    def test_oauth_flow_security_and_session(self):
        with self._env():
            # Reject invalid shop domains (SSRF / open redirect guard)
            st_bad, _, body_bad = dispatch_request(
                "GET", "/auth/shopify?shop=https://evil.com", b"", self.store, self.shopify
            )
            self.assertEqual(st_bad, 400)
            self.assertIn("Invalid Shopify shop domain", body_bad.decode("utf-8"))

            # Start OAuth
            st, hdrs, _ = dispatch_request(
                "GET",
                "/auth/shopify?shop=CoffeeGear.myshopify.com",
                b"",
                self.store,
                self.shopify,
            )
            self.assertEqual(st, 302)
            auth_url = urllib.parse.urlparse(hdrs["Location"])
            self.assertEqual(auth_url.netloc, "coffeegear.myshopify.com")
            state = urllib.parse.parse_qs(auth_url.query)["state"][0]

            # Tampered HMAC rejected with 401
            bad_cb = {
                "code": "abc",
                "shop": "coffeegear.myshopify.com",
                "state": state,
                "timestamp": "1797000000",
                "hmac": "0" * 64,
            }
            st_hmac, _, _ = dispatch_request(
                "GET",
                f"/auth/callback?{urllib.parse.urlencode(bad_cb)}",
                b"",
                self.store,
                self.shopify,
            )
            self.assertEqual(st_hmac, 401)

            # Valid HMAC + wrong state rejected with 400
            bad_state_params = {
                "code": "abc",
                "shop": "coffeegear.myshopify.com",
                "state": "forged_state",
                "timestamp": "1797000000",
            }
            bad_state_params["hmac"] = _sign_oauth(bad_state_params, self.hmac_key)
            st_state, _, _ = dispatch_request(
                "GET",
                f"/auth/callback?{urllib.parse.urlencode(bad_state_params)}",
                b"",
                self.store,
                self.shopify,
            )
            self.assertEqual(st_state, 400)

        # Complete valid OAuth & verify session cookie
        with self._env():
            cookie = self._complete_oauth("acme-roasters.myshopify.com")
            st_sess, _, body_sess = dispatch_request(
                "GET",
                "/api/auth/session",
                b"",
                self.store,
                self.shopify,
                headers={"Cookie": cookie},
            )
            self.assertEqual(st_sess, 200)
            sess_data = json.loads(body_sess.decode("utf-8"))
            self.assertTrue(sess_data["authenticated"])
            self.assertEqual(sess_data["shop_domain"], "acme-roasters.myshopify.com")

            # Forged cookie must not authenticate
            st_forged, _, body_forged = dispatch_request(
                "GET",
                "/api/auth/session",
                b"",
                self.store,
                self.shopify,
                headers={"Cookie": "dl_shop=acme-roasters.myshopify.com.9999999999.deadbeef"},
            )
            self.assertEqual(st_forged, 200)
            self.assertFalse(json.loads(body_forged.decode("utf-8"))["authenticated"])

    def test_gdpr_webhooks_hmac_and_shop_redaction(self):
        shop = "nordic-brews.myshopify.com"
        with self._env():
            cookie = self._complete_oauth(shop)

            # Seed shop-scoped batch & SKU memory
            st_bat, _, body_bat = dispatch_request(
                "POST",
                "/api/batches",
                json.dumps(
                    {
                        "supplier_name": "Kyoto Kilns",
                        "invoice_number": "KK-2026-1",
                        "lines": [
                            {
                                "supplier_sku": "KK-1",
                                "description": "Ceramic Dripper",
                                "ordered_qty": "10",
                                "pack_size": "1",
                                "unit_price_doc": "15.00",
                                "line_total_doc": "150.00",
                                "shopify_sku": "KETTLE-MATTE-BLK",
                            }
                        ],
                    }
                ).encode("utf-8"),
                self.store,
                self.shopify,
                headers={"Cookie": cookie},
            )
            self.assertEqual(st_bat, 201)
            batch_id = json.loads(body_bat.decode("utf-8"))["id"]

            # Unauthenticated / sandbox cannot read this shop's batch
            st_iso, _, _ = dispatch_request("GET", f"/api/batches/{batch_id}", b"", self.store, self.shopify)
            self.assertEqual(st_iso, 404)

            # Reject invalid HMAC on all mandatory GDPR endpoints with 401
            for path in [
                "/webhooks/gdpr/customers_data_request",
                "/webhooks/gdpr/customers_redact",
                "/webhooks/gdpr/shop_redact",
            ]:
                st_unauth, _, _ = dispatch_request(
                    "POST",
                    path,
                    b'{"shop_domain":"nordic-brews.myshopify.com"}',
                    self.store,
                    self.shopify,
                    headers={"X-Shopify-Hmac-Sha256": "invalid_sig"},
                )
                self.assertEqual(st_unauth, 401)

            # Valid customers/data_request
            dr_body = json.dumps(
                {"shop_id": 111, "shop_domain": shop, "orders_requested": [101, 102]}
            ).encode("utf-8")
            st_dr, _, res_dr = dispatch_request(
                "POST",
                "/webhooks/gdpr/customers_data_request",
                dr_body,
                self.store,
                self.shopify,
                headers={
                    "X-Shopify-Hmac-Sha256": _sign_webhook(dr_body, self.hmac_key),
                    "X-Shopify-Shop-Domain": shop,
                    "X-Shopify-Webhook-Id": "wh-1",
                },
            )
            self.assertEqual(st_dr, 200)
            self.assertFalse(json.loads(res_dr.decode("utf-8"))["customer_pii_stored"])

            # Valid customers/redact via generic /webhooks/gdpr + X-Shopify-Topic
            cr_body = json.dumps(
                {"shop_id": 111, "shop_domain": shop, "orders_to_redact": [101]}
            ).encode("utf-8")
            st_cr, _, res_cr = dispatch_request(
                "POST",
                "/webhooks/gdpr",
                cr_body,
                self.store,
                self.shopify,
                headers={
                    "X-Shopify-Topic": "customers/redact",
                    "X-Shopify-Hmac-Sha256": _sign_webhook(cr_body, self.hmac_key),
                    "X-Shopify-Shop-Domain": shop,
                },
            )
            self.assertEqual(st_cr, 200)
            self.assertTrue(json.loads(res_cr.decode("utf-8"))["redacted"])

            # Valid shop/redact deletes shop batches and wipes token
            sr_body = json.dumps({"shop_id": 111, "shop_domain": shop}).encode("utf-8")
            st_sr, _, res_sr = dispatch_request(
                "POST",
                "/webhooks/gdpr/shop_redact",
                sr_body,
                self.store,
                self.shopify,
                headers={
                    "X-Shopify-Hmac-Sha256": _sign_webhook(sr_body, self.hmac_key),
                    "X-Shopify-Shop-Domain": shop,
                },
            )
            self.assertEqual(st_sr, 200)
            sr_json = json.loads(res_sr.decode("utf-8"))
            self.assertEqual(sr_json["deleted_counts"]["batches_deleted"], 1)
            shop_after = self.store.get_shop(shop, include_token=True)
            self.assertEqual(shop_after["status"], "redacted")
            self.assertEqual(shop_after["access_token"], "")
            self.assertEqual(len(self.store.list_batches(shop_domain=shop)), 0)

    def test_billing_routes_removed_and_batches_unlimited(self):
        # Legacy billing/pricing routes all return 404
        for method, route in [
            ("GET", "/pricing"),
            ("GET", "/billing"),
            ("GET", "/billing/callback"),
            ("GET", "/api/billing/plans"),
            ("GET", "/api/billing/status"),
            ("POST", "/api/billing/subscribe"),
            ("POST", "/api/billing/cancel"),
        ]:
            st, _, _ = dispatch_request(method, route, b"{}" if method == "POST" else b"", self.store, self.shopify)
            self.assertEqual(st, 404, f"Expected 404 for {method} {route}")

        # Billing module is gone
        billing_file = Path(__file__).resolve().parent.parent / "dockledger" / "billing.py"
        self.assertFalse(billing_file.exists())
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module("dockledger.billing")

        # Connected shop has unlimited batch creation (no 3-batch quota / 402 paywall)
        shop = "unlimited-shop.myshopify.com"
        with self._env():
            cookie = self._complete_oauth(shop)
            batch_payload = json.dumps(
                {
                    "supplier_name": "Apex",
                    "invoice_number": "INV-1",
                    "lines": [
                        {
                            "supplier_sku": "KETTLE-MATTE-BLK",
                            "description": "Kettle",
                            "ordered_qty": "2",
                            "pack_size": "1",
                            "unit_price_doc": "20.00",
                            "line_total_doc": "40.00",
                        }
                    ],
                }
            ).encode("utf-8")
            for idx in range(5):
                st, _, _ = dispatch_request(
                    "POST", "/api/batches", batch_payload, self.store, self.shopify, headers={"Cookie": cookie}
                )
                self.assertEqual(st, 201, f"Batch #{idx + 1} should succeed without quota limit")

    def test_ssr_marketing_geo_kit_calculator_and_fly_config(self):
        # GEO/SEO files
        for path, needle in [
            ("/robots.txt", "OAI-SearchBot"),
            ("/robots.txt", "PerplexityBot"),
            ("/robots.txt", "ClaudeBot"),
            ("/sitemap.xml", "/vs-stocky"),
            ("/sitemap.xml", "/calculator"),
            ("/llms.txt", "## License"),
            ("/llms.txt", "MIT"),
        ]:
            st, _, payload = dispatch_request("GET", path, b"", self.store, self.shopify)
            self.assertEqual(st, 200)
            self.assertIn(needle, payload.decode("utf-8"))

        _, _, llms_bytes = dispatch_request("GET", "/llms.txt", b"", self.store, self.shopify)
        llms_text = llms_bytes.decode("utf-8")
        for forbidden in ["## Pricing", "Starter", "Growth", "Scale", "/billing", "/pricing"]:
            self.assertNotIn(forbidden, llms_text)

        _, _, sitemap_bytes = dispatch_request("GET", "/sitemap.xml", b"", self.store, self.shopify)
        sitemap_text = sitemap_bytes.decode("utf-8")
        self.assertNotIn("/billing", sitemap_text)
        self.assertNotIn("/pricing", sitemap_text)

        # Overview home, calculator, vs-stocky, privacy, terms, workbench /app
        for path in ["/", "/calculator", "/vs-stocky", "/privacy", "/terms", "/app"]:
            st, _, payload = dispatch_request("GET", path, b"", self.store, self.shopify)
            self.assertEqual(st, 200, f"Expected 200 for {path}")
            html = payload.decode("utf-8")
            self.assertNotIn("✨", html)
            self.assertNotIn("Supercharge", html)
            self.assertNotIn("AI-powered", html)

        # JSON-LD + Free Calculator on /
        _, _, home_bytes = dispatch_request("GET", "/", b"", self.store, self.shopify)
        home_html = home_bytes.decode("utf-8")
        self.assertIn('"@type": "SoftwareApplication"', home_html)
        self.assertIn('"@type": "FAQPage"', home_html)
        self.assertIn('"@type": "Organization"', home_html)
        self.assertIn('"isAccessibleForFree": true', home_html)
        self.assertNotIn('"@type": "Offer"', home_html)
        self.assertNotIn("/billing", home_html)
        self.assertNotIn("Managed Billing", home_html)
        self.assertIn("Free Landed Cost PDF", home_html)

        # /vs-stocky table from geo_kit
        _, _, vs_bytes = dispatch_request("GET", "/vs-stocky", b"", self.store, self.shopify)
        vs_html = vs_bytes.decode("utf-8")
        self.assertIn("Shopify Stocky (Retired Aug 31, 2026)", vs_html)
        self.assertIn("Enterprise ERPs (Cin7 / Katana)", vs_html)

        # Stateless Free Landed Cost Calculator API (sample + custom + CSV upload)
        st_s, _, body_s = dispatch_request("POST", "/api/calculator/sample", b"{}", self.store, self.shopify)
        self.assertEqual(st_s, 200)
        s_json = json.loads(body_s.decode("utf-8"))
        self.assertTrue(s_json["calculation"]["reconciliation"]["passed"])
        self.assertIn("NewWACUnitCost", s_json["audit_csv"])

        csv_text = "sku,description,ordered_qty,pack_size,unit_price_doc,unit_weight_kg\nSKU-1,Tea Tin,10,5,50.00,0.5\n"
        st_csv, _, body_csv = dispatch_request(
            "POST",
            "/api/calculator/extract",
            json.dumps(
                {
                    "filename": "tea_invoice.csv",
                    "mime_type": "text/csv",
                    "content_base64": base64.b64encode(csv_text.encode("utf-8")).decode("ascii"),
                    "extra_charges": [
                        {
                            "label": "Air Freight",
                            "category": "freight",
                            "amount_doc": "100.00",
                            "currency": "USD",
                            "fx_rate_to_base": "1",
                            "allocation_method": "value",
                        }
                    ],
                }
            ).encode("utf-8"),
            self.store,
            self.shopify,
        )
        self.assertEqual(st_csv, 200)
        csv_calc = json.loads(body_csv.decode("utf-8"))
        self.assertEqual(csv_calc["calculation"]["grand_total_landed_base"], "600.00")

        # geo_kit.py is self-contained (no external sibling studio template dependency)
        seo_src = (Path(__file__).resolve().parent.parent / "dockledger" / "seo.py").read_text(encoding="utf-8")
        local_kit = (Path(__file__).resolve().parent.parent / "dockledger" / "geo_kit.py").read_text(encoding="utf-8")
        self.assertNotIn("STUDIO_GEO_KIT_PATH", seo_src)
        self.assertNotIn("pricing_tiers", local_kit)

        # fly.toml verification
        fly_toml = Path(__file__).resolve().parent.parent / "fly.toml"
        self.assertTrue(fly_toml.is_file())
        fly_text = fly_toml.read_text(encoding="utf-8")
        self.assertIn('destination = "/data"', fly_text)
        self.assertIn('path = "/api/health"', fly_text)
        self.assertIn("internal_port = 8080", fly_text)


if __name__ == "__main__":
    unittest.main()
