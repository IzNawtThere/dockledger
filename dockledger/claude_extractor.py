"""Anthropic Claude Messages API extractor for messy supplier, freight, and customs PDFs/images.

Uses Python stdlib HTTPS directly (zero external SDK dependency hell) with:
- Native PDF document blocks (`application/pdf`) and vision image blocks (`image/png`, `image/jpeg`, `image/webp`)
- Prompt caching (`cache_control: {"type": "ephemeral"}`) on the schema system prompt to cut repeated input cost by ~90%
- Exact token + USD cost estimation to track burn against your $200/month Claude Ultra API credits
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"

# Standard Anthropic API rates (USD per 1M tokens) for live credit-budget estimation
MODEL_RATES_PER_MTOK: dict[str, dict[str, float]] = {
    "claude-sonnet-4-5-20250929": {
        "input": 3.00,
        "output": 15.00,
        "cache_write": 3.75,
        "cache_read": 0.30,
    },
    "claude-haiku-4-5-20251001": {
        "input": 1.00,
        "output": 5.00,
        "cache_write": 1.25,
        "cache_read": 0.10,
    },
}

DEFAULT_MODEL = os.environ.get("DOCKLEDGER_CLAUDE_MODEL", "claude-sonnet-4-5-20250929")

EXTRACTION_SYSTEM_PROMPT = """You are DockLedger's strict financial document extraction engine.
You extract structured data from commercial supplier invoices, packing lists, freight bills, and customs duty statements.

RULES (CRITICAL):
1. Return ONLY a single valid JSON object. No markdown fences, no commentary, no explanations.
2. NEVER invent or estimate missing prices or quantities. Copy exact numbers printed on the document.
3. Detect pack/case notations carefully:
   - If a line says "10 ctns (24 pcs/ctn) @ $48.00/ctn = $480.00", set ordered_qty=10, pack_size=24, unit_price_doc=48.00, line_total_doc=480.00.
   - If a line is billed per individual unit ("240 pcs @ $2.00 = $480.00"), set ordered_qty=240, pack_size=1, unit_price_doc=2.00, line_total_doc=480.00.
4. Detect document_type:
   - "supplier_invoice" when it lists purchased inventory SKUs/goods.
   - "freight_bill" when it is an ocean/air/courier freight invoice.
   - "customs_bill" when it is a customs brokerage, tariff, or import duty statement.
5. Extract any separate freight, duty, brokerage, insurance, or handling fees printed on the same document into `extra_charges`.
6. Use ISO 4217 3-letter currency codes (USD, EUR, GBP, SGD, MYR, CNY, AUD, CAD).

JSON SCHEMA:
{
  "document_type": "supplier_invoice | freight_bill | customs_bill",
  "supplier_name": "string",
  "invoice_number": "string",
  "invoice_date": "YYYY-MM-DD or empty string",
  "po_number": "string or empty string",
  "currency": "USD",
  "stated_subtotal_doc": "0.00",
  "invoice_discount_doc": "0.00",
  "invoice_tax_doc": "0.00",
  "stated_total_doc": "0.00",
  "lines": [
    {
      "supplier_sku": "string",
      "description": "string",
      "ordered_qty": "0",
      "pack_size": "1",
      "unit_price_doc": "0.00",
      "line_total_doc": "0.00",
      "unit_weight_kg": "0"
    }
  ],
  "extra_charges": [
    {
      "label": "string",
      "category": "freight | duty | brokerage | insurance | handling | other",
      "amount_doc": "0.00",
      "currency": "USD",
      "allocation_method": "value | weight | quantity | equal"
    }
  ],
  "extraction_notes": ["string"]
}"""


@dataclass
class ExtractionUsage:
    model: str
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int
    estimated_cost_usd: float
    mode: str  # "claude_api" | "local_fallback"

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "mode": self.mode,
        }


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    rates = MODEL_RATES_PER_MTOK.get(model, MODEL_RATES_PER_MTOK["claude-sonnet-4-5-20250929"])
    cost = (
        (input_tokens / 1_000_000) * rates["input"]
        + (output_tokens / 1_000_000) * rates["output"]
        + (cache_write_tokens / 1_000_000) * rates["cache_write"]
        + (cache_read_tokens / 1_000_000) * rates["cache_read"]
    )
    return round(cost, 6)


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    # Extract outermost JSON object if extra prose leaked
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def extract_document_with_claude(
    filename: str,
    mime_type: str,
    raw_bytes: bytes,
    api_key: str | None = None,
    model: str | None = None,
    hint: str = "",
) -> tuple[dict[str, Any], ExtractionUsage]:
    """Send a PDF, image, or text invoice to Anthropic Messages API and parse strict JSON."""
    key = (api_key or os.environ.get("ANTHROPIC_API_KEY", "")).strip()
    chosen_model = (model or DEFAULT_MODEL).strip()

    if not key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Claim your $200/mo Claude Ultra API credits in "
            "claude.ai -> Settings -> Billing -> Link Console org, create a key, and export "
            "ANTHROPIC_API_KEY before uploading live PDFs (or use the built-in Sample Packet)."
        )

    content_blocks: list[dict[str, Any]] = []
    normalized_mime = (mime_type or "").lower().split(";")[0].strip()

    if normalized_mime == "application/pdf" or filename.lower().endswith(".pdf"):
        content_blocks.append(
            {
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": "application/pdf",
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                },
            }
        )
    elif normalized_mime in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
        content_blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": normalized_mime,
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                },
            }
        )
    else:
        text_body = raw_bytes.decode("utf-8", errors="replace")[:100_000]
        content_blocks.append(
            {
                "type": "text",
                "text": f"DOCUMENT FILENAME: {filename}\n\n{text_body}",
            }
        )

    instruction = (
        f"Extract all invoice/charge data from `{filename}` into the exact JSON schema."
    )
    if hint:
        instruction += f" Context hint: {hint}"
    content_blocks.append({"type": "text", "text": instruction})

    payload = {
        "model": chosen_model,
        "max_tokens": 4096,
        "temperature": 0,
        "system": [
            {
                "type": "text",
                "text": EXTRACTION_SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "messages": [{"role": "user", "content": content_blocks}],
    }

    req = urllib.request.Request(
        ANTHROPIC_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-api-key": key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Anthropic API error ({exc.code}): {err_detail}") from exc

    text_parts = [
        block.get("text", "")
        for block in body.get("content", [])
        if block.get("type") == "text"
    ]
    raw_json_str = _strip_json_fences("\n".join(text_parts))
    parsed = json.loads(raw_json_str)

    usage_raw = body.get("usage", {})
    in_tok = int(usage_raw.get("input_tokens", 0))
    out_tok = int(usage_raw.get("output_tokens", 0))
    cache_w = int(usage_raw.get("cache_creation_input_tokens", 0))
    cache_r = int(usage_raw.get("cache_read_input_tokens", 0))

    usage = ExtractionUsage(
        model=chosen_model,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_creation_input_tokens=cache_w,
        cache_read_input_tokens=cache_r,
        estimated_cost_usd=estimate_cost_usd(chosen_model, in_tok, out_tok, cache_w, cache_r),
        mode="claude_api",
    )
    return parsed, usage
