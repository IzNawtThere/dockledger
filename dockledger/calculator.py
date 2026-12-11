"""Stateless Free Landed Cost Calculator & CSV/PDF preview engine.

Uses the exact same deterministic `Decimal` + Hamilton largest-remainder + WAC engine
as the live Shopify workbench, with zero signup or database writes required.
"""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal
from typing import Any

from .exporters import export_landed_audit_csv
from .math_engine import calculate_batch, q2
from .models import ExtraCharge, InvoiceLine, ShopifyInventoryState, dec
from .sample_data import (
    INITIAL_SANDBOX_CATALOG,
    SAMPLE_DUTY_BILL,
    SAMPLE_FREIGHT_BILL,
    SAMPLE_SUPPLIER_INVOICE,
)


def _default_catalog_by_sku() -> dict[str, ShopifyInventoryState]:
    return {
        item["sku"]: ShopifyInventoryState(
            sku=item["sku"],
            variant_id=item["variant_id"],
            inventory_item_id=item["inventory_item_id"],
            product_title=item["product_title"],
            variant_title=item["variant_title"],
            on_hand_qty=dec(item["on_hand_qty"]),
            current_unit_cost=dec(item["current_unit_cost"]),
            retail_price=dec(item["retail_price"]),
            weight_kg=dec(item["weight_kg"]),
        )
        for item in INITIAL_SANDBOX_CATALOG
    }


def get_sample_calculator_payload() -> dict[str, Any]:
    payload = json.loads(json.dumps(SAMPLE_SUPPLIER_INVOICE))
    payload["extra_charges"] = [dict(SAMPLE_FREIGHT_BILL), dict(SAMPLE_DUTY_BILL)]
    return payload


def parse_csv_invoice_bytes(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """Deterministically parse a supplier invoice CSV into the standard DockLedger payload."""
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row.")

    lines: list[dict[str, Any]] = []
    subtotal = Decimal("0.00")
    for idx, raw_row in enumerate(reader):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items()}
        sku = (
            row.get("supplier_sku")
            or row.get("sku")
            or row.get("item_code")
            or f"CSV-{idx + 1}"
        )
        desc = row.get("description") or row.get("item") or row.get("product") or sku
        qty = dec(row.get("ordered_qty") or row.get("qty") or row.get("quantity") or "1", "1")
        pack = dec(row.get("pack_size") or row.get("pack") or "1", "1")
        unit_price = dec(row.get("unit_price_doc") or row.get("unit_price") or row.get("price") or "0", "0")
        line_total = dec(
            row.get("line_total_doc") or row.get("line_total") or row.get("total"),
            str(q2(qty * unit_price)),
        )
        weight = dec(row.get("unit_weight_kg") or row.get("weight_kg") or row.get("weight") or "0", "0")
        subtotal = q2(subtotal + line_total)
        lines.append(
            {
                "supplier_sku": sku,
                "description": desc,
                "ordered_qty": str(qty),
                "pack_size": str(pack),
                "unit_price_doc": str(unit_price),
                "line_total_doc": str(line_total),
                "unit_weight_kg": str(weight),
                "shopify_sku": row.get("shopify_sku") or sku,
                "current_on_hand": row.get("current_on_hand") or "0",
                "current_unit_cost": row.get("current_unit_cost") or "0",
                "retail_price": row.get("retail_price") or "0",
            }
        )

    if not lines:
        raise ValueError("CSV file contains zero invoice rows.")

    return {
        "document_type": "supplier_invoice",
        "supplier_name": filename.rsplit(".", 1)[0],
        "invoice_number": f"CSV-{filename.rsplit('.', 1)[0][:10].upper()}",
        "currency": "USD",
        "base_currency": "USD",
        "fx_rate_to_base": "1",
        "stated_subtotal_doc": str(subtotal),
        "invoice_discount_doc": "0.00",
        "invoice_tax_doc": "0.00",
        "stated_total_doc": str(subtotal),
        "lines": lines,
        "extra_charges": [],
        "extraction_notes": ["Parsed deterministically from CSV without LLM inference."],
    }


