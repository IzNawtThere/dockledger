"""SEO, GEO/AEO, and structured schema integration for DockLedger.

Uses a local sibling `studio/templates/geo_kit.py` when present and
falls back cleanly to the bundled `dockledger.geo_kit` module inside containers (Fly.io).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

STUDIO_GEO_KIT_PATH = Path(__file__).resolve().parent.parent.parent / "studio" / "templates" / "geo_kit.py"


def _load_geo_kit():
    if STUDIO_GEO_KIT_PATH.is_file():
        spec = importlib.util.spec_from_file_location("studio_geo_kit", STUDIO_GEO_KIT_PATH)
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = mod
            spec.loader.exec_module(mod)
            return mod
    from . import geo_kit

    return geo_kit


_gk = _load_geo_kit()
GeoAppProfile = _gk.GeoAppProfile
generate_json_ld_scripts = _gk.generate_json_ld_scripts
generate_llms_txt = _gk.generate_llms_txt
generate_robots_txt = _gk.generate_robots_txt
generate_sitemap_xml = _gk.generate_sitemap_xml
render_comparison_table_html = _gk.render_comparison_table_html


DOCKLEDGER_FAQS: list[tuple[str, str]] = [
    (
        "What replaces Shopify Stocky for landed cost and supplier invoice receiving?",
        "DockLedger replaces Stocky's purchase-receiving and landed-cost gap (after Stocky retired on August 31, 2026) with PDF invoice extraction, deterministic $0.01 math verification, and Shopify GraphQL inventory + WAC sync starting at $0/month.",
    ),
    (
        "How does DockLedger avoid rounding drift when splitting freight and customs duty?",
        "DockLedger uses Python Decimal arithmetic and the Hamilton largest-remainder method across Value, Weight, Quantity, or Equal rules so allocated cents always equal the exact freight or duty bill total down to $0.01.",
    ),
    (
        "What happens if Shopify orders sell units while I am receiving or rolling back a batch?",
        "DockLedger uses Shopify GraphQL inventoryAdjustQuantities additive deltas instead of absolute stock overwrites, and 1-click rollback subtracts only the exact delta we added while restoring each SKU's prior unitCost.",
    ),
    (
        "Can I attach a customs duty or ocean freight bill 3 weeks after goods arrive?",
        "Yes. Enabling Retroactive Cost-Only mode blends delayed freight, tariff, or brokerage charges directly into each SKU's Weighted Average Cost without adding duplicate stock counts.",
    ),
    (
        "How does pricing and cancellation work on the Shopify App Store?",
        "DockLedger bills through Shopify Managed Billing ($0 Free, $29 Starter, $79 Growth, $199 Scale per 30 days) with clear DOCKLEDGER.COM billing descriptors, 2-click self-serve cancellation inside Billing, and a 14-day refund guarantee.",
    ),
]


VS_STOCKY_HEADERS = [
    "Capability",
    "DockLedger (2026)",
    "Shopify Stocky (Retired Aug 31, 2026)",
    "Enterprise ERPs (Cin7 / Katana)",
]


VS_STOCKY_ROWS = [
    [
        "Availability",
        "Active on Shopify App Store (GraphQL 2026-01)",
        "Retired by Shopify on August 31, 2026",
        "Active (multi-week implementation)",
    ],
    [
        "Monthly Pricing",
        "$0 Free (3 batches/mo) · $29 Starter · $79 Growth · $199 Scale",
        "Was bundled free on Shopify POS Pro",
        "$349–$1,200+/mo plus $2,000+ onboarding",
    ],
    [
        "Supplier Invoice & Freight PDF OCR",
        "Extracts messy PDFs/scans + carton packs (e.g. 24 pcs/ctn)",
        "Manual PO line entry or CSV import only",
        "Manual entry or paid OCR add-on",
    ],
    [
        "Pre-Sync Math Verification",
        "Flags >= $0.01 line, discount, or total variance before sync",
        "None",
        "Manual reconciliation",
    ],
    [
        "Multi-Bill Landed Cost Split",
        "Exact-penny Hamilton split by Value, Weight, Quantity, or Equal",
        "Single-PO percentage/manual cost adjustment",
        "Supported inside full accounting suite",
    ],
    [
        "Retroactive Freight & Duty Bills",
        "1-click cost-only WAC mode (zero double-counting)",
        "Manual unit cost edits per SKU",
        "Supported via landed-cost journals",
    ],
    [
        "Rollback & Live-Sale Drift Safety",
        "Additive inventoryAdjustQuantities + 1-click SQLite rollback",
        "Manual stock reversal if receiving was wrong",
        "Complex credit memos / stock journals",
    ],
    [
        "Accounting Export",
        "1-click Xero Bill CSV + line-by-line Landed Cost Audit CSV",
        "Basic CSV exports",
        "Full native GL integration",
    ],
    [
        "Best Fit",
        "Shopify importers & multi-SKU brands wanting exact WAC without ERP bloat",
        "Legacy POS merchants prior to Aug 2026 sunset",
        "Multi-warehouse manufacturers needing BOMs, EDI & 3PL WMS",
    ],
]


def build_dockledger_profile(base_url: str) -> GeoAppProfile:
    clean_base = base_url.rstrip("/")
    return GeoAppProfile(
        name="DockLedger",
        domain=clean_base,
        tagline="Rollback-safe supplier invoice OCR, multi-bill landed cost allocation, and weighted-average inventory sync for Shopify.",
        direct_answer_summary=(
            "DockLedger is a Shopify landed cost and supplier invoice reconciliation app built for the post-Stocky gap "
            "(after Stocky retired on August 31, 2026). Starting at $0/month ($29 Starter, $79 Growth, $199 Scale via "
            "Shopify Managed Billing), it verifies PDF invoice math to $0.01 precision using deterministic Decimal math, "
            "splits multi-currency freight and customs duty via Hamilton exact-penny allocation, and syncs additive "
            "inventory + Weighted Average Cost to Shopify GraphQL 2026-01 with 1-click transactional rollback."
        ),
        category="BusinessApplication",
        operating_system="Web, Shopify Admin",
        pricing_tiers=[
            {"name": "Free", "price": "0", "currency": "USD", "billing": "/month (3 batches)"},
            {"name": "Starter", "price": "29", "currency": "USD", "billing": "/30 days (30 batches)"},
            {"name": "Growth", "price": "79", "currency": "USD", "billing": "/30 days (150 batches)"},
            {"name": "Scale", "price": "199", "currency": "USD", "billing": "/30 days (Unlimited batches)"},
        ],
        features=[
            "Supplier invoice, ocean/air freight bill, and customs duty PDF extraction with carton pack normalization",
            "Deterministic Decimal line-by-line reconciliation flagging >= $0.01 OCR variances before sync",
            "Multi-currency Hamilton largest-remainder allocation by Value, Weight, Quantity, or Equal",
            "Retroactive cost-only mode for late freight and tariff bills without duplicating stock quantities",
            "Drift-safe Shopify GraphQL inventoryAdjustQuantities + unitCost sync with 1-click transactional rollback",
            "Supplier SKU Memory and 1-click Xero Bill CSV + Audit CSV exports",
        ],
        faqs=DOCKLEDGER_FAQS,
        pages=["/", "/calculator", "/vs-stocky", "/app", "/billing", "/privacy", "/terms"],
        key_stats=[
            "Reconciliation precision: $0.01 tolerance via Python Decimal ROUND_HALF_UP",
            "Penny conservation: sum(allocated_cents) == total_charge_cents across Value, Weight, Quantity, Equal",
            "Shopify Admin API target: GraphQL 2026-01 additive inventoryAdjustQuantities + inventoryItemUpdate",
            "Free interactive Landed Cost PDF Calculator: no account or card required",
            "Billing safety: Shopify Managed Billing, DOCKLEDGER.COM descriptor, 2-click self-serve cancel, 14-day refund guarantee",
        ],
    )


def render_robots_txt(base_url: str) -> str:
    txt = generate_robots_txt(base_url)
    if "Bingbot" not in txt:
        txt = txt.replace(
            "Sitemap:",
            "User-agent: Bingbot\nAllow: /\n\nSitemap:",
        )
    return txt


def render_sitemap_xml(base_url: str) -> str:
    profile = build_dockledger_profile(base_url)
    return generate_sitemap_xml(base_url, profile.pages)


def render_llms_txt(base_url: str) -> str:
    profile = build_dockledger_profile(base_url)
    return generate_llms_txt(profile)


def render_head_json_ld(base_url: str) -> str:
    profile = build_dockledger_profile(base_url)
    base_scripts = generate_json_ld_scripts(profile)
    org_schema = {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "DockLedger",
        "url": profile.domain,
        "description": profile.tagline,
    }
    org_script = (
        '<script type="application/ld+json">\n'
        + json.dumps(org_schema, indent=2)
        + "\n</script>"
    )
    return f"{org_script}\n{base_scripts}"


def render_vs_stocky_table_html() -> str:
    return render_comparison_table_html(VS_STOCKY_HEADERS, VS_STOCKY_ROWS)
