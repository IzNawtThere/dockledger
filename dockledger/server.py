"""Zero-dependency HTTP server, Shopify OAuth, GDPR webhooks, Managed Billing & SSR/GEO router.

Separates pure `dispatch_request(...)` routing from `ThreadingHTTPServer` so every route
is unit-testable in-process without binding sockets and trivially portable to serverless runtimes.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.parse
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from .billing import (
    REFUND_POLICY_SUMMARY,
    SHOPIFY_INVOICE_DESCRIPTOR,
    STATEMENT_DESCRIPTOR,
    ShopifyBillingClient,
    get_plan,
    list_plans,
)
from .calculator import get_sample_calculator_payload, parse_csv_invoice_bytes, run_calculator_preview
from .claude_extractor import DEFAULT_MODEL, extract_document_with_claude
from .exporters import export_landed_audit_csv, export_xero_bill_csv
from .marketing import (
    render_billing_page,
    render_calculator_page,
    render_marketing_home,
    render_privacy_page,
    render_terms_page,
    render_vs_stocky_page,
)
from .seo import render_llms_txt, render_robots_txt, render_sitemap_xml
from .shopify_client import (
    ShopifyGraphQLClient,
    build_oauth_authorize_url,
    exchange_oauth_code,
    get_shopify_app_credentials,
    sign_session_token,
    validate_shop_domain,
    verify_session_token,
    verify_shopify_oauth_hmac,
    verify_shopify_webhook_hmac,
)
from .storage import DockLedgerStore

STATIC_DIR = Path(__file__).parent / "static"
SESSION_COOKIE_NAME = "dl_shop"


def _json_resp(
    status: int, data: Any, extra_headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    raw = json.dumps(data, indent=2).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}
    if extra_headers:
        headers.update(extra_headers)
    return status, headers, raw


def _text_resp(
    status: int,
    body: str,
    content_type: str,
    filename: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers = {"Content-Type": content_type}
    if filename:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    if extra_headers:
        headers.update(extra_headers)
    return status, headers, body.encode("utf-8")


def _redirect_resp(
    location: str, extra_headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    headers = {"Location": location, "Cache-Control": "no-store"}
    if extra_headers:
        headers.update(extra_headers)
    return HTTPStatus.FOUND, headers, b""


def _resolve_base_url(headers: dict[str, str]) -> str:
    configured = (
        os.environ.get("DOCKLEDGER_APP_URL", "").strip()
        or os.environ.get("APP_URL", "").strip()
    )
    if configured:
        return configured.rstrip("/")
    host = headers.get("x-forwarded-host") or headers.get("host") or ""
    if host:
        proto = headers.get("x-forwarded-proto") or ("https" if ".fly.dev" in host else "http")
        return f"{proto}://{host}".rstrip("/")
    return "http://127.0.0.1:8765"


def _session_cookie_header(value: str, base_url: str, max_age: int | None = None) -> str:
    parts = [f"{SESSION_COOKIE_NAME}={value}", "HttpOnly", "Path=/", "SameSite=Lax"]
    if base_url.startswith("https://"):
        parts.append("Secure")
    if max_age is not None:
        parts.append(f"Max-Age={max_age}")
    return "; ".join(parts)


def _get_session_shop(headers: dict[str, str], store: DockLedgerStore) -> str:
    cookie_hdr = headers.get("cookie", "")
    if not cookie_hdr:
        return ""
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_hdr)
    except Exception:  # noqa: BLE001
        return ""
    morsel = cookie.get(SESSION_COOKIE_NAME)
    if not morsel or not morsel.value:
        return ""
    verified = verify_session_token(morsel.value, store.get_cookie_secret())
    return verified or ""


def _resolve_shopify_client(
    active_shop: str,
    store: DockLedgerStore,
    default_shopify: ShopifyGraphQLClient,
) -> ShopifyGraphQLClient:
    if active_shop:
        shop_rec = store.get_shop(active_shop, include_token=True)
        if shop_rec and shop_rec.get("status") == "active" and shop_rec.get("access_token"):
            return ShopifyGraphQLClient(
                shop_domain=active_shop,
                access_token=shop_rec["access_token"],
                location_id=shop_rec.get("location_id") or "",
            )
    return default_shopify


def _get_authorized_batch(
    store: DockLedgerStore, batch_id: str, active_shop: str
) -> dict[str, Any]:
    batch = store.get_batch(batch_id)
    if (batch.get("shop_domain") or "") != active_shop:
        raise KeyError(f"Batch not found: {batch_id}")
    return batch


def dispatch_request(
    method: str,
    raw_path: str,
    body_bytes: bytes,
    store: DockLedgerStore,
    shopify: ShopifyGraphQLClient,
    headers: dict[str, str] | None = None,
    oauth_exchanger: Callable[[str, str, str, str], dict[str, Any]] | None = None,
    billing_client_factory: Callable[[str, str], Any] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    norm_headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    parsed = urllib.parse.urlparse(raw_path)
    path = parsed.path.rstrip("/") or "/"
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    flat_query = {k: vals[0] if vals else "" for k, vals in query.items()}
    parts = [p for p in path.split("/") if p]
    method_upper = method.upper()

    base_url = _resolve_base_url(norm_headers)
    claude_configured = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    active_shop = _get_session_shop(norm_headers, store)
    billing_factory = billing_client_factory or ShopifyBillingClient

    try:
        # --------------------------------------------------------------
        # GET: SSR Marketing, GEO/SEO Artifacts, OAuth & Workbench API
        # --------------------------------------------------------------
        if method_upper == "GET":
            if path == "/robots.txt":
                return _text_resp(HTTPStatus.OK, render_robots_txt(base_url), "text/plain; charset=utf-8")

            if path == "/sitemap.xml":
                return _text_resp(HTTPStatus.OK, render_sitemap_xml(base_url), "application/xml; charset=utf-8")

            if path == "/llms.txt":
                return _text_resp(HTTPStatus.OK, render_llms_txt(base_url), "text/plain; charset=utf-8")

            if path == "/":
                # Support Shopify App URL installed at `/` when `?shop=...` + (`hmac` or `host`) arrive
                if flat_query.get("shop") and (
                    flat_query.get("hmac") or flat_query.get("host") or flat_query.get("embedded")
                ):
                    shop = validate_shop_domain(flat_query["shop"])
                    shop_rec = store.get_shop(shop)
                    if shop_rec and shop_rec.get("status") == "active" and shop_rec.get("has_token"):
                        return _redirect_resp(f"/app?shop={urllib.parse.quote(shop)}")
                    qs = urllib.parse.urlencode({"shop": shop})
                    return _redirect_resp(f"/auth/shopify?{qs}")
                return _text_resp(
                    HTTPStatus.OK,
                    render_marketing_home(base_url, claude_configured, connected_shop=active_shop or None),
                    "text/html; charset=utf-8",
                )

            if path == "/calculator":
                return _text_resp(
                    HTTPStatus.OK,
                    render_calculator_page(base_url, claude_configured),
                    "text/html; charset=utf-8",
                )

            if path == "/vs-stocky":
                return _text_resp(
                    HTTPStatus.OK,
                    render_vs_stocky_page(base_url),
                    "text/html; charset=utf-8",
                )

            if path == "/billing":
                billing_status = store.get_shop_billing_status(active_shop)
                return _text_resp(
                    HTTPStatus.OK,
                    render_billing_page(base_url, billing_status),
                    "text/html; charset=utf-8",
                )

            if path == "/privacy":
                return _text_resp(HTTPStatus.OK, render_privacy_page(base_url), "text/html; charset=utf-8")

            if path == "/terms":
                return _text_resp(HTTPStatus.OK, render_terms_page(base_url), "text/html; charset=utf-8")

            if path == "/app":
                if flat_query.get("shop") and flat_query.get("hmac"):
                    shop = validate_shop_domain(flat_query["shop"])
                    shop_rec = store.get_shop(shop)
                    if not shop_rec or shop_rec.get("status") != "active" or not shop_rec.get("has_token"):
                        return _redirect_resp(f"/auth/shopify?shop={urllib.parse.quote(shop)}")
                html_doc = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
                return _text_resp(HTTPStatus.OK, html_doc, "text/html; charset=utf-8")

            if path == "/auth/shopify":
                shop = validate_shop_domain(flat_query.get("shop", ""))
                api_key, _api_secret, scopes = get_shopify_app_credentials()
                if not api_key:
                    return _json_resp(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {"error": "Shopify OAuth is not configured. Set SHOPIFY_API_KEY and SHOPIFY_API_SECRET."},
                    )
                state = store.create_oauth_state(shop, host=flat_query.get("host", ""))
                redirect_uri = f"{base_url}/auth/callback"
                auth_url = build_oauth_authorize_url(
                    shop_domain=shop,
                    api_key=api_key,
                    scopes=scopes,
                    redirect_uri=redirect_uri,
                    state=state,
                )
                return _redirect_resp(auth_url)

            if path == "/auth/callback":
                shop = validate_shop_domain(flat_query.get("shop", ""))
                code = flat_query.get("code", "")
                state = flat_query.get("state", "")
                api_key, api_secret, default_scopes = get_shopify_app_credentials()
                if not api_key or not api_secret:
                    return _json_resp(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {"error": "Shopify OAuth is not configured. Set SHOPIFY_API_KEY and SHOPIFY_API_SECRET."},
                    )
                if not verify_shopify_oauth_hmac(flat_query, api_secret):
                    return _json_resp(
                        HTTPStatus.UNAUTHORIZED,
                        {"error": "Invalid Shopify OAuth HMAC signature."},
                    )
                if not store.consume_oauth_state(state, shop):
                    return _json_resp(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Invalid, expired, or already-used OAuth state nonce."},
                    )
                if not code:
                    return _json_resp(HTTPStatus.BAD_REQUEST, {"error": "Missing OAuth authorization code."})

                exchanger = oauth_exchanger or exchange_oauth_code
                token_data = exchanger(shop, code, api_key, api_secret)
                access_token = str(token_data.get("access_token") or "")
                granted_scope = str(token_data.get("scope") or default_scopes)
                location_id = str(token_data.get("location_id") or "")
                if not location_id and oauth_exchanger is None:
                    try:
                        location_id = ShopifyGraphQLClient(
                            shop_domain=shop, access_token=access_token
                        ).fetch_primary_location_id()
                    except Exception:  # noqa: BLE001
                        location_id = ""

                store.upsert_shop(
                    shop_domain=shop,
                    access_token=access_token,
                    scope=granted_scope,
                    location_id=location_id,
                )
                session_val = sign_session_token(shop, store.get_cookie_secret())
                cookie_hdr = _session_cookie_header(session_val, base_url)
                return _redirect_resp(
                    f"/app?shop={urllib.parse.quote(shop)}&installed=1",
                    extra_headers={"Set-Cookie": cookie_hdr},
                )

            if path == "/billing/callback":
                raw_shop = flat_query.get("shop", "") or active_shop
                plan_id = flat_query.get("plan", "starter")
                if not raw_shop:
                    return _redirect_resp("/billing")
                shop = validate_shop_domain(raw_shop)
                shop_rec = store.get_shop(shop, include_token=True)
                if not shop_rec or not shop_rec.get("access_token"):
                    return _json_resp(
                        HTTPStatus.UNAUTHORIZED,
                        {"error": "Shop is not authenticated for billing confirmation."},
                    )
                plan = get_plan(plan_id)
                client = billing_factory(shop, shop_rec["access_token"])
                active_subs = client.fetch_active_subscriptions()
                matched_sub = None
                for s in active_subs:
                    if str(s.get("status", "")).upper() == "ACTIVE":
                        matched_sub = s
                        break
                if not matched_sub:
                    return _json_resp(
                        HTTPStatus.PAYMENT_REQUIRED,
                        {"error": "Shopify did not confirm an ACTIVE subscription for this store."},
                    )
                store.create_or_update_subscription(
                    shop_domain=shop,
                    plan_id=plan.id,
                    status="active",
                    shopify_subscription_id=str(matched_sub.get("id") or ""),
                    test_mode=bool(matched_sub.get("test", False)),
                    current_period_end=str(matched_sub.get("currentPeriodEnd") or ""),
                    event_type="shopify_billing_confirmed",
                )
                return _redirect_resp(f"/app?shop={urllib.parse.quote(shop)}&billing=confirmed")

            if path == "/api/auth/session":
                shop_info = store.get_shop(active_shop) if active_shop else None
                return _json_resp(
                    HTTPStatus.OK,
                    {
                        "authenticated": bool(active_shop and shop_info and shop_info.get("status") == "active"),
                        "shop_domain": active_shop,
                        "shop": shop_info,
                    },
                )

            if path == "/api/billing/plans":
                return _json_resp(
                    HTTPStatus.OK,
                    {
                        "plans": list_plans(),
                        "descriptor": STATEMENT_DESCRIPTOR,
                        "shopify_descriptor": SHOPIFY_INVOICE_DESCRIPTOR,
                        "refund_policy": REFUND_POLICY_SUMMARY,
                    },
                )

            if path == "/api/billing/status":
                return _json_resp(HTTPStatus.OK, store.get_shop_billing_status(active_shop))

            if path == "/api/health":
                active_shopify = _resolve_shopify_client(active_shop, store, shopify)
                return _json_resp(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "claude_api_configured": claude_configured,
                        "claude_model": DEFAULT_MODEL,
                        "shopify_live_configured": active_shopify.is_configured,
                        "shopify_oauth_configured": bool(get_shopify_app_credentials()[0]),
                        "connected_shop": active_shop,
                        "db_path": str(store.db_path),
                    },
                )

            if path == "/api/catalog":
                return _json_resp(HTTPStatus.OK, {"items": [s.to_dict() for s in store.get_catalog()]})

            if path == "/api/usage":
                return _json_resp(HTTPStatus.OK, store.get_usage_summary())

            if path == "/api/batches":
                return _json_resp(HTTPStatus.OK, {"batches": store.list_batches(shop_domain=active_shop)})

            if len(parts) == 3 and parts[:2] == ["api", "batches"]:
                return _json_resp(HTTPStatus.OK, _get_authorized_batch(store, parts[2], active_shop))

            if len(parts) == 4 and parts[:2] == ["api", "batches"] and parts[3] == "export":
                batch = _get_authorized_batch(store, parts[2], active_shop)
                fmt = (query.get("format", ["audit"])[0] or "audit").lower()
                if fmt == "xero":
                    csv_text = export_xero_bill_csv(batch)
                    fname = f"dockledger_xero_{batch['invoice_number']}.csv"
                else:
                    csv_text = export_landed_audit_csv(batch)
                    fname = f"dockledger_landed_audit_{batch['invoice_number']}.csv"
                return _text_resp(HTTPStatus.OK, csv_text, "text/csv; charset=utf-8", filename=fname)

            return _json_resp(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

        # --------------------------------------------------------------
        # Mandatory Shopify GDPR & App Uninstall Webhooks (HMAC verified on raw body)
        # --------------------------------------------------------------
        webhook_route_topics = {
            "/webhooks/gdpr/customers_data_request": "customers/data_request",
            "/webhooks/customers/data_request": "customers/data_request",
            "/webhooks/gdpr/customers_redact": "customers/redact",
            "/webhooks/customers/redact": "customers/redact",
            "/webhooks/gdpr/shop_redact": "shop/redact",
            "/webhooks/shop/redact": "shop/redact",
            "/webhooks/app/uninstalled": "app/uninstalled",
            "/webhooks/app_uninstalled": "app/uninstalled",
            "/webhooks/gdpr": norm_headers.get("x-shopify-topic", "").strip().lower(),
        }
        if method_upper == "POST" and path in webhook_route_topics:
            _, api_secret, _ = get_shopify_app_credentials()
            hmac_hdr = norm_headers.get("x-shopify-hmac-sha256", "")
            if not verify_shopify_webhook_hmac(body_bytes, hmac_hdr, api_secret):
                return _json_resp(
                    HTTPStatus.UNAUTHORIZED,
                    {"error": "Invalid Shopify webhook X-Shopify-Hmac-Sha256 signature."},
                )
            payload = json.loads(body_bytes.decode("utf-8")) if body_bytes.strip() else {}
            wh_shop = (
                norm_headers.get("x-shopify-shop-domain")
                or str(payload.get("shop_domain") or "")
            ).strip().lower()
            wh_id = norm_headers.get("x-shopify-webhook-id", "")
            topic = webhook_route_topics[path]

            if topic == "customers/data_request":
                return _json_resp(
                    HTTPStatus.OK, store.handle_gdpr_data_request(wh_shop, payload, webhook_id=wh_id)
                )
            if topic == "customers/redact":
                return _json_resp(
                    HTTPStatus.OK, store.handle_gdpr_customers_redact(wh_shop, payload, webhook_id=wh_id)
                )
            if topic == "shop/redact":
                return _json_resp(
                    HTTPStatus.OK, store.handle_gdpr_shop_redact(wh_shop, payload, webhook_id=wh_id)
                )
            if topic == "app/uninstalled":
                return _json_resp(HTTPStatus.OK, store.mark_shop_uninstalled(wh_shop))
            return _json_resp(HTTPStatus.BAD_REQUEST, {"error": f"Unsupported webhook topic: {topic}"})

        if method_upper == "DELETE":
            if len(parts) == 5 and parts[:2] == ["api", "batches"] and parts[3] == "charges":
                _get_authorized_batch(store, parts[2], active_shop)
                return _json_resp(HTTPStatus.OK, store.delete_extra_charge(parts[2], parts[4]))
            return _json_resp(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

        # Parse JSON body for remaining POST / PATCH routes
        if len(body_bytes) > 25 * 1024 * 1024:
            raise ValueError("Payload exceeds 25MB upload limit.")
        body: dict[str, Any] = json.loads(body_bytes.decode("utf-8")) if body_bytes.strip() else {}

        if method_upper == "POST":
            # Free Landed Cost Calculator APIs (stateless, unlimited)
            if path == "/api/calculator/sample":
                return _json_resp(HTTPStatus.OK, run_calculator_preview(get_sample_calculator_payload()))

            if path == "/api/calculator/calculate":
                return _json_resp(HTTPStatus.OK, run_calculator_preview(body))

            if path == "/api/calculator/extract":
                filename = str(body.get("filename") or "invoice.pdf")
                mime_type = str(body.get("mime_type") or "application/pdf")
                content_b64 = str(body.get("content_base64") or "")
                if not content_b64:
                    raise ValueError("Missing `content_base64` upload payload.")
                raw_bytes = base64.b64decode(content_b64)
                extra_charges = body.get("extra_charges")

                if (mime_type.lower().startswith("text/csv") or filename.lower().endswith(".csv")) and not claude_configured:
                    extracted = parse_csv_invoice_bytes(filename, raw_bytes)
                else:
                    extracted, _usage = extract_document_with_claude(
                        filename=filename,
                        mime_type=mime_type,
                        raw_bytes=raw_bytes,
                        model=body.get("model") or None,
                        hint=str(body.get("hint") or ""),
                    )
                if extra_charges and not extracted.get("extra_charges"):
                    extracted["extra_charges"] = extra_charges
                return _json_resp(HTTPStatus.OK, run_calculator_preview(extracted))

            if path == "/api/auth/logout":
                return _json_resp(
                    HTTPStatus.OK,
                    {"ok": True},
                    extra_headers={"Set-Cookie": _session_cookie_header("", base_url, max_age=0)},
                )

            if path == "/api/billing/subscribe":
                plan_id = str(body.get("plan_id") or "free").strip().lower()
                plan = get_plan(plan_id)
                if plan.id == "free":
                    current = store.get_shop_billing_status(active_shop)
                    if active_shop and current.get("shopify_subscription_id"):
                        shop_rec = store.get_shop(active_shop, include_token=True)
                        if shop_rec and shop_rec.get("access_token"):
                            client = billing_factory(active_shop, shop_rec["access_token"])
                            client.cancel_subscription(current["shopify_subscription_id"])
                    return _json_resp(
                        HTTPStatus.OK,
                        store.cancel_subscription(active_shop, reason="downgrade_to_free"),
                    )

                if active_shop:
                    shop_rec = store.get_shop(active_shop, include_token=True)
                    if not shop_rec or not shop_rec.get("access_token"):
                        raise RuntimeError("Connected Shopify shop is missing an active access token.")
                    client = billing_factory(active_shop, shop_rec["access_token"])
                    return_url = f"{base_url}/billing/callback?shop={urllib.parse.quote(active_shop)}&plan={plan.id}"
                    sub_res = client.create_subscription(plan=plan, return_url=return_url)
                    status = store.create_or_update_subscription(
                        shop_domain=active_shop,
                        plan_id=plan.id,
                        status="pending",
                        shopify_subscription_id=sub_res["subscription_id"],
                        confirmation_url=sub_res["confirmation_url"],
                        test_mode=sub_res["test"],
                        current_period_end=sub_res["current_period_end"],
                        event_type="shopify_subscription_created",
                    )
                    status["confirmation_url"] = sub_res["confirmation_url"]
                    return _json_resp(HTTPStatus.OK, status)

                # Sandbox mode preview switching (no live Shopify store connected)
                status = store.create_or_update_subscription(
                    shop_domain="",
                    plan_id=plan.id,
                    status="active",
                    test_mode=True,
                    event_type="sandbox_plan_selected",
                )
                status["confirmation_url"] = ""
                return _json_resp(HTTPStatus.OK, status)

            if path == "/api/billing/cancel":
                current = store.get_shop_billing_status(active_shop)
                sub_id = current.get("shopify_subscription_id") or ""
                if active_shop and sub_id:
                    shop_rec = store.get_shop(active_shop, include_token=True)
                    if shop_rec and shop_rec.get("access_token"):
                        client = billing_factory(active_shop, shop_rec["access_token"])
                        client.cancel_subscription(sub_id)
                return _json_resp(HTTPStatus.OK, store.cancel_subscription(active_shop))

            if path == "/api/catalog/reset":
                return _json_resp(HTTPStatus.OK, {"items": store.reset_sandbox_catalog()})

            if path == "/api/batches/sample":
                return _json_resp(HTTPStatus.CREATED, store.create_sample_packet(shop_domain=active_shop))

            if path == "/api/batches":
                allowed, quota_status = store.check_batch_quota(active_shop)
                if not allowed:
                    return _json_resp(
                        HTTPStatus.PAYMENT_REQUIRED,
                        {
                            "error": (
                                f"Monthly batch limit reached ({quota_status['monthly_batches_used']}/"
                                f"{quota_status['monthly_batch_limit']}) on {quota_status['plan']['name']} plan."
                            ),
                            "code": "PLAN_LIMIT_REACHED",
                            "upgrade_url": "/billing",
                            "billing": quota_status,
                        },
                    )
                return _json_resp(
                    HTTPStatus.CREATED,
                    store.create_batch_from_payload(body, shop_domain=active_shop),
                )

            if path == "/api/batches/extract":
                filename = str(body.get("filename") or "invoice.pdf")
                mime_type = str(body.get("mime_type") or "application/pdf")
                content_b64 = str(body.get("content_base64") or "")
                if not content_b64:
                    raise ValueError("Missing `content_base64` upload payload.")
                raw_bytes = base64.b64decode(content_b64)
                attach_to_batch_id = str(body.get("attach_to_batch_id") or "").strip()
                hint = str(body.get("hint") or "")
                model = body.get("model") or None

                if not attach_to_batch_id:
                    allowed, quota_status = store.check_batch_quota(active_shop)
                    if not allowed:
                        return _json_resp(
                            HTTPStatus.PAYMENT_REQUIRED,
                            {
                                "error": (
                                    f"Monthly batch limit reached ({quota_status['monthly_batches_used']}/"
                                    f"{quota_status['monthly_batch_limit']}) on {quota_status['plan']['name']} plan."
                                ),
                                "code": "PLAN_LIMIT_REACHED",
                                "upgrade_url": "/billing",
                                "billing": quota_status,
                            },
                        )

                extracted, usage = extract_document_with_claude(
                    filename=filename,
                    mime_type=mime_type,
                    raw_bytes=raw_bytes,
                    model=model,
                    hint=hint,
                )

                if attach_to_batch_id:
                    charges = extracted.get("extra_charges") or []
                    if not charges and extracted.get("stated_total_doc"):
                        charges = [
                            {
                                "label": f"{extracted.get('supplier_name') or filename} ({extracted.get('invoice_number') or 'Bill'})",
                                "category": "duty"
                                if extracted.get("document_type") == "customs_bill"
                                else "freight",
                                "amount_doc": extracted.get("stated_total_doc"),
                                "currency": extracted.get("currency") or "USD",
                                "fx_rate_to_base": body.get("fx_rate_to_base", "1"),
                                "allocation_method": "weight"
                                if extracted.get("document_type") == "freight_bill"
                                else "value",
                                "source_document": filename,
                                "is_retroactive": bool(body.get("is_retroactive", False)),
                            }
                        ]
                    batch = _get_authorized_batch(store, attach_to_batch_id, active_shop)
                    for chg in charges:
                        chg.setdefault("source_document", filename)
                        batch = store.add_extra_charge(attach_to_batch_id, chg)
                    store.log_api_usage(
                        batch_id=attach_to_batch_id,
                        filename=filename,
                        model=usage.model,
                        mode=usage.mode,
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        cache_write_tokens=usage.cache_creation_input_tokens,
                        cache_read_tokens=usage.cache_read_input_tokens,
                        estimated_cost_usd=usage.estimated_cost_usd,
                        shop_domain=active_shop,
                    )
                    return _json_resp(HTTPStatus.OK, {"batch": batch, "usage": usage.to_dict()})

                batch = store.create_batch_from_payload(extracted, shop_domain=active_shop)
                store.log_api_usage(
                    batch_id=batch["id"],
                    filename=filename,
                    model=usage.model,
                    mode=usage.mode,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_write_tokens=usage.cache_creation_input_tokens,
                    cache_read_tokens=usage.cache_read_input_tokens,
                    estimated_cost_usd=usage.estimated_cost_usd,
                    shop_domain=active_shop,
                )
                return _json_resp(HTTPStatus.CREATED, {"batch": batch, "usage": usage.to_dict()})

            if len(parts) == 4 and parts[:2] == ["api", "batches"] and parts[3] == "charges":
                _get_authorized_batch(store, parts[2], active_shop)
                return _json_resp(HTTPStatus.CREATED, store.add_extra_charge(parts[2], body))

            if len(parts) == 4 and parts[:2] == ["api", "batches"] and parts[3] == "sync":
                _get_authorized_batch(store, parts[2], active_shop)
                return _json_resp(
                    HTTPStatus.OK,
                    store.sync_batch_to_sandbox(
                        parts[2], allow_math_override=bool(body.get("allow_math_override", False))
                    ),
                )

            if len(parts) == 4 and parts[:2] == ["api", "batches"] and parts[3] == "rollback":
                _get_authorized_batch(store, parts[2], active_shop)
                return _json_resp(HTTPStatus.OK, store.rollback_batch(parts[2]))

            return _json_resp(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

        if method_upper == "PATCH":
            if len(parts) == 3 and parts[:2] == ["api", "batches"]:
                _get_authorized_batch(store, parts[2], active_shop)
                return _json_resp(HTTPStatus.OK, store.update_batch_header(parts[2], body))

            if len(parts) == 5 and parts[:2] == ["api", "batches"] and parts[3] == "lines":
                _get_authorized_batch(store, parts[2], active_shop)
                return _json_resp(HTTPStatus.OK, store.update_line(parts[2], parts[4], body))

            if len(parts) == 5 and parts[:2] == ["api", "batches"] and parts[3] == "charges":
                _get_authorized_batch(store, parts[2], active_shop)
                return _json_resp(HTTPStatus.OK, store.update_extra_charge(parts[2], parts[4], body))

            return _json_resp(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

        return _json_resp(HTTPStatus.METHOD_NOT_ALLOWED, {"error": f"Unsupported method: {method_upper}"})
    except KeyError as exc:
        return _json_resp(HTTPStatus.NOT_FOUND, {"error": str(exc)})
    except (ValueError, RuntimeError) as exc:
        return _json_resp(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
    except Exception as exc:  # noqa: BLE001
        return _json_resp(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})


def make_handler(store: DockLedgerStore, shopify: ShopifyGraphQLClient):
    class DockLedgerHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            if os.environ.get("DOCKLEDGER_QUIET") == "1":
                return
            super().log_message(format, *args)

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length > 0 else b""
            req_headers = {k: v for k, v in self.headers.items()}
            status, headers, payload = dispatch_request(
                method, self.path, raw_body, store, shopify, headers=req_headers
            )
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_PATCH(self) -> None:  # noqa: N802
            self._handle("PATCH")

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle("DELETE")

    return DockLedgerHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    db_path: str | Path | None = None,
) -> ThreadingHTTPServer:
    store = DockLedgerStore(db_path=db_path or os.environ.get("DOCKLEDGER_DB") or None)
    shopify = ShopifyGraphQLClient()
    handler = make_handler(store, shopify)
    return ThreadingHTTPServer((host, port), handler)
