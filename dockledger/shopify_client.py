"""Shopify Admin GraphQL (2026-01) adapter + local Sandbox Store simulator.

Key safety guarantees:
1. NEVER performs absolute stock overwrites (uses additive `inventoryAdjustQuantities`).
2. Snapshots exact pre-sync `unitCost` and additive `delta` per SKU before writing.
3. Supports 1-click transactional rollback (reverses additive delta + restores prior unitCost).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from typing import Any

from .models import ShopifyInventoryState, dec

SHOPIFY_API_VERSION = "2026-01"
DEFAULT_SHOPIFY_SCOPES = "read_products,read_inventory,write_inventory,read_locations"
SHOP_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com$")


def validate_shop_domain(shop: str) -> str:
    """Normalize and strictly validate a Shopify *.myshopify.com domain (SSRF/open-redirect guard)."""
    cleaned = (shop or "").strip().lower()
    cleaned = re.sub(r"^https?://", "", cleaned).split("/")[0].split("?")[0]
    if not cleaned or not SHOP_DOMAIN_RE.match(cleaned):
        raise ValueError(f"Invalid Shopify shop domain: {shop!r}. Expected `<store>.myshopify.com`.")
    return cleaned


def get_shopify_app_credentials() -> tuple[str, str, str]:
    """Return (api_key, api_secret, scopes) from environment variables."""
    api_key = (
        os.environ.get("SHOPIFY_API_KEY", "").strip()
        or os.environ.get("SHOPIFY_CLIENT_ID", "").strip()
    )
    api_secret = (
        os.environ.get("SHOPIFY_API_SECRET", "").strip()
        or os.environ.get("SHOPIFY_CLIENT_SECRET", "").strip()
    )
    scopes = os.environ.get("SHOPIFY_SCOPES", DEFAULT_SHOPIFY_SCOPES).strip() or DEFAULT_SHOPIFY_SCOPES
    return api_key, api_secret, scopes


def build_oauth_authorize_url(
    shop_domain: str,
    api_key: str,
    scopes: str,
    redirect_uri: str,
    state: str,
) -> str:
    shop = validate_shop_domain(shop_domain)
    if not api_key:
        raise RuntimeError("SHOPIFY_API_KEY is not configured.")
    params = urllib.parse.urlencode(
        {
            "client_id": api_key,
            "scope": scopes,
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    return f"https://{shop}/admin/oauth/authorize?{params}"


def exchange_oauth_code(
    shop_domain: str,
    code: str,
    api_key: str,
    api_secret: str,
) -> dict[str, Any]:
    """Exchange temporary OAuth authorization code for a permanent Shopify offline access token."""
    shop = validate_shop_domain(shop_domain)
    if not code or not api_key or not api_secret:
        raise ValueError("Missing OAuth code, api_key, or api_secret for token exchange.")
    url = f"https://{shop}/admin/oauth/access_token"
    payload = json.dumps(
        {
            "client_id": api_key,
            "client_secret": api_secret,
            "code": code,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Shopify OAuth token exchange HTTP {exc.code}: {err}") from exc
    if not data.get("access_token"):
        raise RuntimeError("Shopify OAuth response missing access_token.")
    return data


def sign_session_token(shop_domain: str, secret: str, ttl_seconds: int = 86400 * 30) -> str:
    shop = validate_shop_domain(shop_domain)
    exp = int(time.time()) + ttl_seconds
    payload = f"{shop}.{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(token: str, secret: str) -> str | None:
    if not token or not secret:
        return None
    parts = token.strip().rsplit(".", 2)
    if len(parts) != 3:
        return None
    shop, exp_str, sig = parts
    try:
        shop_clean = validate_shop_domain(shop)
        exp = int(exp_str)
    except ValueError:
        return None
    if exp < int(time.time()):
        return None
    payload = f"{shop_clean}.{exp}"
    expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    return shop_clean


def verify_shopify_oauth_hmac(query_params: dict[str, str], client_secret: str) -> bool:
    """Verify Shopify OAuth redirect query parameters using HMAC-SHA256."""
    received_hmac = query_params.get("hmac", "")
    if not received_hmac or not client_secret:
        return False
    pairs = sorted((k, v) for k, v in query_params.items() if k not in {"hmac", "signature"})
    message = urllib.parse.urlencode(pairs)
    digest = hmac.new(
        client_secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(digest, received_hmac)


def verify_shopify_webhook_hmac(raw_body: bytes, hmac_header: str, client_secret: str) -> bool:
    """Verify Shopify webhook X-Shopify-Hmac-Sha256 header."""
    if not hmac_header or not client_secret:
        return False
    computed = base64.b64encode(
        hmac.new(client_secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    ).decode("ascii")
    return hmac.compare_digest(computed, hmac_header)


class ShopifyGraphQLClient:
    """Live Shopify Admin GraphQL client using `SHOPIFY_SHOP_DOMAIN` + `SHOPIFY_ADMIN_TOKEN`."""

    def __init__(
        self,
        shop_domain: str | None = None,
        access_token: str | None = None,
        location_id: str | None = None,
    ) -> None:
        self.shop_domain = (shop_domain or os.environ.get("SHOPIFY_SHOP_DOMAIN", "")).strip()
        self.access_token = (access_token or os.environ.get("SHOPIFY_ADMIN_TOKEN", "")).strip()
        self.location_id = (location_id or os.environ.get("SHOPIFY_LOCATION_ID", "")).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.shop_domain and self.access_token)

    def _graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.is_configured:
            raise RuntimeError("Shopify live credentials are not configured.")
        url = f"https://{self.shop_domain}/admin/api/{SHOPIFY_API_VERSION}/graphql.json"
        payload = {"query": query, "variables": variables or {}}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "X-Shopify-Access-Token": self.access_token,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Shopify GraphQL HTTP {exc.code}: {err}") from exc

        if data.get("errors"):
            raise RuntimeError(f"Shopify GraphQL errors: {data['errors']}")
        return data.get("data", {})

    def fetch_primary_location_id(self) -> str:
        """Fetch primary active Shopify Location GID for inventoryAdjustQuantities."""
        query = """
        query PrimaryLocation {
          locations(first: 5) {
            edges {
              node {
                id
                name
                isActive
              }
            }
          }
        }
        """
        data = self._graphql(query, {})
        edges = data.get("locations", {}).get("edges", [])
        for edge in edges:
            node = edge.get("node") or {}
            if node.get("isActive", True) and node.get("id"):
                return str(node["id"])
        return ""

    def fetch_catalog(self, limit: int = 250) -> list[ShopifyInventoryState]:
        query = """
        query FetchCatalog($first: Int!) {
          productVariants(first: $first) {
            edges {
              node {
                id
                sku
                title
                price
                product { title }
                inventoryQuantity
                inventoryItem {
                  id
                  unitCost { amount }
                  measurement {
                    weight { value unit }
                  }
                }
              }
            }
          }
        }
        """
        data = self._graphql(query, {"first": limit})
        states: list[ShopifyInventoryState] = []
        for edge in data.get("productVariants", {}).get("edges", []):
            node = edge["node"]
            sku = (node.get("sku") or "").strip()
            if not sku:
                continue
            inv = node.get("inventoryItem") or {}
            unit_cost = (inv.get("unitCost") or {}).get("amount", "0")
            weight_obj = ((inv.get("measurement") or {}).get("weight") or {})
            w_val = dec(weight_obj.get("value", "0"))
            w_unit = (weight_obj.get("unit") or "KILOGRAMS").upper()
            if w_unit == "GRAMS":
                w_val = w_val / Decimal("1000")
            elif w_unit == "POUNDS":
                w_val = w_val * Decimal("0.453592")
            elif w_unit == "OUNCES":
                w_val = w_val * Decimal("0.0283495")

            states.append(
                ShopifyInventoryState(
                    sku=sku,
                    variant_id=node["id"],
                    inventory_item_id=inv.get("id", ""),
                    product_title=(node.get("product") or {}).get("title", ""),
                    variant_title=node.get("title", ""),
                    on_hand_qty=dec(node.get("inventoryQuantity", 0)),
                    current_unit_cost=dec(unit_cost),
                    retail_price=dec(node.get("price", "0")),
                    weight_kg=w_val.quantize(Decimal("0.001")),
                )
            )
        return states

    def apply_adjustments(
        self,
        batch_id: str,
        adjustments: list[dict[str, Any]],
        reason: str = "received",
    ) -> dict[str, Any]:
        """Apply drift-safe additive inventory delta + weighted-average cost update in Shopify."""
        if not self.location_id:
            raise RuntimeError("SHOPIFY_LOCATION_ID must be set for live Shopify inventory adjustments.")

        changes = []
        for adj in adjustments:
            delta_int = int(Decimal(str(adj["qty_delta"])))
            if delta_int != 0:
                changes.append(
                    {
                        "delta": delta_int,
                        "inventoryItemId": adj["inventory_item_id"],
                        "locationId": self.location_id,
                    }
                )

        if changes:
            qty_mutation = """
            mutation AdjustReceived($input: InventoryAdjustQuantitiesInput!) {
              inventoryAdjustQuantities(input: $input) {
                userErrors { field message }
                inventoryAdjustmentGroup { createdAt reason }
              }
            }
            """
            res = self._graphql(
                qty_mutation,
                {
                    "input": {
                        "name": "available",
                        "reason": reason,
                        "referenceDocumentUri": f"gid://dockledger/ReceivingBatch/{batch_id}",
                        "changes": changes,
                    }
                },
            )
            user_errors = res.get("inventoryAdjustQuantities", {}).get("userErrors", [])
            if user_errors:
                raise RuntimeError(f"Shopify inventoryAdjustQuantities errors: {user_errors}")

        cost_mutation = """
        mutation UpdateUnitCost($id: ID!, $input: InventoryItemInput!) {
          inventoryItemUpdate(id: $id, input: $input) {
            userErrors { field message }
            inventoryItem { id unitCost { amount } }
          }
        }
        """
        for adj in adjustments:
            res = self._graphql(
                cost_mutation,
                {
                    "id": adj["inventory_item_id"],
                    "input": {"cost": str(adj["new_unit_cost"])},
                },
            )
            user_errors = res.get("inventoryItemUpdate", {}).get("userErrors", [])
            if user_errors:
                raise RuntimeError(f"Shopify inventoryItemUpdate errors: {user_errors}")

        return {"mode": "shopify_live", "updated_count": len(adjustments)}
