"""Curated, anti-AI-slop SSR HTML pages for DockLedger (Shopify + Mercury craft).

Pages:
- `/`            Marketing homepage + embedded Free Landed Cost PDF Calculator
- `/calculator`  Dedicated Free Landed Cost PDF Calculator
- `/vs-stocky`   Honest comparison table (rendered via geo_kit.py) + math proof
- `/billing`     Shopify Managed Billing tiers ($0/$29/$79/$199) + 2-click self-serve cancel
- `/privacy`     Shopify App Store GDPR & Privacy Policy
- `/terms`       Terms of Service, Clear Descriptor & 14-Day Refund Policy
"""

from __future__ import annotations

import html
import json
from typing import Any

from .billing import REFUND_POLICY_SUMMARY, SHOPIFY_INVOICE_DESCRIPTOR, STATEMENT_DESCRIPTOR, list_plans
from .seo import DOCKLEDGER_FAQS, render_head_json_ld, render_vs_stocky_table_html

SHARED_CSS = """
:root {
  --bg: #f8fafc;
  --bg-muted: #f1f5f9;
  --surface: #ffffff;
  --border: #dfe3e8;
  --border-strong: #c4cdd5;
  --ink: #0f172a;
  --muted: #475569;
  --brand: #0f766e;
  --brand-hover: #0d5e58;
  --brand-soft: #e6f4f1;
  --ok: #15803d;
  --ok-bg: #ecfdf3;
  --warn: #b45309;
  --warn-bg: #fffbeb;
  --danger: #b91c1c;
  --danger-bg: #fef2f2;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: var(--sans);
  background: var(--bg);
  color: var(--ink);
  font-size: 15px;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--brand); text-decoration: none; }
a:hover { text-decoration: underline; }
.num { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.right { text-align: right; }

.topbar {
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  position: sticky;
  top: 0;
  z-index: 30;
}
.topbar-inner {
  max-width: 1180px;
  margin: 0 auto;
  padding: 13px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-weight: 700;
  font-size: 16px;
  color: var(--ink);
  text-decoration: none;
  letter-spacing: -0.01em;
}
.brand:hover { text-decoration: none; }
.brand-mark {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  background: var(--brand);
  color: #fff;
  display: grid;
  place-items: center;
  font-weight: 800;
  font-size: 13px;
}
.nav-links {
  display: flex;
  align-items: center;
  gap: 18px;
  flex-wrap: wrap;
  font-size: 14px;
}
.nav-links a {
  color: var(--muted);
  font-weight: 500;
}
.nav-links a:hover, .nav-links a.active {
  color: var(--ink);
  text-decoration: none;
}
.nav-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.btn, button {
  font-family: var(--sans);
  font-size: 13.5px;
  font-weight: 600;
  border-radius: 6px;
  padding: 8px 14px;
  border: 1px solid var(--border-strong);
  background: var(--surface);
  color: var(--ink);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  text-decoration: none;
}
.btn:hover, button:hover { background: var(--bg-muted); text-decoration: none; }
.btn-primary {
  background: var(--brand);
  border-color: var(--brand);
  color: #fff;
}
.btn-primary:hover { background: var(--brand-hover); color: #fff; }
.btn-danger {
  background: #fff;
  border-color: #fca5a5;
  color: var(--danger);
}
.btn-danger:hover { background: var(--danger-bg); }
button:disabled { opacity: 0.48; cursor: not-allowed; }

.container {
  max-width: 1180px;
  margin: 0 auto;
  padding: 32px 20px 64px;
}
.hero {
  padding: 20px 0 28px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 32px;
}
.eyebrow {
  display: inline-block;
  font-family: var(--mono);
  font-size: 12px;
  font-weight: 600;
  color: var(--brand);
  background: var(--brand-soft);
  border: 1px solid #99f6e4;
  padding: 3px 10px;
  border-radius: 999px;
  margin-bottom: 14px;
}
h1 {
  margin: 0 0 14px;
  font-size: clamp(28px, 4vw, 40px);
  line-height: 1.15;
  letter-spacing: -0.025em;
  color: var(--ink);
  max-width: 840px;
}
.lead {
  font-size: 17px;
  color: var(--muted);
  max-width: 820px;
  margin: 0 0 22px;
}
h2 {
  font-size: 23px;
  letter-spacing: -0.02em;
  margin: 0 0 12px;
}
h3 {
  font-size: 16px;
  margin: 0 0 8px;
}

.metric-strip {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  margin-top: 22px;
}
@media (max-width: 820px) {
  .metric-strip { grid-template-columns: repeat(2, 1fr); }
}
.metric {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
}
.metric-val {
  font-family: var(--mono);
  font-size: 20px;
  font-weight: 700;
  color: var(--ink);
}
.metric-lbl {
  font-size: 12.5px;
  color: var(--muted);
  margin-top: 4px;
}

.install-bar {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  align-items: center;
  margin-top: 18px;
}
.shop-input {
  font-family: var(--mono);
  font-size: 13.5px;
  padding: 8px 12px;
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  width: 265px;
  background: var(--surface);
  color: var(--ink);
}

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
}
.card + .card { margin-top: 16px; }
.card-head {
  padding: 12px 16px;
  border-bottom: 1px solid var(--border);
  background: var(--bg);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.card-title { font-weight: 700; font-size: 14px; }
.card-body { padding: 18px; }

.section { margin-top: 46px; }
.section-sub { color: var(--muted); margin: 0 0 18px; max-width: 760px; }

.grid-3 {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}
.grid-4 {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 14px;
}
@media (max-width: 960px) {
  .grid-4 { grid-template-columns: repeat(2, 1fr); }
  .grid-3 { grid-template-columns: 1fr; }
}
@media (max-width: 600px) {
  .grid-4 { grid-template-columns: 1fr; }
}

.badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
}
.badge-ok { background: var(--ok-bg); color: var(--ok); border: 1px solid #bbf7d0; }
.badge-warn { background: var(--warn-bg); color: var(--warn); border: 1px solid #fde68a; }
.badge-danger { background: var(--danger-bg); color: var(--danger); border: 1px solid #fecaca; }
.badge-brand { background: var(--brand-soft); color: var(--brand); border: 1px solid #99f6e4; }
.badge-muted { background: var(--bg-muted); color: var(--muted); border: 1px solid var(--border); }

.table-wrap { overflow-x: auto; }
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13.5px;
}
th {
  text-align: left;
  padding: 10px 12px;
  background: var(--bg);
  border-bottom: 1px solid var(--border);
  font-size: 11.5px;
  text-transform: uppercase;
  letter-spacing: 0.03em;
  color: var(--muted);
  white-space: nowrap;
}
td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
tr:last-child td { border-bottom: none; }

input[type="text"], input[type="number"], select {
  font-family: var(--sans);
  font-size: 13px;
  padding: 6px 8px;
  border: 1px solid var(--border-strong);
  border-radius: 5px;
  background: #fff;
  color: var(--ink);
}
input.num-in { width: 82px; font-family: var(--mono); text-align: right; }

.alert {
  border-radius: 8px;
  padding: 11px 14px;
  margin-bottom: 14px;
  font-size: 13.5px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.alert-ok { background: var(--ok-bg); border: 1px solid #bbf7d0; color: #14532d; }
.alert-danger { background: var(--danger-bg); border: 1px solid #fecaca; color: #7f1d1d; }
.alert-warn { background: var(--warn-bg); border: 1px solid #fde68a; color: #78350f; }

.plan-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 18px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 14px;
}
.plan-card.highlight {
  border-color: var(--brand);
  box-shadow: 0 0 0 1px var(--brand);
}
.plan-price {
  font-family: var(--mono);
  font-size: 28px;
  font-weight: 700;
  margin: 6px 0 4px;
}
.plan-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  color: var(--muted);
}
.plan-list li { margin-bottom: 6px; }

.trust-box {
  background: var(--surface);
  border: 1px solid var(--border);
  border-left: 4px solid var(--brand);
  border-radius: 8px;
  padding: 16px 18px;
  margin-top: 18px;
  font-size: 13.5px;
}

.faq-item {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 15px 18px;
}
.faq-item + .faq-item { margin-top: 10px; }
.faq-q { font-weight: 700; margin-bottom: 5px; }
.faq-a { color: var(--muted); font-size: 14px; margin: 0; }

.footer {
  border-top: 1px solid var(--border);
  background: var(--surface);
  padding: 26px 20px;
  font-size: 13px;
  color: var(--muted);
}
.footer-inner {
  max-width: 1180px;
  margin: 0 auto;
  display: flex;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.muted { color: var(--muted); font-size: 13px; }
"""


