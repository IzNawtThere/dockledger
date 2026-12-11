import unittest
from decimal import Decimal

from dockledger.math_engine import (
    allocate_exact_pennies,
    calculate_batch,
    compute_weighted_average_cost,
    verify_invoice_math,
)
from dockledger.models import ExtraCharge, InvoiceLine, ShopifyInventoryState


class TestMathEngine(unittest.TestCase):
    def test_exact_penny_allocation_sums_precisely(self):
        parts = allocate_exact_pennies(Decimal("100.00"), [Decimal("1"), Decimal("1"), Decimal("1")])
        self.assertEqual(sum(parts, Decimal("0")), Decimal("100.00"))
        self.assertEqual(parts, [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")])

    def test_zero_weight_falls_back_to_equal(self):
        parts = allocate_exact_pennies(Decimal("50.00"), [Decimal("0"), Decimal("0")])
        self.assertEqual(parts, [Decimal("25.00"), Decimal("25.00")])

    def test_verify_invoice_math_catches_ocr_variance(self):
        lines = [
            InvoiceLine(
                id="l1",
                supplier_sku="SKU1",
                description="Widget",
                ordered_qty=Decimal("10"),
                pack_size=Decimal("1"),
                unit_price_doc=Decimal("12.50"),
                line_total_doc=Decimal("130.00"),  # Should be 125.00 (OCR misread!)
            )
        ]
        recon = verify_invoice_math(
            lines=lines,
            stated_subtotal_doc=Decimal("130.00"),
            invoice_discount_doc=Decimal("0"),
            invoice_tax_doc=Decimal("0"),
            stated_total_doc=Decimal("130.00"),
        )
        self.assertFalse(recon.passed)
        self.assertEqual(len(recon.line_variances), 1)
        self.assertEqual(recon.line_variances[0]["variance"], "5.00")

    def test_wac_guards_zero_and_negative_stock(self):
        # Normal blending: (10 * $10 + 10 * $20) / 20 = $15.00
        self.assertEqual(
            compute_weighted_average_cost(Decimal("10"), Decimal("10.00"), Decimal("10"), Decimal("20.00")),
            Decimal("15.00"),
        )
        # Zero stock -> takes received unit cost
        self.assertEqual(
            compute_weighted_average_cost(Decimal("0"), Decimal("10.00"), Decimal("10"), Decimal("22.50")),
            Decimal("22.50"),
        )
        # Oversold negative stock -> takes received unit cost safely
        self.assertEqual(
            compute_weighted_average_cost(Decimal("-3"), Decimal("10.00"), Decimal("10"), Decimal("22.50")),
            Decimal("22.50"),
        )

    def test_multi_bill_landed_cost_conservation_and_retroactive_mode(self):
        lines = [
            InvoiceLine(
                id="l1",
                supplier_sku="S-A",
                description="Heavy Item",
                ordered_qty=Decimal("10"),
                pack_size=Decimal("2"),  # 20 units
                unit_price_doc=Decimal("20.00"),
                line_total_doc=Decimal("200.00"),
                unit_weight_kg=Decimal("5.0"),  # 100kg total
                shopify_sku="SHOP-A",
            ),
            InvoiceLine(
                id="l2",
                supplier_sku="S-B",
                description="Light Expensive Item",
                ordered_qty=Decimal("5"),
                pack_size=Decimal("4"),  # 20 units
                unit_price_doc=Decimal("160.00"),
                line_total_doc=Decimal("800.00"),
                unit_weight_kg=Decimal("0.5"),  # 10kg total
                shopify_sku="SHOP-B",
            ),
        ]
        charges = [
            ExtraCharge(
                id="c1",
                label="Ocean Freight EUR",
                category="freight",
                amount_doc=Decimal("100.00"),
                currency="EUR",
                fx_rate_to_base=Decimal("1.10"),  # $110.00 base
                allocation_method="weight",
            ),
            ExtraCharge(
                id="c2",
                label="Import Duty",
                category="duty",
                amount_doc=Decimal("100.00"),
                currency="USD",
                fx_rate_to_base=Decimal("1.00"),  # $100.00 base
                allocation_method="value",
            ),
        ]
        catalog = {
            "SHOP-A": ShopifyInventoryState(
                sku="SHOP-A",
                variant_id="v1",
                inventory_item_id="i1",
                product_title="Heavy",
                variant_title="Default",
                on_hand_qty=Decimal("20"),
                current_unit_cost=Decimal("12.00"),
                retail_price=Decimal("40.00"),
                weight_kg=Decimal("5.0"),
            ),
            "SHOP-B": ShopifyInventoryState(
                sku="SHOP-B",
                variant_id="v2",
                inventory_item_id="i2",
                product_title="Light",
                variant_title="Default",
                on_hand_qty=Decimal("20"),
                current_unit_cost=Decimal("42.00"),
                retail_price=Decimal("120.00"),
                weight_kg=Decimal("0.5"),
            ),
        }

        res = calculate_batch(
            lines=lines,
            extra_charges=charges,
            invoice_fx_rate=Decimal("1.00"),
            stated_subtotal_doc=Decimal("1000.00"),
            invoice_discount_doc=Decimal("0.00"),
            invoice_tax_doc=Decimal("0.00"),
            stated_total_doc=Decimal("1000.00"),
            shopify_states_by_sku=catalog,
        )
        self.assertTrue(res.can_sync)
        self.assertEqual(res.total_merchandise_base, Decimal("1000.00"))
        self.assertEqual(res.total_extra_charges_base, Decimal("210.00"))
        self.assertEqual(res.grand_total_landed_base, Decimal("1210.00"))
        # Sum of allocated landed line totals MUST equal exact grand total down to the cent
        summed_landed = sum((lc.total_landed_base for lc in res.line_calculations), Decimal("0"))
        self.assertEqual(summed_landed, Decimal("1210.00"))

        # Heavy item gets 100/110 of freight ($100.00) + 200/1000 of duty ($20.00) = $120.00
        self.assertEqual(res.line_calculations[0].allocated_charges_base, Decimal("120.00"))
        self.assertEqual(res.line_calculations[1].allocated_charges_base, Decimal("90.00"))

        # Retroactive mode must NOT increment on-hand quantities
        retro = calculate_batch(
            lines=lines,
            extra_charges=charges,
            invoice_fx_rate=Decimal("1.00"),
            stated_subtotal_doc=Decimal("1000.00"),
            invoice_discount_doc=Decimal("0.00"),
            invoice_tax_doc=Decimal("0.00"),
            stated_total_doc=Decimal("1000.00"),
            shopify_states_by_sku=catalog,
            retroactive_only=True,
        )
        self.assertEqual(retro.line_calculations[0].new_on_hand, Decimal("20"))
        self.assertEqual(retro.line_calculations[0].new_wac_unit_cost, Decimal("18.00"))  # 12 + 120/20


if __name__ == "__main__":
    unittest.main()
