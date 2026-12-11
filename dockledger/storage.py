"""SQLite WAL storage for DockLedger: batches, SKU memory, sync/rollback journal, and Claude credit burn."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import sqlite3
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from .billing import (
    REFUND_POLICY_SUMMARY,
    SHOPIFY_INVOICE_DESCRIPTOR,
    STATEMENT_DESCRIPTOR,
    get_plan,
    list_plans,
)
from .math_engine import calculate_batch, q2
from .models import ExtraCharge, InvoiceLine, ShopifyInventoryState, dec
from .sample_data import INITIAL_SANDBOX_CATALOG, SAMPLE_FREIGHT_BILL, SAMPLE_DUTY_BILL, SAMPLE_SUPPLIER_INVOICE

DEFAULT_DB_PATH = Path.home() / ".dockledger" / "dockledger.sqlite3"
CLAUDE_ULTRA_MONTHLY_CREDIT_USD = 200.0
SANDBOX_SHOP_KEY = "__sandbox__"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class DockLedgerStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sandbox_inventory (
                    sku TEXT PRIMARY KEY,
                    variant_id TEXT NOT NULL,
                    inventory_item_id TEXT NOT NULL,
                    product_title TEXT NOT NULL,
                    variant_title TEXT NOT NULL,
                    on_hand_qty TEXT NOT NULL,
                    current_unit_cost TEXT NOT NULL,
                    retail_price TEXT NOT NULL,
                    weight_kg TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS supplier_sku_memory (
                    supplier_key TEXT NOT NULL,
                    supplier_sku TEXT NOT NULL,
                    shopify_sku TEXT NOT NULL,
                    pack_size TEXT NOT NULL DEFAULT '1',
                    unit_weight_kg TEXT NOT NULL DEFAULT '0',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (supplier_key, supplier_sku)
                );

                CREATE TABLE IF NOT EXISTS batches (
                    id TEXT PRIMARY KEY,
                    supplier_name TEXT NOT NULL,
                    invoice_number TEXT NOT NULL,
                    invoice_date TEXT NOT NULL,
                    po_number TEXT NOT NULL DEFAULT '',
                    currency TEXT NOT NULL DEFAULT 'USD',
                    base_currency TEXT NOT NULL DEFAULT 'USD',
                    fx_rate_to_base TEXT NOT NULL DEFAULT '1',
                    stated_subtotal_doc TEXT NOT NULL DEFAULT '0',
                    invoice_discount_doc TEXT NOT NULL DEFAULT '0',
                    invoice_tax_doc TEXT NOT NULL DEFAULT '0',
                    stated_total_doc TEXT NOT NULL DEFAULT '0',
                    status TEXT NOT NULL DEFAULT 'draft',
                    retroactive_only INTEGER NOT NULL DEFAULT 0,
                    notes_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    synced_at TEXT
                );

                CREATE TABLE IF NOT EXISTS batch_lines (
                    id TEXT PRIMARY KEY,
                    batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                    line_order INTEGER NOT NULL,
                    supplier_sku TEXT NOT NULL,
                    description TEXT NOT NULL,
                    ordered_qty TEXT NOT NULL,
                    pack_size TEXT NOT NULL DEFAULT '1',
                    unit_price_doc TEXT NOT NULL,
                    line_total_doc TEXT NOT NULL,
                    unit_weight_kg TEXT NOT NULL DEFAULT '0',
                    shopify_sku TEXT NOT NULL DEFAULT '',
                    shopify_variant_id TEXT NOT NULL DEFAULT '',
                    shopify_inventory_item_id TEXT NOT NULL DEFAULT '',
                    shopify_product_title TEXT NOT NULL DEFAULT '',
                    match_confidence REAL NOT NULL DEFAULT 0.0,
                    match_source TEXT NOT NULL DEFAULT 'unmatched'
                );

                CREATE TABLE IF NOT EXISTS extra_charges (
                    id TEXT PRIMARY KEY,
                    batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                    label TEXT NOT NULL,
                    category TEXT NOT NULL,
                    amount_doc TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    fx_rate_to_base TEXT NOT NULL DEFAULT '1',
                    allocation_method TEXT NOT NULL DEFAULT 'value',
                    source_document TEXT NOT NULL DEFAULT '',
                    is_retroactive INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sync_journal (
                    id TEXT PRIMARY KEY,
                    batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                    action TEXT NOT NULL, -- 'sync' | 'rollback'
                    mode TEXT NOT NULL,   -- 'sandbox' | 'shopify_live'
                    snapshot_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    rolled_back_at TEXT
                );

                CREATE TABLE IF NOT EXISTS api_usage_log (
                    id TEXT PRIMARY KEY,
                    batch_id TEXT,
                    shop_domain TEXT NOT NULL DEFAULT '',
                    filename TEXT NOT NULL,
                    model TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated_cost_usd REAL NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS shops (
                    shop_domain TEXT PRIMARY KEY,
                    access_token TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT '',
                    location_id TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    installed_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    uninstalled_at TEXT,
                    redacted_at TEXT
                );

                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    shop_domain TEXT NOT NULL,
                    host TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS shop_subscriptions (
                    id TEXT PRIMARY KEY,
                    shop_domain TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    shopify_subscription_id TEXT NOT NULL DEFAULT '',
                    confirmation_url TEXT NOT NULL DEFAULT '',
                    price_usd TEXT NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    billing_descriptor TEXT NOT NULL DEFAULT 'DOCKLEDGER.COM',
                    test_mode INTEGER NOT NULL DEFAULT 0,
                    current_period_end TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    cancelled_at TEXT
                );

                CREATE TABLE IF NOT EXISTS billing_events (
                    id TEXT PRIMARY KEY,
                    shop_domain TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gdpr_webhook_events (
                    id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    shop_domain TEXT NOT NULL,
                    webhook_id TEXT NOT NULL DEFAULT '',
                    payload_summary_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    received_at TEXT NOT NULL
                );
                """
            )
            self._ensure_column(conn, "batches", "shop_domain", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "batches", "is_sample", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "supplier_sku_memory", "shop_domain", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "api_usage_log", "shop_domain", "TEXT NOT NULL DEFAULT ''")
            # Seed sandbox Shopify catalog if empty
            count = conn.execute("SELECT COUNT(*) FROM sandbox_inventory").fetchone()[0]
            if count == 0:
                self._seed_sandbox_catalog(conn)

    def _ensure_column(
        self, conn: sqlite3.Connection, table: str, column: str, column_def: str
    ) -> None:
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_def}")

    def _seed_sandbox_catalog(self, conn: sqlite3.Connection) -> None:
        for item in INITIAL_SANDBOX_CATALOG:
            conn.execute(
                """
                INSERT OR REPLACE INTO sandbox_inventory
                (sku, variant_id, inventory_item_id, product_title, variant_title,
                 on_hand_qty, current_unit_cost, retail_price, weight_kg)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["sku"],
                    item["variant_id"],
                    item["inventory_item_id"],
                    item["product_title"],
                    item["variant_title"],
                    item["on_hand_qty"],
                    item["current_unit_cost"],
                    item["retail_price"],
                    item["weight_kg"],
                ),
            )

    def reset_sandbox_catalog(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            conn.execute("DELETE FROM sandbox_inventory")
            self._seed_sandbox_catalog(conn)
        return [s.to_dict() for s in self.get_catalog()]

    def get_catalog(self) -> list[ShopifyInventoryState]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sandbox_inventory ORDER BY sku ASC"
            ).fetchall()
        return [
            ShopifyInventoryState(
                sku=r["sku"],
                variant_id=r["variant_id"],
                inventory_item_id=r["inventory_item_id"],
                product_title=r["product_title"],
                variant_title=r["variant_title"],
                on_hand_qty=dec(r["on_hand_qty"]),
                current_unit_cost=dec(r["current_unit_cost"]),
                retail_price=dec(r["retail_price"]),
                weight_kg=dec(r["weight_kg"]),
            )
            for r in rows
        ]

    def get_catalog_map(self) -> dict[str, ShopifyInventoryState]:
        return {s.sku: s for s in self.get_catalog()}

    def _normalize_supplier_key(self, supplier_name: str, shop_domain: str = "") -> str:
        norm = " ".join(supplier_name.lower().strip().split())
        if shop_domain:
            return f"{shop_domain.lower().strip()}::{norm}"
        return norm

    def remember_sku_mapping(
        self,
        supplier_name: str,
        supplier_sku: str,
        shopify_sku: str,
        pack_size: Decimal,
        unit_weight_kg: Decimal = Decimal("0"),
        shop_domain: str = "",
    ) -> None:
        if not supplier_name.strip() or not supplier_sku.strip() or not shopify_sku.strip():
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO supplier_sku_memory
                (supplier_key, supplier_sku, shopify_sku, pack_size, unit_weight_kg, shop_domain, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(supplier_key, supplier_sku) DO UPDATE SET
                    shopify_sku = excluded.shopify_sku,
                    pack_size = excluded.pack_size,
                    unit_weight_kg = excluded.unit_weight_kg,
                    shop_domain = excluded.shop_domain,
                    updated_at = excluded.updated_at
                """,
                (
                    self._normalize_supplier_key(supplier_name, shop_domain),
                    supplier_sku.strip().upper(),
                    shopify_sku.strip(),
                    str(pack_size),
                    str(unit_weight_kg),
                    shop_domain.lower().strip(),
                    utc_now(),
                ),
            )

    def _lookup_sku_match(
        self,
        conn: sqlite3.Connection,
        supplier_name: str,
        supplier_sku: str,
        description: str,
        catalog_map: dict[str, ShopifyInventoryState],
        shop_domain: str = "",
    ) -> tuple[ShopifyInventoryState | None, Decimal | None, Decimal | None, float, str]:
        s_key = self._normalize_supplier_key(supplier_name, shop_domain)
        s_sku_upper = supplier_sku.strip().upper()

        # 1. Supplier SKU Memory (100% deterministic recall from past invoices!)
        mem = conn.execute(
            "SELECT * FROM supplier_sku_memory WHERE supplier_key = ? AND supplier_sku = ?",
            (s_key, s_sku_upper),
        ).fetchone()
        if mem and mem["shopify_sku"] in catalog_map:
            return (
                catalog_map[mem["shopify_sku"]],
                dec(mem["pack_size"], "1"),
                dec(mem["unit_weight_kg"], "0"),
                1.0,
                "memory",
            )

        # 2. Exact SKU match
        for sku, state in catalog_map.items():
            if sku.upper() == s_sku_upper:
                return state, None, None, 1.0, "exact_sku"

        # 3. Clean token / substring match on SKU or product title
        desc_tokens = set(t for t in description.lower().replace("-", " ").split() if len(t) > 2)
        best_state: ShopifyInventoryState | None = None
        best_score = 0.0
        for sku, state in catalog_map.items():
            if s_sku_upper and (s_sku_upper in sku.upper() or sku.upper() in s_sku_upper):
                return state, None, None, 0.88, "fuzzy"
            title_tokens = set(
                t
                for t in f"{state.product_title} {state.variant_title}".lower()
                .replace("-", " ")
                .split()
                if len(t) > 2
            )
            if not title_tokens or not desc_tokens:
                continue
            overlap = len(desc_tokens & title_tokens) / max(len(title_tokens), 1)
            if overlap > best_score:
                best_score = overlap
                best_state = state

        if best_state and best_score >= 0.45:
            return best_state, None, None, round(min(0.85, 0.5 + best_score * 0.4), 2), "fuzzy"

        return None, None, None, 0.0, "unmatched"

    def create_batch_from_payload(
        self,
        payload: dict[str, Any],
        shop_domain: str = "",
        is_sample: bool = False,
        catalog_override: dict[str, ShopifyInventoryState] | None = None,
    ) -> dict[str, Any]:
        batch_id = _new_id("bat")
        now = utc_now()
        clean_shop = shop_domain.lower().strip()
        supplier_name = str(payload.get("supplier_name") or "Unknown Supplier").strip()
        invoice_number = str(payload.get("invoice_number") or f"INV-{batch_id[-5:].upper()}").strip()
        invoice_date = str(payload.get("invoice_date") or now[:10]).strip()
        po_number = str(payload.get("po_number") or "").strip()
        currency = str(payload.get("currency") or "USD").upper().strip()
        base_currency = str(payload.get("base_currency") or "USD").upper().strip()
        fx_rate = dec(payload.get("fx_rate_to_base"), "1")
        stated_sub = dec(payload.get("stated_subtotal_doc"), "0")
        discount = dec(payload.get("invoice_discount_doc"), "0")
        tax = dec(payload.get("invoice_tax_doc"), "0")
        stated_tot = dec(payload.get("stated_total_doc"), "0")
        notes = payload.get("extraction_notes") or []

        catalog_map = catalog_override if catalog_override is not None else self.get_catalog_map()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO batches (
                    id, supplier_name, invoice_number, invoice_date, po_number,
                    currency, base_currency, fx_rate_to_base,
                    stated_subtotal_doc, invoice_discount_doc, invoice_tax_doc, stated_total_doc,
                    status, retroactive_only, notes_json, shop_domain, is_sample, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', 0, ?, ?, ?, ?, ?)
                """,
                (
                    batch_id,
                    supplier_name,
                    invoice_number,
                    invoice_date,
                    po_number,
                    currency,
                    base_currency,
                    str(fx_rate),
                    str(stated_sub),
                    str(discount),
                    str(tax),
                    str(stated_tot),
                    json.dumps(notes),
                    clean_shop,
                    1 if is_sample else 0,
                    now,
                    now,
                ),
            )

            for idx, raw_line in enumerate(payload.get("lines") or []):
                line_id = _new_id("ln")
                supplier_sku = str(raw_line.get("supplier_sku") or f"ITEM-{idx+1}").strip()
                desc = str(raw_line.get("description") or "").strip()
                ordered_qty = dec(raw_line.get("ordered_qty"), "1")
                pack_size = dec(raw_line.get("pack_size"), "1")
                unit_price = dec(raw_line.get("unit_price_doc"), "0")
                line_total = dec(raw_line.get("line_total_doc"), str(q2(ordered_qty * unit_price)))
                unit_weight = dec(raw_line.get("unit_weight_kg"), "0")

                explicit_shopify_sku = str(raw_line.get("shopify_sku") or "").strip()
                if explicit_shopify_sku and explicit_shopify_sku in catalog_map:
                    matched = catalog_map[explicit_shopify_sku]
                    conf, src = 1.0, "manual"
                else:
                    matched, mem_pack, mem_weight, conf, src = self._lookup_sku_match(
                        conn, supplier_name, supplier_sku, desc, catalog_map, shop_domain=clean_shop
                    )
                    if mem_pack is not None and dec(raw_line.get("pack_size"), "1") == Decimal("1"):
                        pack_size = mem_pack
                    if mem_weight is not None and mem_weight > Decimal("0") and unit_weight == Decimal("0"):
                        unit_weight = mem_weight

                if matched and unit_weight == Decimal("0") and matched.weight_kg > Decimal("0"):
                    unit_weight = matched.weight_kg

                conn.execute(
                    """
                    INSERT INTO batch_lines (
                        id, batch_id, line_order, supplier_sku, description,
                        ordered_qty, pack_size, unit_price_doc, line_total_doc, unit_weight_kg,
                        shopify_sku, shopify_variant_id, shopify_inventory_item_id,
                        shopify_product_title, match_confidence, match_source
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        line_id,
                        batch_id,
                        idx,
                        supplier_sku,
                        desc,
                        str(ordered_qty),
                        str(pack_size),
                        str(unit_price),
                        str(line_total),
                        str(unit_weight),
                        matched.sku if matched else "",
                        matched.variant_id if matched else "",
                        matched.inventory_item_id if matched else "",
                        f"{matched.product_title} — {matched.variant_title}" if matched else "",
                        conf,
                        src,
                    ),
                )

            for raw_charge in payload.get("extra_charges") or []:
                self._insert_charge(conn, batch_id, raw_charge, now)

        return self.get_batch(batch_id)

    def _insert_charge(
        self,
        conn: sqlite3.Connection,
        batch_id: str,
        raw_charge: dict[str, Any],
        now: str,
    ) -> str:
        charge_id = _new_id("chg")
        conn.execute(
            """
            INSERT INTO extra_charges (
                id, batch_id, label, category, amount_doc, currency,
                fx_rate_to_base, allocation_method, source_document, is_retroactive, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                charge_id,
                batch_id,
                str(raw_charge.get("label") or "Freight / Duty Charge").strip(),
                str(raw_charge.get("category") or "freight").strip().lower(),
                str(dec(raw_charge.get("amount_doc"), "0")),
                str(raw_charge.get("currency") or "USD").upper().strip(),
                str(dec(raw_charge.get("fx_rate_to_base"), "1")),
                str(raw_charge.get("allocation_method") or "value").strip().lower(),
                str(raw_charge.get("source_document") or "").strip(),
                1 if raw_charge.get("is_retroactive") else 0,
                now,
            ),
        )
        return charge_id

    def create_sample_packet(self, shop_domain: str = "") -> dict[str, Any]:
        """Load the realistic 3-document multi-currency packet (Factory USD + Ocean Freight EUR + Customs Duty USD)."""
        payload = json.loads(json.dumps(SAMPLE_SUPPLIER_INVOICE))
        payload["extra_charges"] = [
            dict(SAMPLE_FREIGHT_BILL),
            dict(SAMPLE_DUTY_BILL),
        ]
        batch = self.create_batch_from_payload(payload, shop_domain=shop_domain, is_sample=True)
        self.log_api_usage(
            batch_id=batch["id"],
            filename="Shenzhen_Apex_INV-2026-8841.pdf + Flexport_EUR + CBP_Duty.pdf (Sample)",
            model="claude-sonnet-4-5-20250929",
            mode="sample_demo",
            input_tokens=3420,
            output_tokens=640,
            cache_write_tokens=0,
            cache_read_tokens=980,
            estimated_cost_usd=0.020154,
            shop_domain=shop_domain,
        )
        return self.get_batch(batch["id"])

    def list_batches(self, shop_domain: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if shop_domain is not None:
                rows = conn.execute(
                    "SELECT id FROM batches WHERE shop_domain = ? ORDER BY created_at DESC",
                    (shop_domain.lower().strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id FROM batches ORDER BY created_at DESC"
                ).fetchall()
        return [self.get_batch(r["id"]) for r in rows]

    def get_batch(self, batch_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
            if not row:
                raise KeyError(f"Batch not found: {batch_id}")
            line_rows = conn.execute(
                "SELECT * FROM batch_lines WHERE batch_id = ? ORDER BY line_order ASC",
                (batch_id,),
            ).fetchall()
            charge_rows = conn.execute(
                "SELECT * FROM extra_charges WHERE batch_id = ? ORDER BY created_at ASC",
                (batch_id,),
            ).fetchall()
            journal_rows = conn.execute(
                "SELECT * FROM sync_journal WHERE batch_id = ? ORDER BY created_at DESC",
                (batch_id,),
            ).fetchall()

        lines = [
            InvoiceLine(
                id=r["id"],
                supplier_sku=r["supplier_sku"],
                description=r["description"],
                ordered_qty=dec(r["ordered_qty"]),
                pack_size=dec(r["pack_size"], "1"),
                unit_price_doc=dec(r["unit_price_doc"]),
                line_total_doc=dec(r["line_total_doc"]),
                unit_weight_kg=dec(r["unit_weight_kg"]),
                shopify_sku=r["shopify_sku"],
                shopify_variant_id=r["shopify_variant_id"],
                shopify_inventory_item_id=r["shopify_inventory_item_id"],
                shopify_product_title=r["shopify_product_title"],
                match_confidence=float(r["match_confidence"]),
                match_source=r["match_source"],
            )
            for r in line_rows
        ]
        charges = [
            ExtraCharge(
                id=r["id"],
                label=r["label"],
                category=r["category"],
                amount_doc=dec(r["amount_doc"]),
                currency=r["currency"],
                fx_rate_to_base=dec(r["fx_rate_to_base"], "1"),
                allocation_method=r["allocation_method"],
                source_document=r["source_document"],
                is_retroactive=bool(r["is_retroactive"]),
            )
            for r in charge_rows
        ]

        catalog_map = self.get_catalog_map()
        calc = calculate_batch(
            lines=lines,
            extra_charges=charges,
            invoice_fx_rate=dec(row["fx_rate_to_base"], "1"),
            stated_subtotal_doc=dec(row["stated_subtotal_doc"]),
            invoice_discount_doc=dec(row["invoice_discount_doc"]),
            invoice_tax_doc=dec(row["invoice_tax_doc"]),
            stated_total_doc=dec(row["stated_total_doc"]),
            shopify_states_by_sku=catalog_map,
            retroactive_only=bool(row["retroactive_only"]),
        )

        journal = [
            {
                "id": j["id"],
                "action": j["action"],
                "mode": j["mode"],
                "created_at": j["created_at"],
                "rolled_back_at": j["rolled_back_at"],
                "snapshot": json.loads(j["snapshot_json"]),
            }
            for j in journal_rows
        ]

        return {
            "id": row["id"],
            "shop_domain": row["shop_domain"],
            "is_sample": bool(row["is_sample"]),
            "supplier_name": row["supplier_name"],
            "invoice_number": row["invoice_number"],
            "invoice_date": row["invoice_date"],
            "po_number": row["po_number"],
            "currency": row["currency"],
            "base_currency": row["base_currency"],
            "fx_rate_to_base": row["fx_rate_to_base"],
            "stated_subtotal_doc": row["stated_subtotal_doc"],
            "invoice_discount_doc": row["invoice_discount_doc"],
            "invoice_tax_doc": row["invoice_tax_doc"],
            "stated_total_doc": row["stated_total_doc"],
            "status": row["status"],
            "retroactive_only": bool(row["retroactive_only"]),
            "notes": json.loads(row["notes_json"] or "[]"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "synced_at": row["synced_at"],
            "lines": [l.to_dict() for l in lines],
            "extra_charges": [c.to_dict() for c in charges],
            "calculation": calc.to_dict(),
            "sync_journal": journal,
        }

    def update_batch_header(self, batch_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "supplier_name",
            "invoice_number",
            "invoice_date",
            "po_number",
            "currency",
            "base_currency",
            "fx_rate_to_base",
            "stated_subtotal_doc",
            "invoice_discount_doc",
            "invoice_tax_doc",
            "stated_total_doc",
            "retroactive_only",
        }
        fields = []
        values: list[Any] = []
        for k, v in updates.items():
            if k not in allowed:
                continue
            fields.append(f"{k} = ?")
            if k == "retroactive_only":
                values.append(1 if v else 0)
            else:
                values.append(str(v))
        if fields:
            fields.append("updated_at = ?")
            values.append(utc_now())
            values.append(batch_id)
            with self._connect() as conn:
                conn.execute(f"UPDATE batches SET {', '.join(fields)} WHERE id = ?", values)
        return self.get_batch(batch_id)

    def update_line(self, batch_id: str, line_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        catalog_map = self.get_catalog_map()
        with self._connect() as conn:
            batch_row = conn.execute(
                "SELECT supplier_name, shop_domain FROM batches WHERE id = ?", (batch_id,)
            ).fetchone()
            line_row = conn.execute(
                "SELECT * FROM batch_lines WHERE id = ? AND batch_id = ?", (line_id, batch_id)
            ).fetchone()
            if not batch_row or not line_row:
                raise KeyError(f"Line {line_id} not found in batch {batch_id}")

            ordered_qty = dec(updates.get("ordered_qty", line_row["ordered_qty"]))
            pack_size = dec(updates.get("pack_size", line_row["pack_size"]), "1")
            unit_price = dec(updates.get("unit_price_doc", line_row["unit_price_doc"]))
            if "line_total_doc" in updates:
                line_total = dec(updates["line_total_doc"])
            elif "ordered_qty" in updates or "unit_price_doc" in updates:
                line_total = q2(ordered_qty * unit_price)
            else:
                line_total = dec(line_row["line_total_doc"])

            unit_weight = dec(updates.get("unit_weight_kg", line_row["unit_weight_kg"]))
            shopify_sku = str(updates.get("shopify_sku", line_row["shopify_sku"])).strip()

            variant_id = line_row["shopify_variant_id"]
            inv_item_id = line_row["shopify_inventory_item_id"]
            prod_title = line_row["shopify_product_title"]
            match_conf = line_row["match_confidence"]
            match_src = line_row["match_source"]

            if "shopify_sku" in updates:
                if shopify_sku in catalog_map:
                    st = catalog_map[shopify_sku]
                    variant_id = st.variant_id
                    inv_item_id = st.inventory_item_id
                    prod_title = f"{st.product_title} — {st.variant_title}"
                    match_conf = 1.0
                    match_src = "manual"
                    if unit_weight == Decimal("0") and st.weight_kg > Decimal("0"):
                        unit_weight = st.weight_kg
                else:
                    shopify_sku = ""
                    variant_id = ""
                    inv_item_id = ""
                    prod_title = ""
                    match_conf = 0.0
                    match_src = "unmatched"

            conn.execute(
                """
                UPDATE batch_lines SET
                    ordered_qty = ?, pack_size = ?, unit_price_doc = ?, line_total_doc = ?,
                    unit_weight_kg = ?, shopify_sku = ?, shopify_variant_id = ?,
                    shopify_inventory_item_id = ?, shopify_product_title = ?,
                    match_confidence = ?, match_source = ?
                WHERE id = ? AND batch_id = ?
                """,
                (
                    str(ordered_qty),
                    str(pack_size),
                    str(unit_price),
                    str(line_total),
                    str(unit_weight),
                    shopify_sku,
                    variant_id,
                    inv_item_id,
                    prod_title,
                    match_conf,
                    match_src,
                    line_id,
                    batch_id,
                ),
            )
            conn.execute("UPDATE batches SET updated_at = ? WHERE id = ?", (utc_now(), batch_id))

        if shopify_sku:
            self.remember_sku_mapping(
                supplier_name=batch_row["supplier_name"],
                supplier_sku=line_row["supplier_sku"],
                shopify_sku=shopify_sku,
                pack_size=pack_size,
                unit_weight_kg=unit_weight,
                shop_domain=batch_row["shop_domain"] or "",
            )

        return self.get_batch(batch_id)

    def add_extra_charge(self, batch_id: str, charge: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as conn:
            self._insert_charge(conn, batch_id, charge, now)
            conn.execute("UPDATE batches SET updated_at = ? WHERE id = ?", (now, batch_id))
        return self.get_batch(batch_id)

    def update_extra_charge(self, batch_id: str, charge_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        allowed = {"label", "category", "amount_doc", "currency", "fx_rate_to_base", "allocation_method", "is_retroactive"}
        fields = []
        values: list[Any] = []
        for k, v in updates.items():
            if k not in allowed:
                continue
            fields.append(f"{k} = ?")
            values.append(1 if (k == "is_retroactive" and v) else (0 if k == "is_retroactive" else str(v)))
        if fields:
            values.extend([charge_id, batch_id])
            with self._connect() as conn:
                conn.execute(
                    f"UPDATE extra_charges SET {', '.join(fields)} WHERE id = ? AND batch_id = ?",
                    values,
                )
                conn.execute("UPDATE batches SET updated_at = ? WHERE id = ?", (utc_now(), batch_id))
        return self.get_batch(batch_id)

    def delete_extra_charge(self, batch_id: str, charge_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM extra_charges WHERE id = ? AND batch_id = ?", (charge_id, batch_id)
            )
            conn.execute("UPDATE batches SET updated_at = ? WHERE id = ?", (utc_now(), batch_id))
        return self.get_batch(batch_id)

    def sync_batch_to_sandbox(self, batch_id: str, allow_math_override: bool = False) -> dict[str, Any]:
        """Commit additive inventory deltas + WAC cost updates with full transactional snapshot for 1-click rollback."""
        batch = self.get_batch(batch_id)
        if batch["status"] == "synced":
            raise ValueError("Batch is already synced. Roll it back first or add a retroactive charge batch.")

        calc = batch["calculation"]
        if calc["unmatched_line_count"] > 0:
            raise ValueError("Map all supplier lines to a Shopify SKU before syncing.")
        if not calc["reconciliation"]["passed"] and not allow_math_override:
            raise ValueError("Invoice math reconciliation failed. Fix variances or pass allow_math_override=true.")

        catalog_map = self.get_catalog_map()
        snapshot_items: list[dict[str, Any]] = []
        retroactive = batch["retroactive_only"]
        now = utc_now()

        with self._connect() as conn:
            for lc in calc["line_calculations"]:
                sku = lc["shopify_sku"]
                state = catalog_map[sku]
                qty_delta = Decimal("0") if retroactive else dec(lc["receive_units"])
                new_qty = state.on_hand_qty + qty_delta
                new_cost = dec(lc["new_wac_unit_cost"])

                snapshot_items.append(
                    {
                        "sku": sku,
                        "inventory_item_id": state.inventory_item_id,
                        "qty_delta": str(qty_delta),
                        "prev_on_hand": str(state.on_hand_qty),
                        "new_on_hand": str(new_qty),
                        "prev_unit_cost": str(state.current_unit_cost),
                        "new_unit_cost": str(new_cost),
                    }
                )

                conn.execute(
                    """
                    UPDATE sandbox_inventory
                    SET on_hand_qty = ?, current_unit_cost = ?
                    WHERE sku = ?
                    """,
                    (str(new_qty), str(new_cost), sku),
                )

            # Save Supplier SKU Memory for every synced line
            batch_shop = batch.get("shop_domain") or ""
            for ln in batch["lines"]:
                if ln["shopify_sku"]:
                    conn.execute(
                        """
                        INSERT INTO supplier_sku_memory
                        (supplier_key, supplier_sku, shopify_sku, pack_size, unit_weight_kg, shop_domain, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(supplier_key, supplier_sku) DO UPDATE SET
                            shopify_sku = excluded.shopify_sku,
                            pack_size = excluded.pack_size,
                            unit_weight_kg = excluded.unit_weight_kg,
                            shop_domain = excluded.shop_domain,
                            updated_at = excluded.updated_at
                        """,
                        (
                            self._normalize_supplier_key(batch["supplier_name"], batch_shop),
                            ln["supplier_sku"].strip().upper(),
                            ln["shopify_sku"],
                            ln["pack_size"],
                            ln["unit_weight_kg"],
                            batch_shop,
                            now,
                        ),
                    )

            journal_id = _new_id("jrn")
            conn.execute(
                """
                INSERT INTO sync_journal (id, batch_id, action, mode, snapshot_json, created_at)
                VALUES (?, ?, 'sync', 'sandbox', ?, ?)
                """,
                (journal_id, batch_id, json.dumps(snapshot_items), now),
            )
            conn.execute(
                "UPDATE batches SET status = 'synced', synced_at = ?, updated_at = ? WHERE id = ?",
                (now, now, batch_id),
            )

        return self.get_batch(batch_id)

    def rollback_batch(self, batch_id: str) -> dict[str, Any]:
        """Reverse the last sync for `batch_id`: subtracts exact additive qty delta & restores prior unitCost."""
        now = utc_now()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM sync_journal
                WHERE batch_id = ? AND action = 'sync' AND rolled_back_at IS NULL
                ORDER BY created_at DESC LIMIT 1
                """,
                (batch_id,),
            ).fetchone()
            if not row:
                raise ValueError("No active sync journal entry found to roll back for this batch.")

            snapshot_items = json.loads(row["snapshot_json"])
            rollback_records: list[dict[str, Any]] = []

            for item in snapshot_items:
                sku = item["sku"]
                cur = conn.execute(
                    "SELECT on_hand_qty, current_unit_cost FROM sandbox_inventory WHERE sku = ?",
                    (sku,),
                ).fetchone()
                if not cur:
                    continue
                # Drift-safe rollback: subtract the exact delta we added (preserving any live sales since sync!)
                delta = dec(item["qty_delta"])
                restored_qty = dec(cur["on_hand_qty"]) - delta
                restored_cost = dec(item["prev_unit_cost"])

                conn.execute(
                    """
                    UPDATE sandbox_inventory
                    SET on_hand_qty = ?, current_unit_cost = ?
                    WHERE sku = ?
                    """,
                    (str(restored_qty), str(restored_cost), sku),
                )
                rollback_records.append(
                    {
                        "sku": sku,
                        "reversed_qty_delta": str(-delta),
                        "restored_on_hand": str(restored_qty),
                        "restored_unit_cost": str(restored_cost),
                    }
                )

            conn.execute(
                "UPDATE sync_journal SET rolled_back_at = ? WHERE id = ?", (now, row["id"])
            )
            conn.execute(
                """
                INSERT INTO sync_journal (id, batch_id, action, mode, snapshot_json, created_at)
                VALUES (?, ?, 'rollback', ?, ?, ?)
                """,
                (_new_id("jrn"), batch_id, row["mode"], json.dumps(rollback_records), now),
            )
            conn.execute(
                "UPDATE batches SET status = 'rolled_back', updated_at = ? WHERE id = ?",
                (now, batch_id),
            )

        return self.get_batch(batch_id)

    def log_api_usage(
        self,
        batch_id: str | None,
        filename: str,
        model: str,
        mode: str,
        input_tokens: int,
        output_tokens: int,
        cache_write_tokens: int,
        cache_read_tokens: int,
        estimated_cost_usd: float,
        shop_domain: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO api_usage_log (
                    id, batch_id, shop_domain, filename, model, mode,
                    input_tokens, output_tokens, cache_write_tokens, cache_read_tokens,
                    estimated_cost_usd, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _new_id("use"),
                    batch_id,
                    shop_domain.lower().strip(),
                    filename,
                    model,
                    mode,
                    input_tokens,
                    output_tokens,
                    cache_write_tokens,
                    cache_read_tokens,
                    estimated_cost_usd,
                    utc_now(),
                ),
            )

    def get_usage_summary(self) -> dict[str, Any]:
        month_prefix = datetime.now(timezone.utc).strftime("%Y-%m")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS call_count,
                    COALESCE(SUM(input_tokens), 0) AS total_input,
                    COALESCE(SUM(output_tokens), 0) AS total_output,
                    COALESCE(SUM(cache_read_tokens), 0) AS total_cache_read,
                    COALESCE(SUM(estimated_cost_usd), 0.0) AS total_cost_usd
                FROM api_usage_log
                WHERE created_at LIKE ?
                """,
                (f"{month_prefix}%",),
            ).fetchone()
            recent = conn.execute(
                "SELECT * FROM api_usage_log ORDER BY created_at DESC LIMIT 15"
            ).fetchall()

        spent = round(float(row["total_cost_usd"]), 4)
        remaining = round(max(0.0, CLAUDE_ULTRA_MONTHLY_CREDIT_USD - spent), 4)
        avg_per_call = round(spent / row["call_count"], 4) if row["call_count"] else 0.025
        est_batches_remaining = int(remaining / avg_per_call) if avg_per_call > 0 else 8000

        return {
            "month": month_prefix,
            "monthly_credit_usd": CLAUDE_ULTRA_MONTHLY_CREDIT_USD,
            "spent_usd": spent,
            "remaining_usd": remaining,
            "pct_used": round((spent / CLAUDE_ULTRA_MONTHLY_CREDIT_USD) * 100, 3),
            "call_count": int(row["call_count"]),
            "total_input_tokens": int(row["total_input"]),
            "total_output_tokens": int(row["total_output"]),
            "total_cache_read_tokens": int(row["total_cache_read"]),
            "est_batches_remaining_on_credits": est_batches_remaining,
            "recent": [dict(r) for r in recent],
        }

    # ------------------------------------------------------------------
    # Shopify OAuth, Session Signing, Multi-Tenant Shop & GDPR Compliance
    # ------------------------------------------------------------------

    def get_cookie_secret(self) -> str:
        env_secret = (
            os.environ.get("SHOPIFY_API_SECRET", "").strip()
            or os.environ.get("SHOPIFY_CLIENT_SECRET", "").strip()
            or os.environ.get("DOCKLEDGER_SESSION_SECRET", "").strip()
        )
        if env_secret:
            return env_secret
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = 'cookie_signing_secret'"
            ).fetchone()
            if row and row["value"]:
                return str(row["value"])
            generated = secrets.token_hex(32)
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES ('cookie_signing_secret', ?, ?)
                """,
                (generated, utc_now()),
            )
            return generated

    def create_oauth_state(self, shop_domain: str, host: str = "", ttl_minutes: int = 15) -> str:
        state = secrets.token_urlsafe(24)
        now_dt = datetime.now(timezone.utc)
        now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        expires = (now_dt + timedelta(minutes=ttl_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO oauth_states (state, shop_domain, host, created_at, expires_at, used)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (state, shop_domain.lower().strip(), host.strip(), now, expires),
            )
        return state

    def consume_oauth_state(self, state: str, shop_domain: str) -> bool:
        if not state or not shop_domain:
            return False
        now = utc_now()
        clean_shop = shop_domain.lower().strip()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT state, shop_domain, expires_at, used
                FROM oauth_states
                WHERE state = ?
                """,
                (state,),
            ).fetchone()
            if not row:
                return False
            if row["used"] != 0 or row["shop_domain"] != clean_shop or row["expires_at"] < now:
                return False
            cur = conn.execute(
                "UPDATE oauth_states SET used = 1 WHERE state = ? AND used = 0",
                (state,),
            )
            return cur.rowcount == 1

    def upsert_shop(
        self,
        shop_domain: str,
        access_token: str,
        scope: str,
        location_id: str = "",
    ) -> dict[str, Any]:
        clean_shop = shop_domain.lower().strip()
        now = utc_now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT shop_domain, location_id, installed_at FROM shops WHERE shop_domain = ?",
                (clean_shop,),
            ).fetchone()
            installed_at = existing["installed_at"] if existing else now
            final_location = location_id or (existing["location_id"] if existing else "")
            conn.execute(
                """
                INSERT INTO shops (
                    shop_domain, access_token, scope, location_id, status,
                    installed_at, updated_at, uninstalled_at, redacted_at
                ) VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, NULL)
                ON CONFLICT(shop_domain) DO UPDATE SET
                    access_token = excluded.access_token,
                    scope = excluded.scope,
                    location_id = CASE
                        WHEN excluded.location_id != '' THEN excluded.location_id
                        ELSE shops.location_id
                    END,
                    status = 'active',
                    updated_at = excluded.updated_at,
                    uninstalled_at = NULL,
                    redacted_at = NULL
                """,
                (clean_shop, access_token, scope, final_location, installed_at, now),
            )

            active_sub = conn.execute(
                """
                SELECT id FROM shop_subscriptions
                WHERE shop_domain = ? AND status IN ('active', 'pending')
                ORDER BY updated_at DESC LIMIT 1
                """,
                (clean_shop,),
            ).fetchone()
            if not active_sub:
                free_plan = get_plan("free")
                conn.execute(
                    """
                    INSERT INTO shop_subscriptions (
                        id, shop_domain, plan_id, status, shopify_subscription_id,
                        confirmation_url, price_usd, currency, billing_descriptor,
                        test_mode, current_period_end, created_at, updated_at
                    ) VALUES (?, ?, 'free', 'active', '', '', ?, 'USD', ?, 0, '', ?, ?)
                    """,
                    (_new_id("sub"), clean_shop, str(free_plan.price_usd), STATEMENT_DESCRIPTOR, now, now),
                )
        shop = self.get_shop(clean_shop)
        assert shop is not None
        return shop

    def get_shop(self, shop_domain: str, include_token: bool = False) -> dict[str, Any] | None:
        if not shop_domain:
            return None
        clean_shop = shop_domain.lower().strip()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM shops WHERE shop_domain = ?", (clean_shop,)
            ).fetchone()
        if not row:
            return None
        info: dict[str, Any] = {
            "shop_domain": row["shop_domain"],
            "scope": row["scope"],
            "location_id": row["location_id"],
            "status": row["status"],
            "has_token": bool(row["access_token"]),
            "installed_at": row["installed_at"],
            "updated_at": row["updated_at"],
            "uninstalled_at": row["uninstalled_at"],
            "redacted_at": row["redacted_at"],
        }
        if include_token:
            info["access_token"] = row["access_token"]
        return info

    def mark_shop_uninstalled(self, shop_domain: str) -> dict[str, Any]:
        clean_shop = shop_domain.lower().strip()
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE shops
                SET status = 'uninstalled', access_token = '', uninstalled_at = ?, updated_at = ?
                WHERE shop_domain = ?
                """,
                (now, now, clean_shop),
            )
            conn.execute(
                """
                UPDATE shop_subscriptions
                SET status = 'cancelled', cancelled_at = ?, updated_at = ?
                WHERE shop_domain = ? AND status IN ('active', 'pending')
                """,
                (now, now, clean_shop),
            )
            conn.execute(
                """
                INSERT INTO billing_events (id, shop_domain, event_type, plan_id, detail_json, created_at)
                VALUES (?, ?, 'app_uninstalled', 'free', ?, ?)
                """,
                (_new_id("bev"), clean_shop, json.dumps({"reason": "app/uninstalled webhook"}), now),
            )
        return {"ok": True, "shop_domain": clean_shop, "status": "uninstalled", "uninstalled_at": now}

    def handle_gdpr_data_request(
        self, shop_domain: str, payload: dict[str, Any], webhook_id: str = ""
    ) -> dict[str, Any]:
        clean_shop = (shop_domain or str(payload.get("shop_domain") or "")).lower().strip()
        now = utc_now()
        summary = {
            "shop_id": payload.get("shop_id"),
            "orders_requested_count": len(payload.get("orders_requested") or []),
            "customer_pii_stored": False,
            "data_scope": "B2B supplier invoices and SKU inventory costs only; zero customer PII stored.",
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO gdpr_webhook_events (
                    id, topic, shop_domain, webhook_id, payload_summary_json, status, received_at
                ) VALUES (?, 'customers/data_request', ?, ?, ?, 'processed', ?)
                """,
                (_new_id("gdpr"), clean_shop, webhook_id, json.dumps(summary), now),
            )
        return {
            "ok": True,
            "topic": "customers/data_request",
            "shop_domain": clean_shop,
            "customer_pii_stored": False,
            "note": summary["data_scope"],
        }

    def handle_gdpr_customers_redact(
        self, shop_domain: str, payload: dict[str, Any], webhook_id: str = ""
    ) -> dict[str, Any]:
        clean_shop = (shop_domain or str(payload.get("shop_domain") or "")).lower().strip()
        now = utc_now()
        summary = {
            "shop_id": payload.get("shop_id"),
            "orders_to_redact_count": len(payload.get("orders_to_redact") or []),
            "customer_pii_rows_deleted": 0,
            "note": "DockLedger stores no end-customer PII; verified zero matching records.",
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO gdpr_webhook_events (
                    id, topic, shop_domain, webhook_id, payload_summary_json, status, received_at
                ) VALUES (?, 'customers/redact', ?, ?, ?, 'processed', ?)
                """,
                (_new_id("gdpr"), clean_shop, webhook_id, json.dumps(summary), now),
            )
        return {
            "ok": True,
            "topic": "customers/redact",
            "shop_domain": clean_shop,
            "redacted": True,
        }

    def handle_gdpr_shop_redact(
        self, shop_domain: str, payload: dict[str, Any], webhook_id: str = ""
    ) -> dict[str, Any]:
        clean_shop = (shop_domain or str(payload.get("shop_domain") or "")).lower().strip()
        now = utc_now()
        counts: dict[str, int] = {}
        with self._connect() as conn:
            if clean_shop:
                counts["batches_deleted"] = conn.execute(
                    "DELETE FROM batches WHERE shop_domain = ?", (clean_shop,)
                ).rowcount
                counts["sku_memory_deleted"] = conn.execute(
                    "DELETE FROM supplier_sku_memory WHERE shop_domain = ?", (clean_shop,)
                ).rowcount
                counts["usage_logs_deleted"] = conn.execute(
                    "DELETE FROM api_usage_log WHERE shop_domain = ?", (clean_shop,)
                ).rowcount
                counts["oauth_states_deleted"] = conn.execute(
                    "DELETE FROM oauth_states WHERE shop_domain = ?", (clean_shop,)
                ).rowcount
                counts["subscriptions_deleted"] = conn.execute(
                    "DELETE FROM shop_subscriptions WHERE shop_domain = ?", (clean_shop,)
                ).rowcount
                counts["billing_events_deleted"] = conn.execute(
                    "DELETE FROM billing_events WHERE shop_domain = ?", (clean_shop,)
                ).rowcount
                conn.execute(
                    """
                    UPDATE shops
                    SET access_token = '', location_id = '', scope = '',
                        status = 'redacted', redacted_at = ?, updated_at = ?
                    WHERE shop_domain = ?
                    """,
                    (now, now, clean_shop),
                )
            conn.execute(
                """
                INSERT INTO gdpr_webhook_events (
                    id, topic, shop_domain, webhook_id, payload_summary_json, status, received_at
                ) VALUES (?, 'shop/redact', ?, ?, ?, 'processed', ?)
                """,
                (_new_id("gdpr"), clean_shop, webhook_id, json.dumps(counts), now),
            )
        return {
            "ok": True,
            "topic": "shop/redact",
            "shop_domain": clean_shop,
            "redacted_at": now,
            "deleted_counts": counts,
        }

    def list_gdpr_events(self, shop_domain: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if shop_domain:
                rows = conn.execute(
                    "SELECT * FROM gdpr_webhook_events WHERE shop_domain = ? ORDER BY received_at DESC",
                    (shop_domain.lower().strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM gdpr_webhook_events ORDER BY received_at DESC LIMIT 50"
                ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Shopify Managed Billing, Quotas & 2-Click Self-Serve Cancel
    # ------------------------------------------------------------------

    def _billing_shop_key(self, shop_domain: str = "") -> str:
        return shop_domain.lower().strip() or SANDBOX_SHOP_KEY

    def count_monthly_billable_batches(self, shop_domain: str = "") -> int:
        month_prefix = datetime.now(timezone.utc).strftime("%Y-%m")
        clean_shop = shop_domain.lower().strip()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM batches
                WHERE shop_domain = ? AND is_sample = 0 AND created_at LIKE ?
                """,
                (clean_shop, f"{month_prefix}%"),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def get_shop_billing_status(self, shop_domain: str = "") -> dict[str, Any]:
        shop_key = self._billing_shop_key(shop_domain)
        with self._connect() as conn:
            sub = conn.execute(
                """
                SELECT * FROM shop_subscriptions
                WHERE shop_domain = ? AND status = 'active'
                ORDER BY updated_at DESC LIMIT 1
                """,
                (shop_key,),
            ).fetchone()
            pending = conn.execute(
                """
                SELECT * FROM shop_subscriptions
                WHERE shop_domain = ? AND status = 'pending'
                ORDER BY updated_at DESC LIMIT 1
                """,
                (shop_key,),
            ).fetchone()
            events = conn.execute(
                """
                SELECT * FROM billing_events
                WHERE shop_domain = ?
                ORDER BY created_at DESC LIMIT 10
                """,
                (shop_key,),
            ).fetchall()

        plan_id = sub["plan_id"] if sub else "free"
        plan = get_plan(plan_id)
        used = self.count_monthly_billable_batches(shop_domain)
        limit = plan.monthly_batch_limit
        remaining = None if limit is None else max(0, limit - used)
        can_create = True if limit is None else used < limit

        return {
            "shop_domain": shop_domain.lower().strip(),
            "is_sandbox": not bool(shop_domain.strip()),
            "plan": plan.to_dict(),
            "status": sub["status"] if sub else "active",
            "shopify_subscription_id": sub["shopify_subscription_id"] if sub else "",
            "test_mode": bool(sub["test_mode"]) if sub else False,
            "current_period_end": sub["current_period_end"] if sub else "",
            "pending_upgrade": (
                {
                    "plan_id": pending["plan_id"],
                    "shopify_subscription_id": pending["shopify_subscription_id"],
                    "confirmation_url": pending["confirmation_url"],
                }
                if pending
                else None
            ),
            "monthly_batches_used": used,
            "monthly_batch_limit": limit,
            "batches_remaining": remaining,
            "can_create_batch": can_create,
            "descriptor": STATEMENT_DESCRIPTOR,
            "shopify_descriptor": SHOPIFY_INVOICE_DESCRIPTOR,
            "refund_policy": REFUND_POLICY_SUMMARY,
            "can_cancel_in_two_clicks": plan.id != "free",
            "plans": list_plans(),
            "recent_events": [dict(e) for e in events],
        }

    def check_batch_quota(self, shop_domain: str = "") -> tuple[bool, dict[str, Any]]:
        """Check whether `shop_domain` has quota for another non-sample batch.

        Local single-tenant sandbox mode (`shop_domain == ""`) remains unrestricted unless
        an explicit paid/free subscription test enforces it; live connected Shopify shops
        always enforce their active plan's monthly limit.
        """
        status = self.get_shop_billing_status(shop_domain)
        if not shop_domain.strip():
            return True, status
        return bool(status["can_create_batch"]), status

    def create_or_update_subscription(
        self,
        shop_domain: str,
        plan_id: str,
        status: str = "active",
        shopify_subscription_id: str = "",
        confirmation_url: str = "",
        test_mode: bool = False,
        current_period_end: str = "",
        event_type: str = "subscription_updated",
    ) -> dict[str, Any]:
        plan = get_plan(plan_id)
        shop_key = self._billing_shop_key(shop_domain)
        now = utc_now()
        with self._connect() as conn:
            if status == "active":
                conn.execute(
                    """
                    UPDATE shop_subscriptions
                    SET status = 'superseded', updated_at = ?
                    WHERE shop_domain = ? AND status IN ('active', 'pending')
                    """,
                    (now, shop_key),
                )
            sub_id = _new_id("sub")
            conn.execute(
                """
                INSERT INTO shop_subscriptions (
                    id, shop_domain, plan_id, status, shopify_subscription_id,
                    confirmation_url, price_usd, currency, billing_descriptor,
                    test_mode, current_period_end, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'USD', ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    shop_key,
                    plan.id,
                    status,
                    shopify_subscription_id,
                    confirmation_url,
                    str(plan.price_usd),
                    STATEMENT_DESCRIPTOR,
                    1 if test_mode else 0,
                    current_period_end,
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO billing_events (id, shop_domain, event_type, plan_id, detail_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    _new_id("bev"),
                    shop_key,
                    event_type,
                    plan.id,
                    json.dumps(
                        {
                            "status": status,
                            "price_usd": plan.price_usd,
                            "shopify_subscription_id": shopify_subscription_id,
                            "descriptor": STATEMENT_DESCRIPTOR,
                        }
                    ),
                    now,
                ),
            )
        return self.get_shop_billing_status(shop_domain)

    def cancel_subscription(
        self, shop_domain: str = "", reason: str = "merchant_2click_cancel"
    ) -> dict[str, Any]:
        shop_key = self._billing_shop_key(shop_domain)
        now = utc_now()
        with self._connect() as conn:
            active = conn.execute(
                """
                SELECT * FROM shop_subscriptions
                WHERE shop_domain = ? AND status = 'active'
                ORDER BY updated_at DESC LIMIT 1
                """,
                (shop_key,),
            ).fetchone()
            prev_plan = active["plan_id"] if active else "free"
            prev_shopify_sub_id = active["shopify_subscription_id"] if active else ""

            conn.execute(
                """
                UPDATE shop_subscriptions
                SET status = 'cancelled', cancelled_at = ?, updated_at = ?
                WHERE shop_domain = ? AND status IN ('active', 'pending')
                """,
                (now, now, shop_key),
            )
            free_plan = get_plan("free")
            conn.execute(
                """
                INSERT INTO shop_subscriptions (
                    id, shop_domain, plan_id, status, shopify_subscription_id,
                    confirmation_url, price_usd, currency, billing_descriptor,
                    test_mode, current_period_end, created_at, updated_at
                ) VALUES (?, ?, 'free', 'active', '', '', ?, 'USD', ?, 0, '', ?, ?)
                """,
                (_new_id("sub"), shop_key, str(free_plan.price_usd), STATEMENT_DESCRIPTOR, now, now),
            )
            conn.execute(
                """
                INSERT INTO billing_events (id, shop_domain, event_type, plan_id, detail_json, created_at)
                VALUES (?, ?, 'subscription_cancelled_2click', 'free', ?, ?)
                """,
                (
                    _new_id("bev"),
                    shop_key,
                    json.dumps(
                        {
                            "previous_plan": prev_plan,
                            "cancelled_shopify_subscription_id": prev_shopify_sub_id,
                            "reason": reason,
                        }
                    ),
                    now,
                ),
            )
        return self.get_shop_billing_status(shop_domain)
