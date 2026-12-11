import base64
import hashlib
import hmac
import json
import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from dockledger.billing import ShopifyBillingClient, get_plan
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


class FakeBillingClient:
    created_calls: list[dict] = []
    cancelled_ids: list[str] = []
    active_subs_to_return: list[dict] = []

    def __init__(self, shop_domain: str, access_token: str) -> None:
        self.shop_domain = shop_domain
        self.access_token = access_token

    def create_subscription(self, plan, return_url: str, test_mode: bool | None = None) -> dict:
        FakeBillingClient.created_calls.append(
            {
                "shop": self.shop_domain,
                "plan_id": plan.id,
                "price": plan.price_usd,
                "return_url": return_url,
            }
        )
        return {
            "confirmation_url": f"https://{self.shop_domain}/admin/charges/9911/confirm_recurring",
            "subscription_id": "gid://shopify/AppSubscription/9911",
            "name": f"DockLedger {plan.name} (${plan.price_usd}/mo · {plan.descriptor})",
            "status": "pending",
            "test": True,
            "current_period_end": "2027-01-10T00:00:00Z",
        }

    def cancel_subscription(self, subscription_id: str) -> dict:
        FakeBillingClient.cancelled_ids.append(subscription_id)
        return {
            "subscription_id": subscription_id,
            "name": "DockLedger Starter",
            "status": "cancelled",
        }

    def fetch_active_subscriptions(self) -> list[dict]:
        return list(FakeBillingClient.active_subs_to_return)


