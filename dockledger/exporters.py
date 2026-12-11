"""Accounting & audit CSV exporters (Xero Bill CSV, QuickBooks Online CSV, Full Landed-Cost Audit CSV)."""

from __future__ import annotations

import csv
import io
from typing import Any


def export_landed_audit_csv(batch: dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "BatchID",
            "Supplier",
            "InvoiceNumber",
            "InvoiceDate",
            "SupplierSKU",
            "ShopifySKU",
            "Description",
            "ReceiveUnits",
            "MerchandiseBase",
            "UnitMerchandiseBase",
            "AllocatedChargesBase",
            "TotalLandedBase",
            "UnitLandedBase",
            "PrevOnHand",
            "NewOnHand",
            "PrevUnitCost",
            "NewWACUnitCost",
            "RetailPrice",
            "OldMarginPct",
            "NewMarginPct",
        ]
    )
    for lc in batch["calculation"]["line_calculations"]:
        writer.writerow(
            [
                batch["id"],
                batch["supplier_name"],
                batch["invoice_number"],
                batch["invoice_date"],
                lc["supplier_sku"],
                lc["shopify_sku"],
                lc["description"],
                lc["receive_units"],
                lc["merchandise_base"],
                lc["unit_merchandise_base"],
                lc["allocated_charges_base"],
                lc["total_landed_base"],
                lc["unit_landed_base"],
                lc["current_on_hand"],
                lc["new_on_hand"],
                lc["current_unit_cost"],
                lc["new_wac_unit_cost"],
                lc["retail_price"],
                lc["old_margin_pct"] or "",
                lc["new_margin_pct"] or "",
            ]
        )
    return buf.getvalue()


def export_xero_bill_csv(batch: dict[str, Any], account_code: str = "630") -> str:
    """Export standard Xero Bills Import CSV (Inventory Asset account 630 by default)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "*ContactName",
            "*InvoiceNumber",
            "*InvoiceDate",
            "*DueDate",
            "InventoryItemCode",
            "*Description",
            "*Quantity",
            "*UnitAmount",
            "*AccountCode",
            "*TaxType",
            "Currency",
        ]
    )
    for lc in batch["calculation"]["line_calculations"]:
        writer.writerow(
            [
                batch["supplier_name"],
                batch["invoice_number"],
                batch["invoice_date"],
                batch["invoice_date"],
                lc["shopify_sku"] or lc["supplier_sku"],
                f"{lc['description']} (Landed incl. freight & duty)",
                lc["receive_units"],
                lc["unit_landed_base"],
                account_code,
                "Tax Exempt",
                batch["base_currency"],
            ]
        )
    return buf.getvalue()