def _esc(val: Any) -> str:
    return html.escape(str(val or ""))


def _layout(
    title: str,
    description: str,
    base_url: str,
    active_nav: str,
    body_html: str,
    extra_head: str = "",
) -> str:
    nav_items = [
        ("/", "Overview", "home"),
        ("/calculator", "Free PDF Calculator", "calculator"),
        ("/vs-stocky", "vs Stocky", "vs-stocky"),
        ("/billing", "Pricing & Billing", "billing"),
        ("/app", "Workbench", "app"),
    ]
    links_html = "".join(
        f'<a href="{href}" class="{"active" if active_nav == key else ""}">{_esc(label)}</a>'
        for href, label, key in nav_items
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}" />
  <link rel="canonical" href="{_esc(base_url.rstrip('/'))}{'/' if active_nav == 'home' else '/' + active_nav if active_nav != 'app' else '/app'}" />
  {extra_head}
  <style>{SHARED_CSS}</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a href="/" class="brand">
        <span class="brand-mark">DL</span>
        <span>DockLedger</span>
      </a>
      <nav class="nav-links" aria-label="Primary">{links_html}</nav>
      <div class="nav-actions">
        <a class="btn" href="/calculator">Try Free Calculator</a>
        <a class="btn btn-primary" href="/app">Open Workbench</a>
      </div>
    </div>
  </header>

  <main class="container">
    {body_html}
  </main>

  <footer class="footer">
    <div class="footer-inner">
      <div>
        <strong>DockLedger</strong> · Deterministic Supplier Invoice OCR &amp; Landed Cost Sync for Shopify.
        <div class="muted" style="margin-top:4px">
          Statement descriptor: <span class="num">{_esc(SHOPIFY_INVOICE_DESCRIPTOR)}</span> · {_esc(REFUND_POLICY_SUMMARY)}
        </div>
      </div>
      <div style="display:flex;gap:16px;flex-wrap:wrap;align-items:center">
        <a href="/calculator">Calculator</a>
        <a href="/vs-stocky">DockLedger vs Stocky</a>
        <a href="/billing">Billing</a>
        <a href="/privacy">Privacy</a>
        <a href="/terms">Terms</a>
        <a href="/llms.txt">llms.txt</a>
        <a href="/sitemap.xml">sitemap.xml</a>
      </div>
    </div>
  </footer>
</body>
</html>
"""


def _render_calculator_widget(claude_configured: bool) -> str:
    ocr_status = (
        "Claude PDF OCR Live"
        if claude_configured
        else "Deterministic CSV + Sample Mode (set ANTHROPIC_API_KEY for live PDF OCR)"
    )
    badge_cls = "badge-ok" if claude_configured else "badge-brand"
    return f"""
<section id="calculator" class="card" aria-labelledby="calc-heading">
  <div class="card-head">
    <div>
      <span id="calc-heading" class="card-title">Free Landed Cost PDF &amp; Multi-Currency Calculator</span>
      <span class="muted" style="margin-left:8px">No signup · Exact-penny Hamilton allocation · Instant WAC + Audit CSV</span>
    </div>
    <span class="badge {badge_cls}">{_esc(ocr_status)}</span>
  </div>
  <div class="card-body">
    <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;justify-content:space-between;margin-bottom:14px">
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <button type="button" class="btn-primary" id="calcSampleBtn" onclick="dlCalcLoadSample()">Load 3-Doc Sample Packet</button>
        <input type="file" id="calcFileInput" accept=".pdf,.png,.jpg,.jpeg,.webp,.csv,.txt" style="display:none" />
        <button type="button" onclick="document.getElementById('calcFileInput').click()">Upload Invoice PDF / CSV</button>
        <button type="button" onclick="dlCalcAddLine()">+ Add SKU Row</button>
        <button type="button" onclick="dlCalcAddCharge()">+ Add Freight / Duty Bill</button>
      </div>
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <label style="font-size:13px;display:flex;align-items:center;gap:6px;cursor:pointer">
          <input type="checkbox" id="calcRetro" onchange="dlCalcCompute()" />
          Retroactive Cost-Only
        </label>
        <button type="button" onclick="dlCalcDownloadCsv()" id="calcCsvBtn">Download Audit CSV</button>
        <button type="button" onclick="dlCalcSaveToWorkbench()" id="calcSaveBtn">Save to Workbench</button>
      </div>
    </div>

    <div id="calcStatusBanner" class="alert alert-ok" style="margin-bottom:14px">
      <div><strong>Ready.</strong> Edit any SKU line, carton pack size, or freight/duty amount below — or load the 3-document Shenzhen + Flexport EUR + US Customs sample packet.</div>
      <span class="badge badge-ok num">$0.01 Guard</span>
    </div>

    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px">
      <div>
        <div class="muted" style="font-size:11.5px;margin-bottom:3px">Supplier Name</div>
        <input type="text" id="calcSupplier" value="Shenzhen Apex Appliances Co., Ltd." style="width:100%" />
      </div>
      <div>
        <div class="muted" style="font-size:11.5px;margin-bottom:3px">Invoice #</div>
        <input type="text" id="calcInvNo" value="APX-2026-8841" style="width:100%" />
      </div>
      <div>
        <div class="muted" style="font-size:11.5px;margin-bottom:3px">Invoice Currency &amp; FX → Base</div>
        <div style="display:flex;gap:6px">
          <input type="text" id="calcInvCcy" value="USD" style="width:64px" />
          <input type="number" id="calcInvFx" step="0.0001" value="1" class="num-in" style="width:90px" />
        </div>
      </div>
      <div>
        <div class="muted" style="font-size:11.5px;margin-bottom:3px">Invoice Discount (Doc CCY)</div>
        <input type="number" id="calcDiscount" step="0.01" value="220.00" class="num-in" style="width:100%" />
      </div>
    </div>

    <h3 style="margin:12px 0 8px;font-size:13.5px;text-transform:uppercase;letter-spacing:0.03em;color:var(--muted)">1. Merchandise Lines</h3>
    <div class="table-wrap" style="border:1px solid var(--border);border-radius:6px;margin-bottom:14px">
      <table>
        <thead>
          <tr>
            <th>SKU</th>
            <th>Description</th>
            <th class="right">Ord Qty</th>
            <th class="right">Pack</th>
            <th class="right">Price/Pack</th>
            <th class="right">Wt (kg)</th>
            <th class="right">Prior Qty</th>
            <th class="right">Prior Cost</th>
            <th class="right">Retail</th>
            <th></th>
          </tr>
        </thead>
        <tbody id="calcLinesBody"></tbody>
      </table>
    </div>

    <h3 style="margin:12px 0 8px;font-size:13.5px;text-transform:uppercase;letter-spacing:0.03em;color:var(--muted)">2. Freight, Customs Duty &amp; Brokerage Bills</h3>
    <div class="table-wrap" style="border:1px solid var(--border);border-radius:6px;margin-bottom:14px">
      <table>
        <thead>
          <tr>
            <th>Bill Description</th>
            <th>Type</th>
            <th class="right">Amount</th>
            <th>CCY</th>
            <th class="right">FX → Base</th>
            <th>Allocation Method</th>
            <th></th>
          </tr>
        </thead>
        <tbody id="calcChargesBody"></tbody>
      </table>
    </div>

    <div style="display:flex;justify-content:flex-end;margin-bottom:16px">
      <button type="button" class="btn-primary" onclick="dlCalcCompute()">Calculate Exact Landed Cost</button>
    </div>

    <div id="calcOutputWrap"></div>
  </div>