def run_calculator_preview(payload: dict[str, Any]) -> dict[str, Any]:
    """Run stateless landed-cost + WAC calculation and produce exportable Audit CSV."""
    raw_lines = payload.get("lines") or []
    if not raw_lines:
        raise ValueError("Add at least one SKU line item to calculate landed cost.")

    default_catalog = _default_catalog_by_sku()
    catalog: dict[str, ShopifyInventoryState] = dict(default_catalog)
    lines: list[InvoiceLine] = []

    for idx, raw in enumerate(raw_lines):
        line_id = str(raw.get("id") or f"calc_ln_{idx + 1}")
        supplier_sku = str(raw.get("supplier_sku") or f"SKU-{idx + 1}").strip()
        target_sku = str(raw.get("shopify_sku") or supplier_sku).strip() or supplier_sku
        unit_weight = dec(raw.get("unit_weight_kg"), "0")
        ordered_qty = dec(raw.get("ordered_qty"), "1")
        pack_size = dec(raw.get("pack_size"), "1")
        unit_price = dec(raw.get("unit_price_doc"), "0")
        line_total = dec(raw.get("line_total_doc"), str(q2(ordered_qty * unit_price)))

        if target_sku not in catalog or any(
            k in raw for k in ("current_on_hand", "current_unit_cost", "retail_price")
        ):
            base_state = catalog.get(target_sku)
            catalog[target_sku] = ShopifyInventoryState(
                sku=target_sku,
                variant_id=base_state.variant_id if base_state else f"gid://shopify/ProductVariant/{idx + 1}",
                inventory_item_id=base_state.inventory_item_id
                if base_state
                else f"gid://shopify/InventoryItem/{idx + 1}",
                product_title=str(raw.get("description") or (base_state.product_title if base_state else target_sku)),
                variant_title=base_state.variant_title if base_state else "Default",
                on_hand_qty=dec(
                    raw.get("current_on_hand"),
                    str(base_state.on_hand_qty) if base_state else "0",
                ),
                current_unit_cost=dec(
                    raw.get("current_unit_cost"),
                    str(base_state.current_unit_cost) if base_state else "0",
                ),
                retail_price=dec(
                    raw.get("retail_price"),
                    str(base_state.retail_price) if base_state else "0",
                ),
                weight_kg=unit_weight if unit_weight > Decimal("0") else (base_state.weight_kg if base_state else Decimal("0")),
            )

        lines.append(
            InvoiceLine(
                id=line_id,
                supplier_sku=supplier_sku,
                description=str(raw.get("description") or supplier_sku).strip(),
                ordered_qty=ordered_qty,
                pack_size=pack_size,
                unit_price_doc=unit_price,
                line_total_doc=line_total,
                unit_weight_kg=unit_weight,
                shopify_sku=target_sku,
                match_confidence=1.0,
                match_source="calculator",
            )
        )

    charges: list[ExtraCharge] = []
    for idx, chg in enumerate(payload.get("extra_charges") or []):
        charges.append(
            ExtraCharge(
                id=str(chg.get("id") or f"calc_chg_{idx + 1}"),
                label=str(chg.get("label") or f"Charge #{idx + 1}").strip(),
                category=str(chg.get("category") or "freight").strip().lower(),
                amount_doc=dec(chg.get("amount_doc"), "0"),
                currency=str(chg.get("currency") or "USD").upper().strip(),
                fx_rate_to_base=dec(chg.get("fx_rate_to_base"), "1"),
                allocation_method=str(chg.get("allocation_method") or "value").strip().lower(),
                source_document=str(chg.get("source_document") or ""),
                is_retroactive=bool(chg.get("is_retroactive", False)),
            )
        )

    fx_rate = dec(payload.get("fx_rate_to_base"), "1")
    discount = dec(payload.get("invoice_discount_doc"), "0")
    tax = dec(payload.get("invoice_tax_doc"), "0")
    computed_sub = q2(sum((l.line_total_doc for l in lines), Decimal("0")))
    stated_sub = dec(payload.get("stated_subtotal_doc"), str(computed_sub))
    computed_tot = q2(computed_sub - discount + tax)
    stated_tot = dec(payload.get("stated_total_doc"), str(computed_tot))

    calc = calculate_batch(
        lines=lines,
        extra_charges=charges,
        invoice_fx_rate=fx_rate,
        stated_subtotal_doc=stated_sub,
        invoice_discount_doc=discount,
        invoice_tax_doc=tax,
        stated_total_doc=stated_tot,
        shopify_states_by_sku=catalog,
        retroactive_only=bool(payload.get("retroactive_only", False)),
    )

    batch_like = {
        "id": "calc_preview",
        "supplier_name": str(payload.get("supplier_name") or "Preview Supplier"),
        "invoice_number": str(payload.get("invoice_number") or "PREVIEW-001"),
        "invoice_date": str(payload.get("invoice_date") or "2026-12-11"),
        "currency": str(payload.get("currency") or "USD").upper(),
        "base_currency": str(payload.get("base_currency") or "USD").upper(),
        "fx_rate_to_base": str(fx_rate),
        "invoice_discount_doc": str(discount),
        "invoice_tax_doc": str(tax),
        "stated_subtotal_doc": str(stated_sub),
        "stated_total_doc": str(stated_tot),
        "retroactive_only": bool(payload.get("retroactive_only", False)),
        "lines": [l.to_dict() for l in lines],
        "extra_charges": [c.to_dict() for c in charges],
        "calculation": calc.to_dict(),
    }
    batch_like["audit_csv"] = export_landed_audit_csv(batch_like)
    return batch_like
