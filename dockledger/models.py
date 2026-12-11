from __future__ import annotations

from dataclasses import dataclass, field, asdict
from decimal import Decimal
from typing import Any


def dec(val: Any, default: str = "0") -> Decimal:
    """Safely coerce strings, ints, floats, or Decimals into exact Decimal."""
    if val is None or val == "":
        return Decimal(default)
    if isinstance(val, Decimal):
        return val
    if isinstance(val, bool):
        return Decimal(int(val))
    cleaned = str(val).strip().replace(",", "")
    if cleaned == "":
        return Decimal(default)
    return Decimal(cleaned)


@dataclass
class InvoiceLine:
    id: str
    supplier_sku: str
    description: str
    ordered_qty: Decimal
    pack_size: Decimal = Decimal("1")  # units per ordered pack/carton
    unit_price_doc: Decimal = Decimal("0")  # price per ordered pack/unit in doc currency
    line_total_doc: Decimal = Decimal("0")  # stated line total on PDF in doc currency
    unit_weight_kg: Decimal = Decimal("0")  # weight per individual sellable unit (kg)
    shopify_sku: str = ""
    shopify_variant_id: str = ""
    shopify_inventory_item_id: str = ""
    shopify_product_title: str = ""
    match_confidence: float = 0.0
    match_source: str = "unmatched"  # memory | exact_sku | fuzzy | manual | unmatched

    @property
    def receive_units(self) -> Decimal:
        return self.ordered_qty * self.pack_size

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "supplier_sku": self.supplier_sku,
            "description": self.description,
            "ordered_qty": str(self.ordered_qty),
            "pack_size": str(self.pack_size),
            "receive_units": str(self.receive_units),
            "unit_price_doc": str(self.unit_price_doc),
            "line_total_doc": str(self.line_total_doc),
            "unit_weight_kg": str(self.unit_weight_kg),
            "shopify_sku": self.shopify_sku,
            "shopify_variant_id": self.shopify_variant_id,
            "shopify_inventory_item_id": self.shopify_inventory_item_id,
            "shopify_product_title": self.shopify_product_title,
            "match_confidence": self.match_confidence,
            "match_source": self.match_source,
        }


@dataclass
class ExtraCharge:
    id: str
    label: str  # e.g., "Ocean Freight (Flexport #FLX-9921)", "US Customs Duty"
    category: str  # freight | duty | brokerage | insurance | handling | other
    amount_doc: Decimal
    currency: str
    fx_rate_to_base: Decimal = Decimal("1")
    allocation_method: str = "value"  # value | weight | quantity | equal
    source_document: str = ""
    is_retroactive: bool = False

    @property
    def amount_base(self) -> Decimal:
        return (self.amount_doc * self.fx_rate_to_base).quantize(Decimal("0.01"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "category": self.category,
            "amount_doc": str(self.amount_doc),
            "currency": self.currency,
            "fx_rate_to_base": str(self.fx_rate_to_base),
            "amount_base": str(self.amount_base),
            "allocation_method": self.allocation_method,
            "source_document": self.source_document,
            "is_retroactive": self.is_retroactive,
        }


@dataclass
class ShopifyInventoryState:
    sku: str
    variant_id: str
    inventory_item_id: str
    product_title: str
    variant_title: str
    on_hand_qty: Decimal
    current_unit_cost: Decimal
    retail_price: Decimal
    weight_kg: Decimal = Decimal("0")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "variant_id": self.variant_id,
            "inventory_item_id": self.inventory_item_id,
            "product_title": self.product_title,
            "variant_title": self.variant_title,
            "on_hand_qty": str(self.on_hand_qty),
            "current_unit_cost": str(self.current_unit_cost),
            "retail_price": str(self.retail_price),
            "weight_kg": str(self.weight_kg),
        }


@dataclass
class ReconciliationCheck:
    passed: bool
    stated_subtotal_doc: Decimal
    computed_subtotal_doc: Decimal
    subtotal_variance_doc: Decimal
    stated_total_doc: Decimal
    computed_total_doc: Decimal
    total_variance_doc: Decimal
    line_variances: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "stated_subtotal_doc": str(self.stated_subtotal_doc),
            "computed_subtotal_doc": str(self.computed_subtotal_doc),
            "subtotal_variance_doc": str(self.subtotal_variance_doc),
            "stated_total_doc": str(self.stated_total_doc),
            "computed_total_doc": str(self.computed_total_doc),
            "total_variance_doc": str(self.total_variance_doc),
            "line_variances": self.line_variances,
            "warnings": self.warnings,
        }


@dataclass
class LineCalculation:
    line_id: str
    supplier_sku: str
    shopify_sku: str
    description: str
    receive_units: Decimal
    merchandise_base: Decimal
    unit_merchandise_base: Decimal
    allocated_charges_base: Decimal
    charge_breakdown: dict[str, str]
    total_landed_base: Decimal
    unit_landed_base: Decimal
    # Dry-run Shopify impact
    current_on_hand: Decimal = Decimal("0")
    new_on_hand: Decimal = Decimal("0")
    current_unit_cost: Decimal = Decimal("0")
    new_wac_unit_cost: Decimal = Decimal("0")
    retail_price: Decimal = Decimal("0")
    old_margin_pct: Decimal | None = None
    new_margin_pct: Decimal | None = None
    ready_to_sync: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_id": self.line_id,
            "supplier_sku": self.supplier_sku,
            "shopify_sku": self.shopify_sku,
            "description": self.description,
            "receive_units": str(self.receive_units),
            "merchandise_base": str(self.merchandise_base),
            "unit_merchandise_base": str(self.unit_merchandise_base),
            "allocated_charges_base": str(self.allocated_charges_base),
            "charge_breakdown": self.charge_breakdown,
            "total_landed_base": str(self.total_landed_base),
            "unit_landed_base": str(self.unit_landed_base),
            "current_on_hand": str(self.current_on_hand),
            "new_on_hand": str(self.new_on_hand),
            "current_unit_cost": str(self.current_unit_cost),
            "new_wac_unit_cost": str(self.new_wac_unit_cost),
            "retail_price": str(self.retail_price),
            "old_margin_pct": str(self.old_margin_pct) if self.old_margin_pct is not None else None,
            "new_margin_pct": str(self.new_margin_pct) if self.new_margin_pct is not None else None,
            "ready_to_sync": self.ready_to_sync,
        }


@dataclass
class BatchCalculationResult:
    reconciliation: ReconciliationCheck
    line_calculations: list[LineCalculation]
    total_merchandise_base: Decimal
    total_extra_charges_base: Decimal
    grand_total_landed_base: Decimal
    total_receive_units: Decimal
    unmatched_line_count: int
    can_sync: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "reconciliation": self.reconciliation.to_dict(),
            "line_calculations": [lc.to_dict() for lc in self.line_calculations],
            "total_merchandise_base": str(self.total_merchandise_base),
            "total_extra_charges_base": str(self.total_extra_charges_base),
            "grand_total_landed_base": str(self.grand_total_landed_base),
            "total_receive_units": str(self.total_receive_units),
            "unmatched_line_count": self.unmatched_line_count,
            "can_sync": self.can_sync,
        }
