"""Realistic sandbox Shopify catalog and 3-document multi-currency sample receiving packet."""

from __future__ import annotations

INITIAL_SANDBOX_CATALOG = [
    {
        "sku": "KETTLE-MATTE-BLK",
        "variant_id": "gid://shopify/ProductVariant/501001",
        "inventory_item_id": "gid://shopify/InventoryItem/901001",
        "product_title": "Pour-Over Electric Kettle 0.9L",
        "variant_title": "Matte Black",
        "on_hand_qty": "42",
        "current_unit_cost": "24.80",
        "retail_price": "89.00",
        "weight_kg": "1.350",
    },
    {
        "sku": "GRINDER-BURR-64",
        "variant_id": "gid://shopify/ProductVariant/501002",
        "inventory_item_id": "gid://shopify/InventoryItem/901002",
        "product_title": "Precision Flat-Burr Coffee Grinder 64mm",
        "variant_title": "Brushed Aluminum",
        "on_hand_qty": "18",
        "current_unit_cost": "78.50",
        "retail_price": "249.00",
        "weight_kg": "3.800",
    },
    {
        "sku": "SCALE-FLOW-PRO",
        "variant_id": "gid://shopify/ProductVariant/501003",
        "inventory_item_id": "gid://shopify/InventoryItem/901003",
        "product_title": "Espresso Flow-Rate Smart Scale",
        "variant_title": "Obsidian",
        "on_hand_qty": "65",
        "current_unit_cost": "14.20",
        "retail_price": "59.00",
        "weight_kg": "0.420",
    },
    {
        "sku": "FILTER-V60-100PK",
        "variant_id": "gid://shopify/ProductVariant/501004",
        "inventory_item_id": "gid://shopify/InventoryItem/901004",
        "product_title": "Unbleached Conical Paper Filters (100-Pack)",
        "variant_title": "Size 02",
        "on_hand_qty": "190",
        "current_unit_cost": "2.15",
        "retail_price": "9.50",
        "weight_kg": "0.180",
    },
]

# Realistic multi-document packet:
# 1) Factory Invoice (USD) using mixed carton packs (e.g. 12 pcs/ctn, 24 pcs/ctn, 50 pks/ctn)
# 2) Separate Ocean Freight Bill (EUR @ 1.09 FX -> USD) allocated by WEIGHT
# 3) Separate Customs Duty & Brokerage Statement (USD) allocated by VALUE
SAMPLE_SUPPLIER_INVOICE = {
    "document_type": "supplier_invoice",
    "supplier_name": "Shenzhen Apex Appliances Co., Ltd.",
    "invoice_number": "APX-2026-8841",
    "invoice_date": "2026-12-08",
    "po_number": "PO-2026-0419",
    "currency": "USD",
    "base_currency": "USD",
    "fx_rate_to_base": "1",
    "stated_subtotal_doc": "10980.00",
    "invoice_discount_doc": "220.00",
    "invoice_tax_doc": "0.00",
    "stated_total_doc": "10760.00",
    "lines": [
        {
            "supplier_sku": "APX-KT09-BLK",
            "description": "Electric Gooseneck Kettle 0.9L Matte Black (6 pcs/ctn)",
            "ordered_qty": "20",
            "pack_size": "6",
            "unit_price_doc": "135.00",
            "line_total_doc": "2700.00",
            "unit_weight_kg": "1.350",
            "shopify_sku": "KETTLE-MATTE-BLK",
        },
        {
            "supplier_sku": "APX-GR64-ALU",
            "description": "Flat-Burr Coffee Grinder 64mm Aluminum (2 pcs/ctn)",
            "ordered_qty": "30",
            "pack_size": "2",
            "unit_price_doc": "144.00",
            "line_total_doc": "4320.00",
            "unit_weight_kg": "3.800",
            "shopify_sku": "GRINDER-BURR-64",
        },
        {
            "supplier_sku": "APX-SC02-OBS",
            "description": "Flow-Rate Smart Espresso Scale Obsidian (12 pcs/ctn)",
            "ordered_qty": "20",
            "pack_size": "12",
            "unit_price_doc": "148.00",
            "line_total_doc": "2960.00",
            "unit_weight_kg": "0.420",
            "shopify_sku": "SCALE-FLOW-PRO",
        },
        {
            "supplier_sku": "APX-FLT-02",
            "description": "Conical Paper Filter 100pk Size 02 (50 pks/ctn)",
            "ordered_qty": "10",
            "pack_size": "50",
            "unit_price_doc": "100.00",
            "line_total_doc": "1000.00",
            "unit_weight_kg": "0.180",
            "shopify_sku": "FILTER-V60-100PK",
        },
    ],
    "extraction_notes": [
        "Detected carton billing on all 4 lines (6/ctn, 2/ctn, 12/ctn, 50/ctn) and normalized to sellable units.",
        "Volume rebate ($220.00) allocated proportionally across merchandise lines before landed-cost split.",
    ],
}

SAMPLE_FREIGHT_BILL = {
    "label": "Ocean LCL Freight + Port Handling (Flexport #FLX-99214)",
    "category": "freight",
    "amount_doc": "840.00",
    "currency": "EUR",
    "fx_rate_to_base": "1.09",
    "allocation_method": "weight",
    "source_document": "Flexport_FLX-99214.pdf",
    "is_retroactive": False,
}

SAMPLE_DUTY_BILL = {
    "label": "Import Customs Duty + Entry Brokerage (Entry #US-77410)",
    "category": "duty",
    "amount_doc": "645.60",
    "currency": "USD",
    "fx_rate_to_base": "1",
    "allocation_method": "value",
    "source_document": "CBP_Entry_US-77410.pdf",
    "is_retroactive": False,
}
