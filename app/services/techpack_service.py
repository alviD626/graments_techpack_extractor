import io
import json
import re
from typing import Dict, Any

import pdfplumber
from fastapi import UploadFile

from app.core.openai_client import client
from app.services.mappings import (
    detect_buyer_design_no,
    normalize_buyer_design_no,
    buyer_design_no_is_junk,
    detect_market_no_null,
    detect_category_human,
    detect_fabric_type,
    sanitize_fabric_type,
    sanitize_category,
    sanitize_market,
    ALLOWED_FABRIC_TYPES,
)


def _pdf_text(file_bytes: bytes, pages: int) -> str:
    parts = []
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for i in range(min(pages, len(pdf.pages))):
            parts.append(pdf.pages[i].extract_text() or "")
    return "\n".join(parts)


def _strip_fences(s: str) -> str:
    s = (s or "").strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    return s


def _response_text(resp) -> str:
    if hasattr(resp, "output_text") and resp.output_text:
        return resp.output_text
    return resp.output[0].content[0].text


PROMPT_EXTRACT = r"""
Extract fields from the attached garment techpack PDF.

Return ONLY valid JSON with EXACTLY these keys:
{
  "market": "Men/Women/Boys/Girls/Infant/Boys and Girls/Unisex or null",
  "category": "TEE SHIRT/TOPS/PANTS/JEANS/LOOSE JEANS/SWEAT SHIRT/CREWNECK SWEATSHIRT/TURTLENECK SWEATSHIRT/HOODIE/SWEAT SHORT/SHORTS/JUMPER/SWEATER/DRESS/SKIRT/LEGGINGS/TANK TOP/BIKINI/CAP/OTHER or null",
  "fabric_type": "Knit/Woven/Denim/Sweater/Non-woven or null",
  "buyer_design_no": "string or null"
}

CRITICAL:
- fabric_type MUST be ONLY the enum value (Knit/Woven/Denim/Sweater/Non-woven). Never output composition.
- Determine category primarily from PAGE 1 identity (Category/Class/Product Type/Style Description).
- buyer_design_no must come from PAGE 1 identity labels:
  Style / Style Name / Buyer Design No / Style Ref / Style No / Style Code / Design Ref / Code.
- Never output generic garment words as buyer_design_no (e.g., "T-SHIRT", "SHORTS").

Return JSON only.
"""

PROMPT_REPAIR = r"""
Return ONLY JSON:
{
  "market": "... or null",
  "category": "... or null",
  "fabric_type": "... or null",
  "buyer_design_no": "... or null"
}
Look again at PAGE 1 identity labels.
Return JSON only.
"""


def _should_retry(result: Dict[str, Any], evidence: str) -> bool:
    nulls = sum(
        1 for k in ("category", "fabric_type", "buyer_design_no") if not result.get(k)
    )
    if nulls <= 1:
        return False
    t = evidence.lower()
    return bool(
        re.search(
            r"\bstyle\b|\bclass\b|\bproduct\b|\bfabric\b|\binterlock\b|\bloopback\b|\bdenim\b",
            t,
        )
    )


def _pick_buyer_design_no(
    page1_text: str, page1_2_text: str, model_val: str | None
) -> str | None:
    # 1) deterministic from page 1
    v = normalize_buyer_design_no(detect_buyer_design_no(page1_text))
    if v and not buyer_design_no_is_junk(v):
        return v

    # 2) deterministic from page 1-2
    v = normalize_buyer_design_no(detect_buyer_design_no(page1_2_text))
    if v and not buyer_design_no_is_junk(v):
        return v

    # 3) model fallback, normalized + rejected if junk/generic
    mv = normalize_buyer_design_no(model_val)
    if mv and not buyer_design_no_is_junk(mv):
        return mv

    return None


def _deterministic_map(
    page1_text: str,
    page1_2_text: str,
    full_text: str,
    model_json: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    model_json = model_json or {}
    evidence = page1_text + "\n" + full_text

    buyer = _pick_buyer_design_no(
        page1_text=page1_text,
        page1_2_text=page1_2_text,
        model_val=(model_json.get("buyer_design_no") or None),
    )

    market = sanitize_market(model_json.get("market")) or detect_market_no_null(
        evidence
    )

    category = detect_category_human(page1_text, full_text)
    model_cat = sanitize_category(model_json.get("category"))
    if (category is None or category == "OTHER") and model_cat:
        category = model_cat

    fabric = sanitize_fabric_type(model_json.get("fabric_type")) or detect_fabric_type(
        evidence
    )

    return {
        "market": market,
        "category": category,
        "fabric_type": fabric,
        "buyer_design_no": buyer,
    }


async def extract_techpack_data(pdf: UploadFile) -> Dict[str, Any]:
    pdf.file.seek(0)
    file_bytes = await pdf.read()

    page1_text = _pdf_text(file_bytes, pages=1)
    page1_2_text = _pdf_text(file_bytes, pages=2)
    text_all = _pdf_text(file_bytes, pages=10)

    uploaded = client.files.create(
        file=(pdf.filename, file_bytes, pdf.content_type or "application/pdf"),
        purpose="user_data",
    )

    def _call(prompt: str):
        return client.responses.create(
            model="gpt-5.2",
            input=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_file", "file_id": uploaded.id},
                        {"type": "input_text", "text": prompt},
                    ],
                }
            ],
            max_output_tokens=600,
        )

    raw1: Dict[str, Any] = {}
    try:
        resp1 = _call(PROMPT_EXTRACT)
        raw1 = json.loads(_strip_fences(_response_text(resp1)))
    except Exception:
        raw1 = {}

    full_text = "\n".join(
        [page1_2_text, text_all, json.dumps(raw1, ensure_ascii=False)]
    )
    result = _deterministic_map(page1_text, page1_2_text, full_text, raw1)

    if _should_retry(result, page1_text + "\n" + full_text):
        raw2: Dict[str, Any] = {}
        try:
            resp2 = _call(PROMPT_REPAIR)
            raw2 = json.loads(_strip_fences(_response_text(resp2)))
        except Exception:
            raw2 = {}

        full_text2 = "\n".join(
            [page1_2_text, text_all, json.dumps(raw2, ensure_ascii=False)]
        )
        result = _deterministic_map(page1_text, page1_2_text, full_text2, raw2)

    # Final guards
    if not result.get("market"):
        result["market"] = "Unisex"

    if result.get("fabric_type") not in ALLOWED_FABRIC_TYPES:
        result["fabric_type"] = detect_fabric_type(page1_text + "\n" + text_all)

    # Final buyer cleanup (safe)
    result["buyer_design_no"] = normalize_buyer_design_no(result.get("buyer_design_no"))
    if buyer_design_no_is_junk(result.get("buyer_design_no")):
        result["buyer_design_no"] = _pick_buyer_design_no(
            page1_text, page1_2_text, None
        )

    return {
        "market": result.get("market"),
        "category": result.get("category"),
        "fabric_type": result.get("fabric_type"),
        "buyer_design_no": result.get("buyer_design_no"),
    }