</section>

<script>
(function() {{
  const state = {{
    lines: [
      {{ supplier_sku: "KETTLE-MATTE-BLK", description: "Pour-Over Electric Kettle 0.9L (6 pcs/ctn)", ordered_qty: "20", pack_size: "6", unit_price_doc: "135.00", unit_weight_kg: "1.350", current_on_hand: "42", current_unit_cost: "24.80", retail_price: "89.00" }},
      {{ supplier_sku: "GRINDER-BURR-64", description: "Flat-Burr Coffee Grinder 64mm (2 pcs/ctn)", ordered_qty: "30", pack_size: "2", unit_price_doc: "144.00", unit_weight_kg: "3.800", current_on_hand: "18", current_unit_cost: "78.50", retail_price: "249.00" }},
      {{ supplier_sku: "SCALE-FLOW-PRO", description: "Smart Espresso Scale (12 pcs/ctn)", ordered_qty: "20", pack_size: "12", unit_price_doc: "148.00", unit_weight_kg: "0.420", current_on_hand: "65", current_unit_cost: "14.20", retail_price: "59.00" }}
    ],
    extra_charges: [
      {{ label: "Ocean LCL Freight (Flexport EUR)", category: "freight", amount_doc: "840.00", currency: "EUR", fx_rate_to_base: "1.09", allocation_method: "weight" }},
      {{ label: "US Customs Duty & Brokerage", category: "duty", amount_doc: "645.60", currency: "USD", fx_rate_to_base: "1", allocation_method: "value" }}
    ],
    lastResult: null
  }};

  function esc(v) {{
    return String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }}

  function fmt(v, ccy = "USD") {{
    const sym = ccy === "EUR" ? "€" : ccy === "GBP" ? "£" : "$";
    return sym + Number(v || 0).toLocaleString("en-US", {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
  }}

  function renderInputs() {{
    document.getElementById("calcLinesBody").innerHTML = state.lines.map((ln, idx) => `
      <tr>
        <td><input type="text" value="${{esc(ln.supplier_sku)}}" style="width:130px" onchange="window._dlLine(${{idx}}, 'supplier_sku', this.value)" /></td>
        <td><input type="text" value="${{esc(ln.description)}}" style="width:185px" onchange="window._dlLine(${{idx}}, 'description', this.value)" /></td>
        <td class="right"><input type="number" step="1" class="num-in" value="${{esc(ln.ordered_qty)}}" onchange="window._dlLine(${{idx}}, 'ordered_qty', this.value)" /></td>
        <td class="right"><input type="number" step="1" class="num-in" style="width:62px" value="${{esc(ln.pack_size)}}" onchange="window._dlLine(${{idx}}, 'pack_size', this.value)" /></td>
        <td class="right"><input type="number" step="0.01" class="num-in" value="${{esc(ln.unit_price_doc)}}" onchange="window._dlLine(${{idx}}, 'unit_price_doc', this.value)" /></td>
        <td class="right"><input type="number" step="0.001" class="num-in" style="width:72px" value="${{esc(ln.unit_weight_kg)}}" onchange="window._dlLine(${{idx}}, 'unit_weight_kg', this.value)" /></td>
        <td class="right"><input type="number" step="1" class="num-in" style="width:66px" value="${{esc(ln.current_on_hand ?? '0')}}" onchange="window._dlLine(${{idx}}, 'current_on_hand', this.value)" /></td>
        <td class="right"><input type="number" step="0.01" class="num-in" value="${{esc(ln.current_unit_cost ?? '0')}}" onchange="window._dlLine(${{idx}}, 'current_unit_cost', this.value)" /></td>
        <td class="right"><input type="number" step="0.01" class="num-in" value="${{esc(ln.retail_price ?? '0')}}" onchange="window._dlLine(${{idx}}, 'retail_price', this.value)" /></td>
        <td class="right"><button type="button" style="padding:3px 8px;font-size:12px" onclick="window._dlDelLine(${{idx}})">×</button></td>
      </tr>
    `).join("");

    document.getElementById("calcChargesBody").innerHTML = state.extra_charges.length
      ? state.extra_charges.map((c, idx) => `
        <tr>
          <td><input type="text" value="${{esc(c.label)}}" style="width:230px" onchange="window._dlCharge(${{idx}}, 'label', this.value)" /></td>
          <td>
            <select onchange="window._dlCharge(${{idx}}, 'category', this.value)">
              ${{["freight", "duty", "brokerage", "insurance", "handling"].map(k => `<option value="${{k}}" ${{c.category === k ? "selected" : ""}}>${{k}}</option>`).join("")}}
            </select>
          </td>
          <td class="right"><input type="number" step="0.01" class="num-in" value="${{esc(c.amount_doc)}}" onchange="window._dlCharge(${{idx}}, 'amount_doc', this.value)" /></td>
          <td><input type="text" value="${{esc(c.currency)}}" style="width:60px" onchange="window._dlCharge(${{idx}}, 'currency', this.value)" /></td>
          <td class="right"><input type="number" step="0.0001" class="num-in" value="${{esc(c.fx_rate_to_base)}}" onchange="window._dlCharge(${{idx}}, 'fx_rate_to_base', this.value)" /></td>
          <td>
            <select onchange="window._dlCharge(${{idx}}, 'allocation_method', this.value)">
              ${{["value", "weight", "quantity", "equal"].map(m => `<option value="${{m}}" ${{c.allocation_method === m ? "selected" : ""}}>By ${{m[0].toUpperCase() + m.slice(1)}}</option>`).join("")}}
            </select>
          </td>
          <td class="right"><button type="button" style="padding:3px 8px;font-size:12px" onclick="window._dlDelCharge(${{idx}})">×</button></td>
        </tr>
      `).join("")
      : `<tr><td colspan="7" class="muted">No freight/duty bills added yet. Click "+ Add Freight / Duty Bill".</td></tr>`;
  }}

  function setStatus(msg, ok = true) {{
    const el = document.getElementById("calcStatusBanner");
    el.className = "alert " + (ok ? "alert-ok" : "alert-danger");
    el.innerHTML = `<div>${{msg}}</div><span class="badge ${{ok ? "badge-ok" : "badge-danger"}} num">${{ok ? "Verified to $0.00" : "Check Inputs"}}</span>`;
  }}

  function renderResult(res) {{
    state.lastResult = res;
    const calc = res.calculation;
    const recon = calc.reconciliation;
    setStatus(
      recon.passed
        ? `<strong>Math Verified ($0.00 variance).</strong> Allocated ${{fmt(calc.total_extra_charges_base)}} in freight/duty across ${{calc.line_calculations.length}} SKUs (${{calc.total_receive_units}} sellable units) for a grand landed total of <strong>${{fmt(calc.grand_total_landed_base)}}</strong>.`
        : `<strong>Variance detected:</strong> ${{esc((recon.warnings || []).join(" "))}}`,
      recon.passed
    );

    const rows = calc.line_calculations.map(lc => `
      <tr>
        <td><strong class="num">${{esc(lc.shopify_sku)}}</strong><div class="muted" style="font-size:12px">${{esc(lc.description)}}</div></td>
        <td class="right num">${{esc(lc.receive_units)}}</td>
        <td class="right num">${{fmt(lc.unit_merchandise_base)}}</td>
        <td class="right num" style="color:var(--warn)">+${{fmt(lc.allocated_charges_base)}}</td>
        <td class="right num"><strong>${{fmt(lc.unit_landed_base)}}</strong></td>
        <td class="right num">${{fmt(lc.current_unit_cost)}} → <strong>${{fmt(lc.new_wac_unit_cost)}}</strong></td>
        <td class="right num">${{lc.new_margin_pct !== null ? esc(lc.new_margin_pct) + "%" : "—"}}</td>
      </tr>
    `).join("");

    document.getElementById("calcOutputWrap").innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:12px">
        <div class="metric"><div class="metric-val">${{fmt(calc.total_merchandise_base)}}</div><div class="metric-lbl">Merchandise (Net)</div></div>
        <div class="metric"><div class="metric-val" style="color:var(--warn)">+${{fmt(calc.total_extra_charges_base)}}</div><div class="metric-lbl">Freight, Duty &amp; Fees</div></div>
        <div class="metric"><div class="metric-val" style="color:var(--brand)">${{fmt(calc.grand_total_landed_base)}}</div><div class="metric-lbl">Total Landed Cost</div></div>
        <div class="metric"><div class="metric-val">${{esc(calc.total_receive_units)}}</div><div class="metric-lbl">Sellable Units</div></div>
      </div>
      <div class="table-wrap" style="border:1px solid var(--border);border-radius:6px">
        <table>
          <thead>
            <tr>
              <th>SKU &amp; Item</th>
              <th class="right">Units</th>
              <th class="right">Unit Merch</th>
              <th class="right">Allocated Fees</th>
              <th class="right">Unit Landed</th>
              <th class="right">WAC Change</th>
              <th class="right">New Margin</th>
            </tr>
          </thead>
          <tbody>${{rows}}</tbody>
        </table>
      </div>
    `;
  }}

  window._dlLine = (idx, field, val) => {{ state.lines[idx][field] = val; }};
  window._dlDelLine = (idx) => {{ state.lines.splice(idx, 1); renderInputs(); }};
  window._dlCharge = (idx, field, val) => {{ state.extra_charges[idx][field] = val; }};
  window._dlDelCharge = (idx) => {{ state.extra_charges.splice(idx, 1); renderInputs(); }};

  window.dlCalcAddLine = () => {{
    state.lines.push({{
      supplier_sku: "NEW-SKU-" + (state.lines.length + 1),
      description: "New Imported SKU",
      ordered_qty: "10",
      pack_size: "1",
      unit_price_doc: "25.00",
      unit_weight_kg: "1.000",
      current_on_hand: "0",
      current_unit_cost: "0",
      retail_price: "75.00"
    }});
    renderInputs();
  }};

  window.dlCalcAddCharge = () => {{
    state.extra_charges.push({{
      label: "Brokerage / Handling Fee",
      category: "brokerage",
      amount_doc: "120.00",
      currency: "USD",
      fx_rate_to_base: "1",
      allocation_method: "value"
    }});
    renderInputs();
  }};

  window.dlCalcCompute = async () => {{
    try {{
      const payload = {{
        supplier_name: document.getElementById("calcSupplier").value,
        invoice_number: document.getElementById("calcInvNo").value,
        currency: document.getElementById("calcInvCcy").value || "USD",
        base_currency: "USD",
        fx_rate_to_base: document.getElementById("calcInvFx").value || "1",
        invoice_discount_doc: document.getElementById("calcDiscount").value || "0",
        retroactive_only: document.getElementById("calcRetro").checked,
        lines: state.lines.map(ln => ({{
          ...ln,
          line_total_doc: (Number(ln.ordered_qty || 0) * Number(ln.unit_price_doc || 0)).toFixed(2)
        }})),
        extra_charges: state.extra_charges
      }};
      const res = await fetch("/api/calculator/calculate", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload)
      }});
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Calculation failed");
      renderResult(data);
    }} catch (err) {{
      setStatus(esc(err.message), false);
    }}
  }};

  window.dlCalcLoadSample = async () => {{
    try {{
      const res = await fetch("/api/calculator/sample", {{ method: "POST", body: "{{}}" }});
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed loading sample");
      document.getElementById("calcSupplier").value = data.supplier_name;
      document.getElementById("calcInvNo").value = data.invoice_number;
      document.getElementById("calcInvCcy").value = data.currency;
      document.getElementById("calcInvFx").value = data.fx_rate_to_base;
      document.getElementById("calcDiscount").value = data.invoice_discount_doc;
      state.lines = data.lines.map((ln, idx) => {{
        const lc = data.calculation.line_calculations[idx] || {{}};
        return {{
          supplier_sku: ln.shopify_sku || ln.supplier_sku,
          description: ln.description,
          ordered_qty: ln.ordered_qty,
          pack_size: ln.pack_size,
          unit_price_doc: ln.unit_price_doc,
          unit_weight_kg: ln.unit_weight_kg,
          current_on_hand: lc.current_on_hand || "0",
          current_unit_cost: lc.current_unit_cost || "0",
          retail_price: lc.retail_price || "0"
        }};
      }});
      state.extra_charges = data.extra_charges.map(c => ({{
        label: c.label,
        category: c.category,
        amount_doc: c.amount_doc,
        currency: c.currency,
        fx_rate_to_base: c.fx_rate_to_base,
        allocation_method: c.allocation_method
      }}));
      renderInputs();
      renderResult(data);
    }} catch (err) {{
      setStatus(esc(err.message), false);
    }}
  }};

  window.dlCalcDownloadCsv = () => {{
    if (!state.lastResult || !state.lastResult.audit_csv) return;
    const blob = new Blob([state.lastResult.audit_csv], {{ type: "text/csv;charset=utf-8" }});
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "dockledger_landed_cost_audit.csv";
    a.click();
    URL.revokeObjectURL(url);
  }};

  window.dlCalcSaveToWorkbench = async () => {{
    try {{
      const payload = {{
        supplier_name: document.getElementById("calcSupplier").value,
        invoice_number: document.getElementById("calcInvNo").value,
        currency: document.getElementById("calcInvCcy").value || "USD",
        base_currency: "USD",
        fx_rate_to_base: document.getElementById("calcInvFx").value || "1",
        invoice_discount_doc: document.getElementById("calcDiscount").value || "0",
        lines: state.lines.map(ln => ({{
          ...ln,
          shopify_sku: ln.supplier_sku,
          line_total_doc: (Number(ln.ordered_qty || 0) * Number(ln.unit_price_doc || 0)).toFixed(2)
        }})),
        extra_charges: state.extra_charges
      }};
      const res = await fetch("/api/batches", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload)
      }});
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Could not save batch");
      window.location.href = "/app?batch=" + encodeURIComponent(data.id);
    }} catch (err) {{
      setStatus(esc(err.message), false);
    }}
  }};

  document.getElementById("calcFileInput").addEventListener("change", async (e) => {{
    const file = e.target.files[0];
    if (!file) return;
    setStatus(`Processing <strong>${{esc(file.name)}}</strong>...`, true);
    try {{
      const b64 = await new Promise((resolve, reject) => {{
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      }});
      const res = await fetch("/api/calculator/extract", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          filename: file.name,
          mime_type: file.type || "application/pdf",
          content_base64: b64,
          extra_charges: state.extra_charges
        }})
      }});
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Extraction failed");
      document.getElementById("calcSupplier").value = data.supplier_name || file.name;
      document.getElementById("calcInvNo").value = data.invoice_number || "EXTRACTED";
      document.getElementById("calcInvCcy").value = data.currency || "USD";
      document.getElementById("calcInvFx").value = data.fx_rate_to_base || "1";
      document.getElementById("calcDiscount").value = data.invoice_discount_doc || "0";
      state.lines = data.lines.map(ln => ({{
        supplier_sku: ln.shopify_sku || ln.supplier_sku,
        description: ln.description,
        ordered_qty: ln.ordered_qty,
        pack_size: ln.pack_size,
        unit_price_doc: ln.unit_price_doc,
        unit_weight_kg: ln.unit_weight_kg,
        current_on_hand: "0",
        current_unit_cost: "0",
        retail_price: "0"
      }}));
      if (data.extra_charges && data.extra_charges.length) {{
        state.extra_charges = data.extra_charges;
      }}
      renderInputs();
      renderResult(data);
    }} catch (err) {{
      setStatus(esc(err.message), false);
    }}
  }});

  renderInputs();
  dlCalcCompute();
}})();
</script>
"""


def _render_pricing_cards(current_plan_id: str | None = None, interactive: bool = False) -> str:
    plans = list_plans()
    cards = []
    for p in plans:
        pid = p["id"]
        is_current = current_plan_id == pid
        highlight = "highlight" if pid == "starter" else ""
        limit_str = (
            "Unlimited batches / mo"
            if p["monthly_batch_limit"] is None
            else f"{p['monthly_batch_limit']} receiving batches / mo"
        )
        feats = "".join(f"<li>{_esc(f)}</li>" for f in p["features"])
        if interactive:
            if is_current:
                cta = '<span class="badge badge-ok">Current Active Plan</span>'
            elif pid == "free":
                cta = '<button type="button" onclick="dlSubscribePlan(\'free\')">Switch to Free ($0)</button>'
            else:
                cta = f'<button type="button" class="btn-primary" onclick="dlSubscribePlan(\'{pid}\')">Select {_esc(p["name"])} (${p["price_usd"]}/mo)</button>'
        else:
            cta = (
                '<a class="btn" href="/calculator">Start Free (No Card)</a>'
                if pid == "free"
                else f'<a class="btn btn-primary" href="/billing">Choose {_esc(p["name"])} (${p["price_usd"]}/mo)</a>'
            )

        cards.append(
            f"""
            <div class="plan-card {highlight}">
              <div>
                <div style="display:flex;justify-content:space-between;align-items:center">
                  <strong style="font-size:16px">{_esc(p['name'])}</strong>
                  <span class="badge badge-muted num">{_esc(limit_str)}</span>
                </div>
                <div class="plan-price">${p['price_usd']}<span class="muted" style="font-size:13px;font-weight:400">/30 days</span></div>
                <p class="muted" style="margin:0 0 12px">{_esc(p['summary'])}</p>
                <ul class="plan-list">{feats}</ul>
              </div>
              <div>{cta}</div>
            </div>
            """
        )
    return '<div class="grid-4">' + "".join(cards) + "</div>"


def render_marketing_home(
    base_url: str,
    claude_configured: bool,
    connected_shop: str | None = None,
) -> str:
    faqs_html = "".join(
        f"""
        <div class="faq-item">
          <div class="faq-q">{_esc(q)}</div>
          <p class="faq-a">{_esc(a)}</p>
        </div>
        """
        for q, a in DOCKLEDGER_FAQS
    )

    install_note = (
        f'<span class="badge badge-ok">Connected: {_esc(connected_shop)}</span> <a class="btn btn-primary" href="/app">Go to Store Workbench</a>'
        if connected_shop
        else """
        <form action="/auth/shopify" method="get" class="install-bar">
          <input class="shop-input" type="text" name="shop" placeholder="your-store.myshopify.com" required pattern="[a-zA-Z0-9][a-zA-Z0-9-]*\\.myshopify\\.com" />
          <button type="submit" class="btn-primary">Install on Shopify</button>
          <a class="btn" href="#calculator">Run Free Calculator First</a>
        </form>
        """
    )

    body = f"""
    <section class="hero">
      <span class="eyebrow">Post-Stocky Landed Cost Ledger · Shopify GraphQL 2026-01</span>
      <h1>Split ocean freight, customs duty, and factory invoices across Shopify SKUs to the exact penny.</h1>
      <p class="lead">
        DockLedger is a Shopify supplier invoice reconciliation and landed cost app built to replace Stocky's receiving gap (after Shopify retired Stocky on August 31, 2026). Starting at $0/month ($29–$199 via Shopify Managed Billing), it checks every invoice line to <strong>$0.01</strong> using deterministic Decimal math, allocates multi-currency bills by Value, Weight, Quantity, or Equal with zero rounding drift, and syncs additive stock + Weighted Average Cost with <strong>1-click rollback</strong>.
      </p>
      {install_note}
      <div class="metric-strip">
        <div class="metric"><div class="metric-val">$0.01</div><div class="metric-lbl">Deterministic line &amp; total math guard before Shopify sync</div></div>
        <div class="metric"><div class="metric-val">0 cents</div><div class="metric-lbl">Rounding drift via Hamilton largest-remainder penny split</div></div>
        <div class="metric"><div class="metric-val">2-click</div><div class="metric-lbl">Self-serve cancellation in Shopify Managed Billing</div></div>
        <div class="metric"><div class="metric-val">1-click</div><div class="metric-lbl">Transactional rollback preserving post-sync live sales</div></div>
      </div>
    </section>

    {_render_calculator_widget(claude_configured)}

    <section class="section">
      <h2>Three steps from messy PDF packet to verified Shopify unit cost</h2>
      <p class="section-sub">Built like a calm accounting workbench, not a black-box dashboard. Every number is reconciled before anything touches Shopify.</p>
      <div class="grid-3">
        <div class="card"><div class="card-body">
          <div class="badge badge-brand num" style="margin-bottom:8px">01 · Extract &amp; Verify</div>
          <h3>Carton packs &amp; $0.01 math proof</h3>
          <p class="muted" style="margin:0">Drop a factory invoice PDF with carton notation (e.g. <span class="num">20 ctns @ 6 pcs/ctn</span>). Deterministic Python <span class="num">Decimal</span> checks flag even a $0.01 line or subtotal variance before sync is unlocked.</p>
        </div></div>
        <div class="card"><div class="card-body">
          <div class="badge badge-brand num" style="margin-bottom:8px">02 · Allocate Bills</div>
          <h3>Multi-currency freight &amp; duty split</h3>
          <p class="muted" style="margin:0">Attach EUR ocean freight by <strong>Weight</strong>, USD customs duty by <strong>Value</strong>, or port drayage by <strong>Quantity / Equal</strong>. Toggle <em>Retroactive Cost-Only</em> when duty bills arrive 3 weeks late.</p>
        </div></div>
        <div class="card"><div class="card-body">
          <div class="badge badge-brand num" style="margin-bottom:8px">03 · Additive Sync</div>
          <h3>Drift-safe Shopify write + 1-click undo</h3>
          <p class="muted" style="margin:0">Uses GraphQL <span class="num">inventoryAdjustQuantities</span> deltas (never overwrites stock) and records a SQLite pre-sync snapshot so rollback reverses only your batch delta without erasing customer orders.</p>
        </div></div>
      </div>
    </section>

    <section class="section">
      <div style="display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:14px">
        <div>
          <h2>DockLedger vs Stocky vs Heavyweight ERPs</h2>
          <p class="section-sub" style="margin:0">Honest feature and pricing breakdown for merchants replacing Stocky without signing a $1,000/month ERP contract.</p>
        </div>
        <a class="btn" href="/vs-stocky">Read Full /vs-stocky Breakdown</a>
      </div>
      <div class="card">
        <div class="table-wrap">{render_vs_stocky_table_html()}</div>
      </div>
    </section>

    <section class="section" id="pricing">
      <h2>Transparent Shopify Managed Billing</h2>
      <p class="section-sub">Prove the exact penny math on 3 real batches for $0/month before entering a card. Every paid plan bills through Shopify every 30 days.</p>
      {_render_pricing_cards()}
      <div class="trust-box">
        <strong>Zero-Chargeback Billing Commitment:</strong> Charges appear as <span class="num">{_esc(SHOPIFY_INVOICE_DESCRIPTOR)}</span>. Cancel in 2 clicks directly inside <a href="/billing">Billing</a> or your Shopify Admin at any time (reverts immediately to $0 Free with full CSV export history intact). {_esc(REFUND_POLICY_SUMMARY)}
      </div>
    </section>

    <section class="section" id="faq">
      <h2>Frequently Asked Questions</h2>
      {faqs_html}
    </section>
    """
    return _layout(
        title="DockLedger — Shopify Landed Cost & Supplier Invoice Reconciliation (Post-Stocky)",
        description="Split ocean freight, customs duty, and messy supplier PDFs across Shopify SKUs to $0.01 precision with Hamilton exact-penny allocation and 1-click rollback.",
        base_url=base_url,
        active_nav="home",
        body_html=body,
        extra_head=render_head_json_ld(base_url),
    )


def render_calculator_page(base_url: str, claude_configured: bool) -> str:
    body = f"""
    <section class="hero">
      <span class="eyebrow">Free Utility · Zero Signup Required</span>
      <h1>Free Landed Cost PDF &amp; Multi-Currency Calculator</h1>
      <p class="lead">
        Upload a factory invoice CSV/PDF or load the 3-document Shenzhen + EUR ocean freight + US customs sample packet. Computes exact Hamilton penny allocations, moving Weighted Average Cost (WAC), and downloadable Audit CSV in your browser via our deterministic <span class="num">Decimal</span> engine.
      </p>
    </section>
    {_render_calculator_widget(claude_configured)}
    <section class="section">
      <h2>How the Landed Cost &amp; WAC Formulas Work</h2>
      <div class="card"><div class="card-body">
        <p style="margin-top:0"><strong>1. Exact-Penny Charge Allocation (Hamilton Largest-Remainder):</strong> Given a freight or duty bill of <span class="num">T</span> cents and line weights <span class="num">w_1..w_n</span> (Merchandise Value, Total Weight kg, Receive Units, or Equal 1), each SKU receives <span class="num">floor(T * w_i / sum(w))</span> cents, then remaining cents are assigned strictly by descending fractional remainder so <span class="num">sum(allocated_cents) == T</span> with zero drift.</p>
        <p style="margin-bottom:0"><strong>2. Moving Weighted Average Cost (WAC):</strong> <span class="num">new_wac = (existing_qty * existing_cost + receive_units * unit_landed_cost) / (existing_qty + receive_units)</span>. When existing stock is <span class="num">&lt;= 0</span> (out-of-stock or oversold), DockLedger safely sets WAC to the incoming <span class="num">unit_landed_cost</span>.</p>
      </div></div>
    </section>
    """
    return _layout(
        title="Free Landed Cost PDF Calculator — DockLedger",
        description="Free interactive Shopify landed cost calculator with Hamilton exact-penny freight & customs duty allocation, WAC updates, and downloadable Audit CSV.",
        base_url=base_url,
        active_nav="calculator",
        body_html=body,
        extra_head=render_head_json_ld(base_url),
    )


def render_vs_stocky_page(base_url: str) -> str:
    faqs_html = "".join(
        f"""
        <div class="faq-item">
          <div class="faq-q">{_esc(q)}</div>
          <p class="faq-a">{_esc(a)}</p>
        </div>
        """
        for q, a in DOCKLEDGER_FAQS
    )
    body = f"""
    <section class="hero">
      <span class="eyebrow">Post-Stocky Migration Guide · Updated Dec 2026</span>
      <h1>DockLedger vs Shopify Stocky vs Cin7: Exact Landed Cost After Stocky's Sunset</h1>
      <p class="lead">
        Shopify retired Stocky on August 31, 2026, leaving importers and multi-SKU brands without a clean way to turn factory PDFs, ocean freight bills, and customs duty statements into accurate Shopify unit costs. DockLedger fills that exact receiving and landed-cost gap from $0–$199/month without forcing a $500+/month ERP migration.
      </p>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <a class="btn btn-primary" href="/calculator">Test Free Landed Cost Calculator</a>
        <a class="btn" href="/app">Open Sandbox Workbench</a>
      </div>
    </section>

    <section class="section" style="margin-top:20px">
      <h2>Side-by-Side Comparison</h2>
      <div class="card">
        <div class="table-wrap">{render_vs_stocky_table_html()}</div>
      </div>
    </section>

    <section class="section">
      <h2>Worked Exact-Penny Verification Example</h2>
      <p class="section-sub">Consider a 2-SKU shipment ($200 heavy item @ 100 kg total + $800 light item @ 10 kg total) plus EUR 100 ocean freight (FX 1.10 = $110.00 allocated by weight) and $100.00 US customs duty (allocated by value):</p>
      <div class="card"><div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>SKU</th>
              <th class="right">Merchandise</th>
              <th class="right">Weight Freight ($110)</th>
              <th class="right">Value Duty ($100)</th>
              <th class="right">Total Allocated Fees</th>
              <th class="right">Total Landed Cost</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong class="num">SHOP-A</strong> (100 kg · 20 units)</td>
              <td class="right num">$200.00</td>
              <td class="right num">$100.00 (100/110)</td>
              <td class="right num">$20.00 (200/1000)</td>
              <td class="right num"><strong>$120.00</strong></td>
              <td class="right num"><strong>$320.00</strong> ($16.00/unit)</td>
            </tr>
            <tr>
              <td><strong class="num">SHOP-B</strong> (10 kg · 20 units)</td>
              <td class="right num">$800.00</td>
              <td class="right num">$10.00 (10/110)</td>
              <td class="right num">$80.00 (800/1000)</td>
              <td class="right num"><strong>$90.00</strong></td>
              <td class="right num"><strong>$890.00</strong> ($44.50/unit)</td>
            </tr>
            <tr style="background:var(--bg)">
              <td><strong>Conservation Proof</strong></td>
              <td class="right num"><strong>$1,000.00</strong></td>
              <td class="right num"><strong>$110.00</strong></td>
              <td class="right num"><strong>$100.00</strong></td>
              <td class="right num"><strong>$210.00</strong></td>
              <td class="right num"><strong>$1,210.00</strong></td>
            </tr>
          </tbody>
        </table>
      </div></div>
    </section>

    <section class="section">
      <h2>Honest Scope: When You Should NOT Choose DockLedger</h2>
      <div class="card"><div class="card-body">
        <ul class="plan-list" style="font-size:14px">
          <li><strong>Multi-stage manufacturing BOMs:</strong> If you assemble raw materials into sub-assemblies inside factories, you need an MRP such as Katana or MRPeasy.</li>
          <li><strong>Warehouse barcode pick/pack &amp; 3PL EDI:</strong> DockLedger handles invoice receiving, landed-cost math, Xero export, and Shopify unit-cost sync — not bin-level pick/pack routing.</li>
          <li><strong>POS register hardware management:</strong> DockLedger runs in your Shopify Admin &amp; web browser purely for inventory receiving and margin truth.</li>
        </ul>
      </div></div>
    </section>

    <section class="section">
      <h2>Frequently Asked Questions</h2>
      {faqs_html}
    </section>
    """
    return _layout(
        title="DockLedger vs Shopify Stocky vs Cin7 (2026 Comparison)",
        description="Honest post-Stocky comparison: DockLedger ($0–$199/mo) vs Shopify Stocky (retired Aug 31, 2026) vs heavyweight ERPs for landed cost & supplier invoice OCR.",
        base_url=base_url,
        active_nav="vs-stocky",
        body_html=body,
        extra_head=render_head_json_ld(base_url),
    )


def render_billing_page(base_url: str, billing_status: dict[str, Any]) -> str:
    shop = billing_status.get("shop_domain") or ""
    plan = billing_status["plan"]
    used = billing_status["monthly_batches_used"]
    limit = billing_status["monthly_batch_limit"]
    limit_txt = "Unlimited" if limit is None else str(limit)
    can_cancel = bool(billing_status.get("can_cancel_in_two_clicks"))
    shop_label = _esc(shop) if shop else "Sandbox Preview (Connect a Shopify store to sync live charges)"

    cancel_section = (
        f"""
        <div id="cancelStep1" style="margin-top:14px">
          <button type="button" class="btn-danger" id="cancelOpenBtn" onclick="document.getElementById('cancelStep2').style.display='block';this.style.display='none';">
            Cancel Subscription (Step 1 of 2)
          </button>
        </div>
        <div id="cancelStep2" style="display:none;margin-top:14px" class="alert alert-warn">
          <div>
            <strong>Confirm Cancellation (Step 2 of 2):</strong> Your store will immediately revert from <strong>{_esc(plan['name'])} (${plan['price_usd']}/mo)</strong> to <strong>Free ($0/mo)</strong>. All existing batches, SKU memory, and CSV exports stay accessible and no future 30-day charges will run.
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button type="button" class="btn-danger" id="cancelConfirmBtn" onclick="dlConfirmCancel()">Confirm Cancel Now</button>
            <button type="button" onclick="document.getElementById('cancelStep2').style.display='none';document.getElementById('cancelOpenBtn').style.display='inline-flex';">Keep Current Plan</button>
          </div>
        </div>
        """
        if can_cancel
        else '<div class="muted" style="margin-top:12px">You are currently on the <strong>$0 Free</strong> plan — zero recurring charges are active.</div>'
    )

    body = f"""
    <section class="hero">
      <span class="eyebrow">Shopify Managed Billing · Zero-Chargeback Standard</span>
      <h1>Plans, Billing Descriptor &amp; 2-Click Self-Serve Cancel</h1>
      <p class="lead">
        Store: <strong class="num">{shop_label}</strong> · Active Plan: <strong>{_esc(plan['name'])} (${plan['price_usd']}/30 days)</strong> · Usage this month: <strong class="num">{used} / {limit_txt}</strong> batches.
      </p>
    </section>

    <div id="billingMsg" style="display:none" class="alert alert-ok"></div>

    <div class="card" style="margin-bottom:24px">
      <div class="card-head">
        <span class="card-title">Active Subscription &amp; Statement Clarity</span>
        <span class="badge badge-ok num">{_esc(STATEMENT_DESCRIPTOR)}</span>
      </div>
      <div class="card-body">
        <div><strong>Bank / Shopify Invoice Descriptor:</strong> <span class="num">{_esc(SHOPIFY_INVOICE_DESCRIPTOR)}</span></div>
        <div style="margin-top:6px"><strong>Refund &amp; Renewal Policy:</strong> {_esc(REFUND_POLICY_SUMMARY)}</div>
        {cancel_section}
      </div>
    </div>

    <h2 style="margin-bottom:14px">Available Plans (Billed via Shopify Every 30 Days)</h2>
    {_render_pricing_cards(current_plan_id=plan['id'], interactive=True)}

    <script>
      const BILLING_SHOP = {json.dumps(shop)};
      function showBillingMsg(msg, isErr = false) {{
        const el = document.getElementById("billingMsg");
        el.style.display = "flex";
        el.className = "alert " + (isErr ? "alert-danger" : "alert-ok");
        el.textContent = msg;
      }}
      async function dlSubscribePlan(planId) {{
        try {{
          const res = await fetch("/api/billing/subscribe", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify({{ plan_id: planId, shop: BILLING_SHOP }})
          }});
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || "Could not update subscription");
          if (data.confirmation_url) {{
            window.location.href = data.confirmation_url;
            return;
          }}
          window.location.reload();
        }} catch (err) {{
          showBillingMsg(err.message, true);
        }}
      }}
      async function dlConfirmCancel() {{
        try {{
          const res = await fetch("/api/billing/cancel", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify({{ shop: BILLING_SHOP }})
          }});
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || "Cancel failed");
          window.location.reload();
        }} catch (err) {{
          showBillingMsg(err.message, true);
        }}
      }}
    </script>
    """
    return _layout(
        title="Billing & Plans — DockLedger",
        description="DockLedger Shopify Managed Billing plans ($0 Free, $29 Starter, $79 Growth, $199 Scale) with transparent DOCKLEDGER.COM descriptor and 2-click self-serve cancel.",
        base_url=base_url,
        active_nav="billing",
        body_html=body,
    )


def render_privacy_page(base_url: str) -> str:
    body = """
    <section class="hero">
      <span class="eyebrow">GDPR &amp; Shopify App Store Compliance</span>
      <h1>Privacy Policy</h1>
      <p class="lead">Effective December 11, 2026. Written in plain English.</p>
    </section>
    <div class="card"><div class="card-body">
      <h3>1. Data We Process</h3>
      <p>DockLedger processes B2B supplier invoices, freight/customs PDFs, SKU mapping rules, and Shopify inventory item quantities/unit costs (<span class="num">read_products</span>, <span class="num">read_inventory</span>, <span class="num">write_inventory</span>, <span class="num">read_locations</span>).</p>
      <h3>2. Zero End-Customer PII Stored</h3>
      <p>DockLedger does not collect, read, or store Shopify end-customer names, emails, shipping addresses, phone numbers, or consumer order PII.</p>
      <h3>3. Mandatory Shopify GDPR Webhooks</h3>
      <ul class="plan-list" style="font-size:14px">
        <li><strong>customers/data_request:</strong> Logs audit receipt and confirms zero consumer PII is stored.</li>
        <li><strong>customers/redact:</strong> Logs audit receipt and verifies zero matching consumer PII rows exist.</li>
        <li><strong>shop/redact:</strong> Automatically triggered 48 hours after uninstall — permanently deletes the shop's batches, SKU memory, usage logs, subscriptions, and wipes access tokens.</li>
      </ul>
      <h3>4. Subprocessors &amp; Encryption</h3>
      <p>Traffic runs over HTTPS. When PDF OCR is invoked, uploaded supplier/freight PDFs are transmitted strictly to Anthropic's commercial API for structured JSON extraction. Operational data resides in isolated encrypted volume storage.</p>
      <h3>5. Contact</h3>
      <p style="margin-bottom:0">Privacy or deletion requests: <span class="num">support@dockledger.com</span>.</p>
    </div></div>
    """
    return _layout(
        title="Privacy Policy — DockLedger",
        description="DockLedger privacy policy and Shopify mandatory GDPR webhook compliance.",
        base_url=base_url,
        active_nav="privacy",
        body_html=body,
    )


def render_terms_page(base_url: str) -> str:
    body = f"""
    <section class="hero">
      <span class="eyebrow">Billing Terms &amp; Refund Guarantee</span>
      <h1>Terms of Service</h1>
      <p class="lead">Clear billing descriptors, deterministic verification responsibility, and 2-click cancellation.</p>
    </section>
    <div class="card"><div class="card-body">
      <h3>1. Billing &amp; Statement Descriptor</h3>
      <p>All paid plans ($29 Starter, $79 Growth, $199 Scale) are billed through Shopify Managed Billing every 30 days. Charges appear on Shopify invoices as <span class="num">{_esc(SHOPIFY_INVOICE_DESCRIPTOR)}</span>.</p>
      <h3>2. 2-Click Self-Serve Cancellation &amp; Refunds</h3>
      <p>{_esc(REFUND_POLICY_SUMMARY)} You may cancel inside DockLedger (<a href="/billing">/billing</a>) or your Shopify Admin Apps settings at any time with zero penalty.</p>
      <h3>3. Accounting &amp; Rollback Controls</h3>
      <p style="margin-bottom:0">DockLedger enforces deterministic <span class="num">Decimal</span> line-item and invoice-total verification before enabling Shopify sync and snapshots prior inventory cost + additive deltas for 1-click rollback. Merchants remain responsible for reviewing dry-run calculations prior to committing live Shopify updates.</p>
    </div></div>
    """
    return _layout(
        title="Terms of Service — DockLedger",
        description="DockLedger terms of service, Shopify Managed Billing descriptor, and 14-day refund guarantee.",
        base_url=base_url,
        active_nav="terms",
        body_html=body,
    )