class TestShopifyLaunchReadiness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "launch_test.sqlite3"
        self.store = DockLedgerStore(db_path=self.db_path)
        self.shopify = ShopifyGraphQLClient(shop_domain="", access_token="")
        self.hmac_key = "unit-launch-hmac-value"
        self.client_id = "unit-shopify-client-id"
        FakeBillingClient.created_calls = []
        FakeBillingClient.cancelled_ids = []
        FakeBillingClient.active_subs_to_return = []

    def tearDown(self):
        self.tmp.cleanup()

    def _env(self):
        return patch.dict(
            os.environ,
            {
                "SHOPIFY_API_KEY": self.client_id,
                "SHOPIFY_API_SECRET": self.hmac_key,
                "DOCKLEDGER_APP_URL": "https://dockledger.com",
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

            # Valid shop/redact deletes shop batches, subscriptions, and wipes token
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

    def test_managed_billing_tiers_quota_and_two_click_cancel(self):
        shop = "billing-shop.myshopify.com"
        with self._env():
            cookie = self._complete_oauth(shop)

            # Plans list & descriptor check
            st_p, _, body_p = dispatch_request("GET", "/api/billing/plans", b"", self.store, self.shopify)
            self.assertEqual(st_p, 200)
            plans_data = json.loads(body_p.decode("utf-8"))
            self.assertEqual([p["price_usd"] for p in plans_data["plans"]], [0, 29, 79, 199])
            self.assertEqual(plans_data["descriptor"], "DOCKLEDGER.COM")

            # Create 3 batches on Free tier -> 4th hits 402 quota limit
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
            for _ in range(3):
                st, _, _ = dispatch_request(
                    "POST", "/api/batches", batch_payload, self.store, self.shopify, headers={"Cookie": cookie}
                )
                self.assertEqual(st, 201)

            st_over, _, body_over = dispatch_request(
                "POST", "/api/batches", batch_payload, self.store, self.shopify, headers={"Cookie": cookie}
            )
            self.assertEqual(st_over, 402)
            self.assertEqual(json.loads(body_over.decode("utf-8"))["code"], "PLAN_LIMIT_REACHED")

            # Sample packet & free calculator remain unlimited even at Free quota limit
            st_samp, _, _ = dispatch_request(
                "POST", "/api/batches/sample", b"{}", self.store, self.shopify, headers={"Cookie": cookie}
            )
            self.assertEqual(st_samp, 201)

            # Subscribe to Starter ($29) via Shopify Managed Billing
            st_sub, _, body_sub = dispatch_request(
                "POST",
                "/api/billing/subscribe",
                json.dumps({"plan_id": "starter"}).encode("utf-8"),
                self.store,
                self.shopify,
                headers={"Cookie": cookie},
                billing_client_factory=FakeBillingClient,
            )
            self.assertEqual(st_sub, 200)
            sub_res = json.loads(body_sub.decode("utf-8"))
            self.assertIn("confirm_recurring", sub_res["confirmation_url"])
            self.assertEqual(FakeBillingClient.created_calls[0]["price"], 29)

            # Callback must fail with 402 if Shopify hasn't activated subscription yet
            st_cb_fail, _, _ = dispatch_request(
                "GET",
                f"/billing/callback?shop={shop}&plan=starter",
                b"",
                self.store,
                self.shopify,
                headers={"Cookie": cookie},
                billing_client_factory=FakeBillingClient,
            )
            self.assertEqual(st_cb_fail, 402)

            # Once Shopify reports ACTIVE subscription, callback activates Starter plan
            FakeBillingClient.active_subs_to_return = [
                {
                    "id": "gid://shopify/AppSubscription/9911",
                    "name": "DockLedger Starter ($29/mo · DOCKLEDGER.COM)",
                    "status": "ACTIVE",
                    "test": True,
                    "currentPeriodEnd": "2027-01-10T00:00:00Z",
                }
            ]
            st_cb_ok, hdr_cb_ok, _ = dispatch_request(
                "GET",
                f"/billing/callback?shop={shop}&plan=starter",
                b"",
                self.store,
                self.shopify,
                headers={"Cookie": cookie},
                billing_client_factory=FakeBillingClient,
            )
            self.assertEqual(st_cb_ok, 302)
            self.assertIn("billing=confirmed", hdr_cb_ok["Location"])

            # Verify Starter unlocks quota & /billing renders 2-click cancel button
            st_4th, _, _ = dispatch_request(
                "POST", "/api/batches", batch_payload, self.store, self.shopify, headers={"Cookie": cookie}
            )
            self.assertEqual(st_4th, 201)

            st_bill_html, _, body_bill_html = dispatch_request(
                "GET", "/billing", b"", self.store, self.shopify, headers={"Cookie": cookie}
            )
            self.assertEqual(st_bill_html, 200)
            bill_html = body_bill_html.decode("utf-8")
            self.assertIn("Cancel Subscription (Step 1 of 2)", bill_html)
            self.assertIn("Confirm Cancel Now", bill_html)
            self.assertIn("SHOPIFY * DOCKLEDGER (DOCKLEDGER.COM)", bill_html)

            # Execute 2nd click cancel -> cancels Shopify subscription & reverts to Free $0
            st_can, _, body_can = dispatch_request(
                "POST",
                "/api/billing/cancel",
                b"{}",
                self.store,
                self.shopify,
                headers={"Cookie": cookie},
                billing_client_factory=FakeBillingClient,
            )
            self.assertEqual(st_can, 200)
            can_data = json.loads(body_can.decode("utf-8"))
            self.assertEqual(can_data["plan"]["id"], "free")
            self.assertFalse(can_data["can_cancel_in_two_clicks"])
            self.assertEqual(FakeBillingClient.cancelled_ids, ["gid://shopify/AppSubscription/9911"])

    def test_billing_graphql_client_payloads(self):
        captured: list[tuple[str, dict]] = []

        class StubClient(ShopifyBillingClient):
            def __init__(self):
                super().__init__("demo.myshopify.com", "unit-oauth-tok")
                self.gql._graphql = self._fake_gql  # type: ignore[method-assign]

            def _fake_gql(self, query: str, variables=None):
                captured.append((query, variables or {}))
                if "appSubscriptionCreate" in query:
                    return {
                        "appSubscriptionCreate": {
                            "userErrors": [],
                            "confirmationUrl": "https://demo.myshopify.com/confirm",
                            "appSubscription": {
                                "id": "gid://shopify/AppSubscription/55",
                                "name": variables["name"],
                                "status": "PENDING",
                                "test": True,
                                "currentPeriodEnd": "2027-01-01T00:00:00Z",
                            },
                        }
                    }
                return {
                    "appSubscriptionCancel": {
                        "userErrors": [],
                        "appSubscription": {
                            "id": variables["id"],
                            "name": "DockLedger Growth",
                            "status": "CANCELLED",
                        },
                    }
                }

        client = StubClient()
        res = client.create_subscription(get_plan("growth"), "https://dockledger.com/billing/callback", test_mode=True)
        self.assertIn("DOCKLEDGER.COM", res["name"])
        self.assertEqual(captured[0][1]["lineItems"][0]["plan"]["appRecurringPricingDetails"]["price"]["amount"], 79.0)
        cancel_res = client.cancel_subscription("gid://shopify/AppSubscription/55")
        self.assertEqual(cancel_res["status"], "cancelled")

    def test_ssr_marketing_geo_kit_calculator_and_fly_config(self):
        # GEO/SEO files
        for path, needle in [
            ("/robots.txt", "OAI-SearchBot"),
            ("/robots.txt", "PerplexityBot"),
            ("/robots.txt", "ClaudeBot"),
            ("/sitemap.xml", "/vs-stocky"),
            ("/sitemap.xml", "/calculator"),
            ("/llms.txt", "## Pricing"),
            ("/llms.txt", "Starter"),
        ]:
            st, _, payload = dispatch_request("GET", path, b"", self.store, self.shopify)
            self.assertEqual(st, 200)
            self.assertIn(needle, payload.decode("utf-8"))

        # Marketing home, calculator, vs-stocky, privacy, terms, workbench /app
        for path in ["/", "/calculator", "/vs-stocky", "/billing", "/privacy", "/terms", "/app"]:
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

        # Bundled geo_kit.py matches studio template if present
        studio_kit = Path(__file__).resolve().parent.parent.parent / "studio" / "templates" / "geo_kit.py"
        local_kit = Path(__file__).resolve().parent.parent / "dockledger" / "geo_kit.py"
        if studio_kit.is_file():
            self.assertEqual(local_kit.read_text(encoding="utf-8"), studio_kit.read_text(encoding="utf-8"))

        # fly.toml verification
        fly_toml = Path(__file__).resolve().parent.parent / "fly.toml"
        self.assertTrue(fly_toml.is_file())
        fly_text = fly_toml.read_text(encoding="utf-8")
        self.assertIn('destination = "/data"', fly_text)
        self.assertIn('path = "/api/health"', fly_text)
        self.assertIn("internal_port = 8080", fly_text)


if __name__ == "__main__":
    unittest.main()
