"""SEO, GEO/AEO, and structured schema integration for DockLedger."""

from __future__ import annotations

import json

from .geo_kit import (
    GeoAppProfile,
    generate_json_ld_scripts,
    generate_llms_txt,
    generate_robots_txt,
    generate_sitemap_xml,
    render_comparison_table_html,
)


DOCKLEDGER_FAQS: list[tuple[str, str]] = [
    (
        "What replaces Shopify Stocky for landed cost and supplier invoice receiving?",
        "DockLedger replaces Stocky's purchase-receiving and landed-cost gap (after Stocky retired on August 31, 2026) with PDF invoice extraction, deterministic $0.01 math verification, and Shopify GraphQL inventory + WAC sync — free and open-source under the MIT License.",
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
        "Is DockLedger free and open-source to self-host?",
        "Yes. DockLedger is 100% free, open-source software released under the MIT License ($0). Every feature is unlocked with no batch limits, subscriptions, or commercial billing. You simply run it yourself and supply your own optional Anthropic API key and Shopify credentials.",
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
        "Open-source & self-hosted (MIT · GraphQL 2026-01)",
        "Retired by Shopify on August 31, 2026",
        "Active (multi-week implementation)",
    ],
    [
        "License & Cost",
        "Free & open-source (MIT, $0 · unlimited batches)",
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
            "DockLedger is a free, open-source (MIT License) Shopify landed cost and supplier invoice reconciliation "
            "workbench built for the post-Stocky gap (after Stocky retired on August 31, 2026). Self-hosted with zero "
            "billing or batch limits, it verifies PDF invoice math to $0.01 precision using deterministic Decimal math, "
            "splits multi-currency freight and customs duty via Hamilton exact-penny allocation, and syncs additive "
            "inventory + Weighted Average Cost to Shopify GraphQL 2026-01 with 1-click transactional rollback."
        ),
        category="BusinessApplication",
        operating_system="Web, Self-Hosted (Python 3.11+)",
        features=[
            "Supplier invoice, ocean/air freight bill, and customs duty PDF extraction with carton pack normalization",
            "Deterministic Decimal line-by-line reconciliation flagging >= $0.01 OCR variances before sync",
            "Multi-currency Hamilton largest-remainder allocation by Value, Weight, Quantity, or Equal",
            "Retroactive cost-only mode for late freight and tariff bills without duplicating stock quantities",
            "Drift-safe Shopify GraphQL inventoryAdjustQuantities + unitCost sync with 1-click transactional rollback",
            "Supplier SKU Memory and 1-click Xero Bill CSV + Audit CSV exports",
        ],
        faqs=DOCKLEDGER_FAQS,
        pages=["/", "/calculator", "/vs-stocky", "/app", "/privacy", "/terms"],
        same_as=["https://github.com/IzNawtThere/dockledger"],
        key_stats=[
            "Reconciliation precision: $0.01 tolerance via Python Decimal ROUND_HALF_UP",
            "Penny conservation: sum(allocated_cents) == total_charge_cents across Value, Weight, Quantity, Equal",
            "Shopify Admin API target: GraphQL 2026-01 additive inventoryAdjustQuantities + inventoryItemUpdate",
            "Free interactive Landed Cost PDF Calculator: no account required",
            "License: MIT open-source ($0), self-hosted with zero external Python dependencies and unlimited batches",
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
