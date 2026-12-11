"""100% deterministic financial engine for DockLedger.

AI extracts raw text from messy PDFs; this module owns EVERY calculation,
arithmetic check, penny-exact allocation, and Weighted Average Cost (WAC) formula.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Mapping

from .models import (
    BatchCalculationResult,
    ExtraCharge,
    InvoiceLine,
    LineCalculation,
    ReconciliationCheck,
    ShopifyInventoryState,
)

TWO_DP = Decimal("0.01")
FOUR_DP = Decimal("0.0001")
ZERO = Decimal("0")


def q2(value: Decimal) -> Decimal:
    return value.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def q4(value: Decimal) -> Decimal:
    return value.quantize(FOUR_DP, rounding=ROUND_HALF_UP)


def allocate_exact_pennies(total_amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Distribute `total_amount` proportionally across `weights` so the sum matches to the exact cent.

    Uses the largest-remainder (Hamilton) method to guarantee:
        sum(result) == q2(total_amount)
    """
    n = len(weights)
    if n == 0:
        return []
    target_cents = int((q2(total_amount) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    if target_cents == 0:
        return [Decimal("0.00")] * n

    positive_weights = [w if w > ZERO else ZERO for w in weights]
    weight_sum = sum(positive_weights, ZERO)
    if weight_sum <= ZERO:
        # Fallback to equal allocation when weights are all zero (e.g., missing product weights)
        positive_weights = [Decimal("1")] * n
        weight_sum = Decimal(n)

    sign = 1 if target_cents >= 0 else -1
    abs_cents = abs(target_cents)

    raw_shares = [(Decimal(abs_cents) * w) / weight_sum for w in positive_weights]
    floors = [int(share) for share in raw_shares]
    remainders = [share - Decimal(f) for share, f in zip(raw_shares, floors)]

    deficit = abs_cents - sum(floors)
    # Sort indices by descending remainder, deterministic tie-breaker by index
    order = sorted(range(n), key=lambda idx: (-remainders[idx], idx))
    for idx in order[:deficit]:
        floors[idx] += 1

    return [(Decimal(sign * c) / Decimal(100)).quantize(TWO_DP) for c in floors]


def verify_invoice_math(
    lines: list[InvoiceLine],
    stated_subtotal_doc: Decimal,
    invoice_discount_doc: Decimal,
    invoice_tax_doc: Decimal,
    stated_total_doc: Decimal,
    tolerance: Decimal = Decimal("0.02"),
) -> ReconciliationCheck:
    """Verify every extracted line and invoice total to catch OCR/LLM errors deterministically."""
    line_variances: list[dict[str, str]] = []
    warnings: list[str] = []

    computed_subtotal = ZERO
    for line in lines:
        expected_line = q2(line.ordered_qty * line.unit_price_doc)
        stated_line = q2(line.line_total_doc) if line.line_total_doc != ZERO else expected_line
        diff = q2(stated_line - expected_line)
        if abs(diff) > tolerance:
            line_variances.append(
                {
                    "line_id": line.id,
                    "supplier_sku": line.supplier_sku,
                    "expected": str(expected_line),
                    "stated": str(stated_line),
                    "variance": str(diff),
                }
            )
        computed_subtotal += stated_line
        if line.pack_size <= ZERO:
            warnings.append(f"Line {line.supplier_sku}: pack_size must be > 0.")
        if line.ordered_qty <= ZERO:
            warnings.append(f"Line {line.supplier_sku}: ordered_qty must be > 0.")

    computed_subtotal = q2(computed_subtotal)
    stated_sub = q2(stated_subtotal_doc) if stated_subtotal_doc != ZERO else computed_subtotal
    subtotal_var = q2(stated_sub - computed_subtotal)

    computed_total = q2(computed_subtotal - q2(invoice_discount_doc) + q2(invoice_tax_doc))
    stated_tot = q2(stated_total_doc) if stated_total_doc != ZERO else computed_total
    total_var = q2(stated_tot - computed_total)

    if abs(subtotal_var) > tolerance:
        warnings.append(
            f"Invoice subtotal mismatch: lines sum to {computed_subtotal} vs stated {stated_sub} (diff {subtotal_var})."
        )
    if abs(total_var) > tolerance:
        warnings.append(
            f"Invoice grand total mismatch: computed {computed_total} vs stated {stated_tot} (diff {total_var})."
        )

    passed = (
        len(line_variances) == 0
        and abs(subtotal_var) <= tolerance
        and abs(total_var) <= tolerance
        and all(l.ordered_qty > ZERO and l.pack_size > ZERO for l in lines)
    )

    return ReconciliationCheck(
        passed=passed,
        stated_subtotal_doc=stated_sub,
        computed_subtotal_doc=computed_subtotal,
        subtotal_variance_doc=subtotal_var,
        stated_total_doc=stated_tot,
        computed_total_doc=computed_total,
        total_variance_doc=total_var,
        line_variances=line_variances,
        warnings=warnings,
    )


def compute_weighted_average_cost(
    existing_qty: Decimal,
    existing_unit_cost: Decimal,
    received_qty: Decimal,
    received_unit_cost: Decimal,
) -> Decimal:
    """Compute moving Weighted Average Cost (WAC) safely.

    Guards:
    - If existing_qty <= 0 (out-of-stock or oversold negative stock), new WAC equals received_unit_cost.
    - If received_qty <= 0, keeps existing_unit_cost.
    """
    if received_qty <= ZERO:
        return q2(existing_unit_cost)
    if existing_qty <= ZERO:
        return q2(received_unit_cost)
    total_qty = existing_qty + received_qty
    if total_qty <= ZERO:
        return q2(received_unit_cost)
    blended = ((existing_qty * existing_unit_cost) + (received_qty * received_unit_cost)) / total_qty
    return q2(blended)


def compute_margin_pct(retail_price: Decimal, unit_cost: Decimal) -> Decimal | None:
    if retail_price <= ZERO:
        return None
    margin = ((retail_price - unit_cost) / retail_price) * Decimal("100")
    return q2(margin)


def calculate_batch(
    lines: list[InvoiceLine],
    extra_charges: list[ExtraCharge],
    invoice_fx_rate: Decimal,
    stated_subtotal_doc: Decimal,
    invoice_discount_doc: Decimal,
    invoice_tax_doc: Decimal,
    stated_total_doc: Decimal,
    shopify_states_by_sku: Mapping[str, ShopifyInventoryState],
    retroactive_only: bool = False,
) -> BatchCalculationResult:
    """Run full deterministic reconciliation, multi-bill landed cost allocation, and Shopify WAC diff.

    When `retroactive_only=True`, computes cost-only update (for freight/duty bills arriving
    weeks after the physical goods were already received into Shopify, so inventory quantity
    is NOT incremented twice).
    """
    recon = verify_invoice_math(
        lines=lines,
        stated_subtotal_doc=stated_subtotal_doc,
        invoice_discount_doc=invoice_discount_doc,
        invoice_tax_doc=invoice_tax_doc,
        stated_total_doc=stated_total_doc,
    )

    # Convert line merchandise totals to store base currency (allocating any invoice-level discount proportionally)
    raw_line_doc_totals = [
        q2(l.line_total_doc) if l.line_total_doc != ZERO else q2(l.ordered_qty * l.unit_price_doc)
        for l in lines
    ]
    discount_shares_doc = (
        allocate_exact_pennies(q2(invoice_discount_doc), raw_line_doc_totals)
        if invoice_discount_doc != ZERO
        else [Decimal("0.00")] * len(lines)
    )
    merchandise_base_list = [
        q2((doc_amt - disc) * invoice_fx_rate)
        for doc_amt, disc in zip(raw_line_doc_totals, discount_shares_doc)
    ]

    # Allocate each extra charge (freight, customs duty, brokerage, etc.) using its chosen method
    per_line_charge_totals = [Decimal("0.00")] * len(lines)
    per_line_breakdowns: list[dict[str, str]] = [{} for _ in lines]

    for charge in extra_charges:
        charge_base = charge.amount_base
        method = charge.allocation_method.lower()
        if method == "weight":
            weights = []
            for l in lines:
                w = l.unit_weight_kg
                if w <= ZERO and l.shopify_sku and l.shopify_sku in shopify_states_by_sku:
                    w = shopify_states_by_sku[l.shopify_sku].weight_kg
                weights.append(l.receive_units * w)
        elif method == "quantity":
            weights = [l.receive_units for l in lines]
        elif method == "equal":
            weights = [Decimal("1") for _ in lines]
        else:  # default: "value"
            weights = list(merchandise_base_list)

        allocated = allocate_exact_pennies(charge_base, weights)
        for idx, alloc_amt in enumerate(allocated):
            per_line_charge_totals[idx] = q2(per_line_charge_totals[idx] + alloc_amt)
            per_line_breakdowns[idx][charge.label] = str(alloc_amt)

    line_calcs: list[LineCalculation] = []
    unmatched = 0

    for idx, line in enumerate(lines):
        recv_units = line.receive_units
        merch_base = merchandise_base_list[idx]
        alloc_base = per_line_charge_totals[idx]
        total_landed = q2(merch_base + alloc_base)
        unit_merch = q4(merch_base / recv_units) if recv_units > ZERO else ZERO
        unit_landed = q4(total_landed / recv_units) if recv_units > ZERO else ZERO

        state = shopify_states_by_sku.get(line.shopify_sku) if line.shopify_sku else None
        if state is None:
            unmatched += 1
            cur_qty = ZERO
            cur_cost = ZERO
            retail = ZERO
            new_qty = recv_units if not retroactive_only else ZERO
            new_wac = q2(unit_landed)
            ready = False
        else:
            cur_qty = state.on_hand_qty
            cur_cost = state.current_unit_cost
            retail = state.retail_price
            if retroactive_only:
                # Goods already in stock: blend retroactive extra charge delta into existing on-hand units
                new_qty = cur_qty
                retro_per_unit = (
                    q4(alloc_base / cur_qty) if cur_qty > ZERO else q4(alloc_base / recv_units)
                )
                new_wac = q2(cur_cost + retro_per_unit)
            else:
                new_qty = cur_qty + recv_units
                new_wac = compute_weighted_average_cost(
                    existing_qty=cur_qty,
                    existing_unit_cost=cur_cost,
                    received_qty=recv_units,
                    received_unit_cost=unit_landed,
                )
            ready = recv_units > ZERO

        line_calcs.append(
            LineCalculation(
                line_id=line.id,
                supplier_sku=line.supplier_sku,
                shopify_sku=line.shopify_sku,
                description=line.description,
                receive_units=recv_units,
                merchandise_base=merch_base,
                unit_merchandise_base=unit_merch,
                allocated_charges_base=alloc_base,
                charge_breakdown=per_line_breakdowns[idx],
                total_landed_base=total_landed,
                unit_landed_base=unit_landed,
                current_on_hand=cur_qty,
                new_on_hand=new_qty,
                current_unit_cost=cur_cost,
                new_wac_unit_cost=new_wac,
                retail_price=retail,
                old_margin_pct=compute_margin_pct(retail, cur_cost),
                new_margin_pct=compute_margin_pct(retail, new_wac),
                ready_to_sync=ready,
            )
        )

    total_merch = q2(sum(merchandise_base_list, ZERO))
    total_extra = q2(sum((c.amount_base for c in extra_charges), ZERO))
    grand_total = q2(total_merch + total_extra)
    total_units = sum((l.receive_units for l in lines), ZERO)
    can_sync = len(lines) > 0 and unmatched == 0 and recon.passed

    return BatchCalculationResult(
        reconciliation=recon,
        line_calculations=line_calcs,
        total_merchandise_base=total_merch,
        total_extra_charges_base=total_extra,
        grand_total_landed_base=grand_total,
        total_receive_units=total_units,
        unmatched_line_count=unmatched,
        can_sync=can_sync,
    )
