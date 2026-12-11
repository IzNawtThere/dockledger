"""Shopify Managed Billing API tiers, clear descriptors, and 2-click self-serve cancellation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from .shopify_client import ShopifyGraphQLClient

STATEMENT_DESCRIPTOR = "DOCKLEDGER.COM"
SHOPIFY_INVOICE_DESCRIPTOR = "SHOPIFY * DOCKLEDGER (DOCKLEDGER.COM)"
REFUND_POLICY_SUMMARY = (
    "14-day no-drama refund guarantee. 2-click self-serve cancellation reverts immediately to Free ($0)."
)


@dataclass(frozen=True)
class BillingPlan:
    id: str
    name: str
    price_usd: int
    billing_interval: str
    monthly_batch_limit: int | None
    descriptor: str
    summary: str
    features: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "price_usd": self.price_usd,
            "currency": "USD",
            "billing_interval": self.billing_interval,
            "monthly_batch_limit": self.monthly_batch_limit,
            "descriptor": self.descriptor,
            "shopify_descriptor": SHOPIFY_INVOICE_DESCRIPTOR,
            "summary": self.summary,
            "features": list(self.features),
        }


PLANS: dict[str, BillingPlan] = {
    "free": BillingPlan(
        id="free",
        name="Free",
        price_usd=0,
        billing_interval="FREE",
        monthly_batch_limit=3,
        descriptor=STATEMENT_DESCRIPTOR,
        summary="Test real invoices before paying. No card required.",
        features=(
            "3 receiving batches / month",
            "Unlimited Free Landed Cost Calculator previews",
            "Deterministic $0.01 math check & Hamilton penny split",
            "Xero Bill CSV & Audit CSV exports + 1-click rollback",
        ),
    ),
    "starter": BillingPlan(
        id="starter",
        name="Starter",
        price_usd=29,
        billing_interval="EVERY_30_DAYS",
        monthly_batch_limit=30,
        descriptor=STATEMENT_DESCRIPTOR,
        summary="For growing Shopify brands receiving weekly shipments.",
        features=(
            "30 receiving batches / month",
            "Claude PDF & image extraction for supplier + freight bills",
            "Supplier SKU Memory & carton pack auto-normalization",
            "Live Shopify GraphQL 2026-01 sync + 1-click rollback",
        ),
    ),
    "growth": BillingPlan(
        id="growth",
        name="Growth",
        price_usd=79,
        billing_interval="EVERY_30_DAYS",
        monthly_batch_limit=150,
        descriptor=STATEMENT_DESCRIPTOR,
        summary="For multi-currency importers managing ocean, air & duty bills.",
        features=(
            "150 receiving batches / month",
            "Unlimited attached freight, duty & brokerage bills per batch",
            "Retroactive cost-only WAC mode (zero stock double-counting)",
            "Priority SKU matching & multi-currency FX reconciliation",
        ),
    ),
    "scale": BillingPlan(
        id="scale",
        name="Scale",
        price_usd=199,
        billing_interval="EVERY_30_DAYS",
        monthly_batch_limit=None,
        descriptor=STATEMENT_DESCRIPTOR,
        summary="For high-SKU importers and multi-container receiving teams.",
        features=(
            "Unlimited receiving batches / month",
            "Full transactional sync & rollback audit archive",
            "Batch Xero & landed-cost audit CSV workflows",
            "Direct founder engineering support (<1 business day)",
        ),
    ),
}

PLAN_ORDER = ("free", "starter", "growth", "scale")


def get_plan(plan_id: str) -> BillingPlan:
    key = (plan_id or "free").strip().lower()
    if key not in PLANS:
        raise ValueError(f"Unknown billing plan: {plan_id}. Valid plans: {', '.join(PLAN_ORDER)}.")
    return PLANS[key]


def list_plans() -> list[dict[str, Any]]:
    return [PLANS[k].to_dict() for k in PLAN_ORDER]


class ShopifyBillingClient:
    """Wraps Shopify Admin GraphQL Managed Billing mutations and queries."""

    def __init__(self, shop_domain: str, access_token: str) -> None:
        self.gql = ShopifyGraphQLClient(shop_domain=shop_domain, access_token=access_token)

    @property
    def is_live(self) -> bool:
        return self.gql.is_configured

    def create_subscription(
        self,
        plan: BillingPlan,
        return_url: str,
        test_mode: bool | None = None,
    ) -> dict[str, Any]:
        if plan.price_usd <= 0:
            raise ValueError("Free tier does not require a paid Shopify subscription.")

        if test_mode is None:
            test_mode = os.environ.get("SHOPIFY_BILLING_TEST", "0").strip() in {"1", "true", "yes"}

        mutation = """
        mutation AppSubscriptionCreate(
          $name: String!
          $lineItems: [AppSubscriptionLineItemInput!]!
          $returnUrl: URL!
          $test: Boolean
        ) {
          appSubscriptionCreate(
            name: $name
            lineItems: $lineItems
            returnUrl: $returnUrl
            test: $test
          ) {
            userErrors { field message }
            confirmationUrl
            appSubscription {
              id
              name
              status
              test
              currentPeriodEnd
            }
          }
        }
        """
        sub_name = f"DockLedger {plan.name} (${plan.price_usd}/mo · {plan.descriptor})"
        variables = {
            "name": sub_name,
            "returnUrl": return_url,
            "test": bool(test_mode),
            "lineItems": [
                {
                    "plan": {
                        "appRecurringPricingDetails": {
                            "price": {"amount": float(plan.price_usd), "currencyCode": "USD"},
                            "interval": "EVERY_30_DAYS",
                        }
                    }
                }
            ],
        }
        data = self.gql._graphql(mutation, variables)
        payload = data.get("appSubscriptionCreate") or {}
        user_errors = payload.get("userErrors") or []
        if user_errors:
            raise RuntimeError(f"Shopify billing errors: {user_errors}")
        sub = payload.get("appSubscription") or {}
        return {
            "confirmation_url": payload.get("confirmationUrl") or "",
            "subscription_id": sub.get("id") or "",
            "name": sub.get("name") or sub_name,
            "status": (sub.get("status") or "PENDING").lower(),
            "test": bool(sub.get("test", test_mode)),
            "current_period_end": sub.get("currentPeriodEnd") or "",
        }

    def cancel_subscription(self, subscription_id: str) -> dict[str, Any]:
        if not subscription_id:
            raise ValueError("Missing Shopify subscription_id to cancel.")
        mutation = """
        mutation AppSubscriptionCancel($id: ID!) {
          appSubscriptionCancel(id: $id) {
            userErrors { field message }
            appSubscription {
              id
              name
              status
            }
          }
        }
        """
        data = self.gql._graphql(mutation, {"id": subscription_id})
        payload = data.get("appSubscriptionCancel") or {}
        user_errors = payload.get("userErrors") or []
        if user_errors:
            raise RuntimeError(f"Shopify cancel billing errors: {user_errors}")
        sub = payload.get("appSubscription") or {}
        return {
            "subscription_id": sub.get("id") or subscription_id,
            "name": sub.get("name") or "",
            "status": (sub.get("status") or "CANCELLED").lower(),
        }

    def fetch_active_subscriptions(self) -> list[dict[str, Any]]:
        query = """
        query ActiveAppSubscriptions {
          currentAppInstallation {
            activeSubscriptions {
              id
              name
              status
              test
              currentPeriodEnd
            }
          }
        }
        """
        data = self.gql._graphql(query, {})
        install = data.get("currentAppInstallation") or {}
        return install.get("activeSubscriptions") or []
