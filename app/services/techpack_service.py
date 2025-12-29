# import io
# import json
# import re
# from typing import Any, Dict

# import pdfplumber
# from fastapi import UploadFile

# from app.core.openai_client import client
# from app.services.mappings import (
#     detect_buyer_design_no,
#     detect_category,
#     detect_fabric_type,
#     detect_market,
# )


# def _pdf_to_text(file_bytes: bytes, max_pages: int = 12) -> str:
#     parts: list[str] = []
#     with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
#         for i in range(min(max_pages, len(pdf.pages))):
#             parts.append(pdf.pages[i].extract_text() or "")
#     return "\n".join(parts)


# def _extract_response_text(response) -> str:
#     if hasattr(response, "output_text") and response.output_text:
#         return response.output_text
#     return response.output[0].content[0].text


# def _parse_json(text: str) -> Dict[str, Any]:
#     if not text or not text.strip():
#         raise ValueError("Empty response from model")

#     s = text.strip()
#     if s.startswith("```"):
#         lines = s.splitlines()
#         if lines and lines[0].startswith("```"):
#             lines = lines[1:]
#         if lines and lines[-1].startswith("```"):
#             lines = lines[:-1]
#         s = "\n".join(lines).strip()

#     return json.loads(s)


# def _needs_retry(result: Dict[str, Any], blob: str) -> bool:
#     nulls = sum(1 for k in ("market", "category", "fabric_type", "buyer_design_no") if not result.get(k))
#     if nulls == 0:
#         return False

#     strong = bool(
#         re.search(r"(?i)\b(style\s*(reference|ref|no|number|code)|style\s*#|design\s*ref|style\s*:)\b", blob)
#         or re.search(r"(?i)\b(women|woman|womens|men|mens|kids|boys|girls|infant|baby|vrs\s+woman|laura\s+plus)\b", blob)
#         or re.search(r"(?i)\b(single\s+jersey|loop\s*back|loopback|fleece|sheeting|denim|cotton\s+elastane)\b", blob)
#     )
#     return strong and nulls >= 2


# PROMPT_V1 = r"""
# You are a garment techpack extractor.

# Return ONLY valid JSON with EXACTLY these keys:
# {
#   "market": "string or null",
#   "category": "string or null",
#   "fabric_type": "string or null",
#   "buyer_design_no": "string or null"
# }

# RULES:
# - Read PAGE 1 header/top tables first.
# - buyer_design_no priority:
#   1) STYLE REFERENCE / STYLE REF
#   2) STYLE #
#   3) STYLE NO / STYLE NUMBER / STYLE CODE
#   4) DESIGN REF
#   5) STYLE: <ID>
#   6) CODE: <ID> (only if no style/design ref)
#   Do NOT use pantone/TCX, trim codes, label codes, artwork sizes.
# - category must be one of:
#   TEE SHIRT, TOPS, PANTS, JEANS, LOOSE JEANS, SWEAT SHIRT, HOODIE, SWEAT SHORT, SHORTS,
#   JUMPER, SWEATER, DRESS, SKIRT, LEGGINGS, TANK TOP, BIKINI, CAP, OTHER
#   IMPORTANT: if product name contains SHORT, category MUST be SHORTS.
# - fabric_type must be one of: Knit, Woven, Denim, Sweater, Non-woven
#   Use FABRIC / BASE FABRIC / SHELL / COMPOSITION / GSM sections only.
#   cotton sheeting => Woven
#   cotton elastane / jersey / loopback / fleece => Knit
# - market must be one of: Men, Women, Boys, Girls, Infant, Boys and Girls, Unisex
#   WOMAN/WOMENS/VRS WOMAN/LAURA PLUS => Women
#   KIDS => Boys and Girls
#   MENS => Men
#   Ignore dummy/mannequin text.

# Return JSON only.
# """

# PROMPT_RETRY = r"""
# Re-read the PDF.

# Return ONLY the same 4 keys JSON:
# {
#   "market": "string or null",
#   "category": "string or null",
#   "fabric_type": "string or null",
#   "buyer_design_no": "string or null"
# }

# You MUST find:
# - the exact STYLE identifier line (style ref / style # / style no / design ref / style:)
# - the exact fabric line (fabric/base fabric/composition/GSM)
# - the exact market cues in header (woman/womens/kids/mens/laura plus/vrs woman)

# Return JSON only.
# """


# async def extract_techpack_data(pdf: UploadFile) -> Dict[str, Any]:
#     pdf.file.seek(0)
#     file_bytes = await pdf.read()

#     local_text = _pdf_to_text(file_bytes, max_pages=12)

#     uploaded = client.files.create(
#         file=(pdf.filename, file_bytes, pdf.content_type or "application/pdf"),
#         purpose="user_data",
#     )

#     def _call(prompt: str):
#         return client.responses.create(
#             model="gpt-5.2",
#             input=[{
#                 "role": "user",
#                 "content": [
#                     {"type": "input_file", "file_id": uploaded.id},
#                     {"type": "input_text", "text": prompt},
#                 ],
#             }],
#             max_output_tokens=600,
#         )

#     # Pass 1 (GPT)
#     resp = _call(PROMPT_V1)
#     raw_model = _parse_json(_extract_response_text(resp))

#     # Human-style deterministic mapping using local text
#     blob = "\n".join([
#         str(raw_model.get("market") or ""),
#         str(raw_model.get("category") or ""),
#         str(raw_model.get("fabric_type") or ""),
#         str(raw_model.get("buyer_design_no") or ""),
#         local_text,
#     ])

#     buyer_design_no = raw_model.get("buyer_design_no") or detect_buyer_design_no(blob) or detect_buyer_design_no(local_text)
#     market = raw_model.get("market") or detect_market(blob)
#     category = raw_model.get("category") or detect_category(blob)
#     fabric_type = raw_model.get("fabric_type") or detect_fabric_type(blob)

#     result = {
#         "market": market,
#         "category": category,
#         "fabric_type": fabric_type,
#         "buyer_design_no": buyer_design_no,
#     }

#     # Retry once if too many nulls
#     if _needs_retry(result, blob):
#         resp2 = _call(PROMPT_RETRY)
#         raw2 = _parse_json(_extract_response_text(resp2))
#         blob2 = "\n".join([str(raw2.get(k) or "") for k in raw2.keys()] + [local_text])

#         buyer_design_no = raw2.get("buyer_design_no") or detect_buyer_design_no(blob2) or detect_buyer_design_no(local_text)
#         result = {
#             "market": raw2.get("market") or detect_market(blob2),
#             "category": raw2.get("category") or detect_category(blob2),
#             "fabric_type": raw2.get("fabric_type") or detect_fabric_type(blob2),
#             "buyer_design_no": buyer_design_no,
#         }

#     return result


# import io
# import json
# import re
# from typing import Dict, Any, Optional

# import pdfplumber
# from fastapi import UploadFile

# from app.core.openai_client import client
# from app.services.mappings import (
#     detect_buyer_design_no,
#     detect_market,
#     detect_category,
#     detect_fabric_type,
# )


# def _pdf_text_first_pages(file_bytes: bytes, pages: int = 2) -> str:
#     parts = []
#     with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
#         for i in range(min(pages, len(pdf.pages))):
#             parts.append(pdf.pages[i].extract_text() or "")
#     return "\n".join(parts)


# def _pdf_text_more(file_bytes: bytes, pages: int = 10) -> str:
#     parts = []
#     with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
#         for i in range(min(pages, len(pdf.pages))):
#             parts.append(pdf.pages[i].extract_text() or "")
#     return "\n".join(parts)


# def _strip_fences(s: str) -> str:
#     s = (s or "").strip()
#     if s.startswith("```"):
#         lines = s.splitlines()
#         if lines and lines[0].startswith("```"):
#             lines = lines[1:]
#         if lines and lines[-1].startswith("```"):
#             lines = lines[:-1]
#         s = "\n".join(lines).strip()
#     return s


# def _response_text(resp) -> str:
#     if hasattr(resp, "output_text") and resp.output_text:
#         return resp.output_text
#     return resp.output[0].content[0].text


# PROMPT_4FIELDS = r"""
# You are a garment techpack extractor.

# Return ONLY valid JSON with EXACTLY these keys:
# {
#   "market": "string or null",
#   "category": "string or null",
#   "fabric_type": "string or null",
#   "buyer_design_no": "string or null"
# }

# RULES:
# 1) Read PAGE 1 header/top tables first.
# 2) buyer_design_no priority:
#    a) STYLE REFERENCE / STYLE REF
#    b) STYLE #
#    c) STYLE NO / STYLE NUMBER / STYLE CODE
#    d) DESIGN REF
#    e) STYLE: <ID>
#    f) CODE: <ID> (only if none above exist)
#    Do NOT use pantone/TCX, trim codes, label codes, artwork sizes.
# 3) category must be one of:
#    TEE SHIRT, TOPS, PANTS, JEANS, LOOSE JEANS, SWEAT SHIRT, HOODIE, SWEAT SHORT, SHORTS,
#    JUMPER, SWEATER, DRESS, SKIRT, LEGGINGS, TANK TOP, BIKINI, CAP, OTHER
#    IMPORTANT: if product name contains SHORT, category MUST be SHORTS.
# 4) fabric_type must be one of: Knit, Woven, Denim, Sweater, Non-woven
#    Use FABRIC / BASE FABRIC / COMPOSITION / GSM lines only.
#    cotton sheeting => Woven
#    cotton elastane / jersey / loopback / fleece => Knit
# 5) market must be one of: Men, Women, Boys, Girls, Infant, Boys and Girls, Unisex
#    WOMAN/WOMENS/VRS WOMAN/LAURA PLUS => Women
#    KIDS => Boys and Girls
#    MENS => Men
#    Ignore dummy/mannequin text.

# Return JSON only.
# """

# PROMPT_REPAIR = r"""
# Re-read the PDF carefully.

# Return ONLY valid JSON with keys:
# {
#   "market": "string or null",
#   "category": "string or null",
#   "fabric_type": "string or null",
#   "buyer_design_no": "string or null"
# }

# You MUST find the exact STYLE identifier line and exact FABRIC/COMPOSITION line if present.
# Return JSON only.
# """


# def _should_retry(result: Dict[str, Any], evidence: str) -> bool:
#     nulls = sum(1 for k in ("market", "category", "fabric_type", "buyer_design_no") if not result.get(k))
#     if nulls <= 1:
#         return False

#     t = evidence.lower()
#     strong = bool(
#         re.search(r"\b(style\s*(reference|ref|no|number|code)|style\s*#|design\s*ref|style\s*:)\b", t)
#         or re.search(r"\b(women|woman|womens|men|mens|kids|boys|girls|laura plus|vrs woman)\b", t)
#         or re.search(r"\b(single jersey|loopback|loop back|fleece|sheeting|denim|cotton elastane)\b", t)
#     )
#     return strong


# def _deterministic_map(evidence: str, model_json: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
#     model_json = model_json or {}

#     buyer = model_json.get("buyer_design_no") or detect_buyer_design_no(evidence)
#     market = model_json.get("market") or detect_market(evidence)
#     category = model_json.get("category") or detect_category(evidence)
#     fabric = model_json.get("fabric_type") or detect_fabric_type(evidence)

#     return {
#         "market": market,
#         "category": category,
#         "fabric_type": fabric,
#         "buyer_design_no": buyer,
#     }


# async def extract_techpack_data(pdf: UploadFile) -> Dict[str, Any]:
#     pdf.file.seek(0)
#     file_bytes = await pdf.read()

#     # Human-like evidence: page 1-2 first, then more pages.
#     text_1_2 = _pdf_text_first_pages(file_bytes, pages=2)
#     text_all = _pdf_text_more(file_bytes, pages=10)

#     uploaded = client.files.create(
#         file=(pdf.filename, file_bytes, pdf.content_type or "application/pdf"),
#         purpose="user_data",
#     )

#     def _call(prompt: str):
#         return client.responses.create(
#             model="gpt-5.2",
#             input=[{
#                 "role": "user",
#                 "content": [
#                     {"type": "input_file", "file_id": uploaded.id},
#                     {"type": "input_text", "text": prompt},
#                 ],
#             }],
#             max_output_tokens=700,
#         )

#     # Pass 1: model + deterministic mapping
#     raw1 = {}
#     try:
#         resp1 = _call(PROMPT_4FIELDS)
#         raw1 = json.loads(_strip_fences(_response_text(resp1)))
#     except Exception:
#         raw1 = {}

#     evidence = "\n".join([text_1_2, text_all, json.dumps(raw1, ensure_ascii=False)])
#     result = _deterministic_map(evidence, raw1)

#     # Retry once if too many nulls even though cues exist
#     if _should_retry(result, evidence):
#         raw2 = {}
#         try:
#             resp2 = _call(PROMPT_REPAIR)
#             raw2 = json.loads(_strip_fences(_response_text(resp2)))
#         except Exception:
#             raw2 = {}

#         evidence2 = "\n".join([text_1_2, text_all, json.dumps(raw2, ensure_ascii=False)])
#         result = _deterministic_map(evidence2, raw2)

#     # Return ONLY 4 fields
#     return {
#         "market": result.get("market"),
#         "category": result.get("category"),
#         "fabric_type": result.get("fabric_type"),
#         "buyer_design_no": result.get("buyer_design_no"),
#     }


# import io
# import json
# import re
# from typing import Dict, Any, Optional

# import pdfplumber
# from fastapi import UploadFile

# from app.core.openai_client import client
# from app.services.mappings import (
#     detect_buyer_design_no,
#     detect_market_no_null,
#     detect_category_human,
#     detect_fabric_type,
#     sanitize_fabric_type,
#     sanitize_category,
#     sanitize_market,
#     ALLOWED_FABRIC_TYPES,
# )


# def _pdf_text(file_bytes: bytes, pages: int) -> str:
#     parts = []
#     with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
#         for i in range(min(pages, len(pdf.pages))):
#             parts.append(pdf.pages[i].extract_text() or "")
#     return "\n".join(parts)


# def _strip_fences(s: str) -> str:
#     s = (s or "").strip()
#     if s.startswith("```"):
#         lines = s.splitlines()
#         if lines and lines[0].startswith("```"):
#             lines = lines[1:]
#         if lines and lines[-1].startswith("```"):
#             lines = lines[:-1]
#         s = "\n".join(lines).strip()
#     return s


# def _response_text(resp) -> str:
#     if hasattr(resp, "output_text") and resp.output_text:
#         return resp.output_text
#     return resp.output[0].content[0].text


# PROMPT_EXTRACT = r"""
# Extract fields from the attached garment techpack PDF.

# Return ONLY valid JSON with EXACTLY these keys:
# {
#   "market": "Men/Women/Boys/Girls/Infant/Boys and Girls/Unisex or null",
#   "category": "TEE SHIRT/TOPS/PANTS/JEANS/LOOSE JEANS/SWEAT SHIRT/HOODIE/SWEAT SHORT/SHORTS/JUMPER/SWEATER/DRESS/SKIRT/LEGGINGS/TANK TOP/BIKINI/CAP/OTHER or null",
#   "fabric_type": "Knit/Woven/Denim/Sweater/Non-woven or null",
#   "buyer_design_no": "string or null"
# }

# CRITICAL:
# - fabric_type MUST be ONLY the enum value (Knit/Woven/Denim/Sweater/Non-woven). Never output composition.
# - Determine category primarily from PAGE 1 identity (Class/Product Type/Style Description).
# - Do not classify CAP from trims like "cap rivet/end cap".
# - Hoodie ONLY if PAGE 1 spec/tech text says hood/hooded/hoodie.
# - Funnel neck/stand collar + zip-up => SWEAT SHIRT.

# Return JSON only.
# """

# PROMPT_REPAIR = r"""
# Return ONLY JSON:
# {
#   "market": "... or null",
#   "category": "... or null",
#   "fabric_type": "... or null",
#   "buyer_design_no": "... or null"
# }

# Look again at PAGE 1.
# - Provide the best category from Class/Product Type/Description.
# - fabric_type must be ONLY: Knit/Woven/Denim/Sweater/Non-woven (no composition).
# Return JSON only.
# """


# def _should_retry(result: Dict[str, Any], evidence: str) -> bool:
#     nulls = sum(1 for k in ("category", "fabric_type", "buyer_design_no") if not result.get(k))
#     if nulls <= 1:
#         return False
#     t = evidence.lower()
#     return bool(re.search(r"\bstyle\b|\bclass\b|\bproduct\b|\bfabric\b|\binterlock\b|\bloopback\b|\bdenim\b", t))


# def _deterministic_map(
#     header_text: str,
#     full_text: str,
#     model_json: Optional[Dict[str, Any]] = None
# ) -> Dict[str, Any]:
#     model_json = model_json or {}

#     # buyer_design_no: use full evidence
#     evidence = header_text + "\n" + full_text
#     buyer = model_json.get("buyer_design_no") or detect_buyer_design_no(evidence)

#     # market: never null
#     model_market = sanitize_market(model_json.get("market"))
#     market = model_market or detect_market_no_null(evidence)

#     # category: HEADER-FIRST human logic (this is what fixes your CAP bug)
#     category = detect_category_human(header_text, full_text)
#     model_cat = sanitize_category(model_json.get("category"))
#     if (category is None or category == "OTHER") and model_cat:
#         category = model_cat

#     # fabric_type: ENUM ONLY
#     model_fab = sanitize_fabric_type(model_json.get("fabric_type"))
#     fabric = model_fab or detect_fabric_type(evidence)

#     return {
#         "market": market,
#         "category": category,
#         "fabric_type": fabric,
#         "buyer_design_no": buyer,
#     }


# async def extract_techpack_data(pdf: UploadFile) -> Dict[str, Any]:
#     pdf.file.seek(0)
#     file_bytes = await pdf.read()

#     # Header identity zone: page 1 only (most important)
#     page1_text = _pdf_text(file_bytes, pages=1)

#     # Support text: first 2 pages + first 10 pages
#     text_1_2 = _pdf_text(file_bytes, pages=2)
#     text_all = _pdf_text(file_bytes, pages=10)

#     uploaded = client.files.create(
#         file=(pdf.filename, file_bytes, pdf.content_type or "application/pdf"),
#         purpose="user_data",
#     )

#     def _call(prompt: str):
#         return client.responses.create(
#             model="gpt-5.2",
#             input=[{
#                 "role": "user",
#                 "content": [
#                     {"type": "input_file", "file_id": uploaded.id},
#                     {"type": "input_text", "text": prompt},
#                 ],
#             }],
#             max_output_tokens=600,
#         )

#     # Pass 1: GPT structured extraction
#     raw1: Dict[str, Any] = {}
#     try:
#         resp1 = _call(PROMPT_EXTRACT)
#         raw1 = json.loads(_strip_fences(_response_text(resp1)))
#     except Exception:
#         raw1 = {}

#     # Deterministic map (header-first!)
#     full_text = "\n".join([text_1_2, text_all, json.dumps(raw1, ensure_ascii=False)])
#     result = _deterministic_map(page1_text, full_text, raw1)

#     # Retry once if needed
#     evidence_for_retry = page1_text + "\n" + full_text
#     if _should_retry(result, evidence_for_retry):
#         raw2: Dict[str, Any] = {}
#         try:
#             resp2 = _call(PROMPT_REPAIR)
#             raw2 = json.loads(_strip_fences(_response_text(resp2)))
#         except Exception:
#             raw2 = {}

#         full_text2 = "\n".join([text_1_2, text_all, json.dumps(raw2, ensure_ascii=False)])
#         result = _deterministic_map(page1_text, full_text2, raw2)

#     # Final guards
#     if not result.get("market"):
#         result["market"] = "Unisex"

#     if result.get("fabric_type") not in ALLOWED_FABRIC_TYPES:
#         # Force enum mapping if model returned composition text
#         result["fabric_type"] = detect_fabric_type(page1_text + "\n" + text_all)

#     return {
#         "market": result.get("market"),
#         "category": result.get("category"),
#         "fabric_type": result.get("fabric_type"),
#         "buyer_design_no": result.get("buyer_design_no"),
#     }


# import io
# import json
# import re
# from typing import Dict, Any

# import pdfplumber
# from fastapi import UploadFile

# from app.core.openai_client import client
# from app.services.mappings import (
#     detect_buyer_design_no,
#     detect_market_no_null,
#     detect_category_human,
#     detect_fabric_type,
#     sanitize_fabric_type,
#     sanitize_category,
#     sanitize_market,
#     ALLOWED_FABRIC_TYPES,
#     ALLOWED_CATEGORIES,
# )


# def _pdf_text(file_bytes: bytes, pages: int) -> str:
#     parts = []
#     with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
#         for i in range(min(pages, len(pdf.pages))):
#             parts.append(pdf.pages[i].extract_text() or "")
#     return "\n".join(parts)


# def _strip_fences(s: str) -> str:
#     s = (s or "").strip()
#     if s.startswith("```"):
#         lines = s.splitlines()
#         if lines and lines[0].startswith("```"):
#             lines = lines[1:]
#         if lines and lines[-1].startswith("```"):
#             lines = lines[:-1]
#         s = "\n".join(lines).strip()
#     return s


# def _response_text(resp) -> str:
#     if hasattr(resp, "output_text") and resp.output_text:
#         return resp.output_text
#     return resp.output[0].content[0].text


# def _clean_for_market(text: str) -> str:
#     """
#     Remove phrases that should NOT decide market (measurement/dummy/base patterns).
#     """
#     t = text or ""
#     t = re.sub(r"(?i).{0,120}\bdummy\s+men\b.{0,120}", " ", t)
#     t = re.sub(r"(?i).{0,120}\bmen['’]s\s+pants\s+base\b.{0,120}", " ", t)
#     t = re.sub(r"(?i).{0,120}\bquotation\s+package\b.{0,120}", " ", t)
#     return t


# PROMPT_EXTRACT = r"""
# Extract fields from the attached garment techpack PDF.

# Return ONLY valid JSON with EXACTLY these keys:
# {
#   "market": "Men/Women/Boys/Girls/Infant/Boys and Girls/Unisex or null",
#   "category": "TEE SHIRT/TOPS/PANTS/JEANS/LOOSE JEANS/SWEAT SHIRT/TURTLENECK SWEATSHIRT/HOODIE/SWEAT SHORT/SHORTS/JUMPER/SWEATER/DRESS/SKIRT/LEGGINGS/TANK TOP/BIKINI/CAP/JACKET/ZIP-UP JACKET/OTHER or null",
#   "fabric_type": "Knit/Woven/Denim/Sweater/Non-woven or null",
#   "buyer_design_no": "string or null"
# }

# CRITICAL (buyer_design_no only):
# - buyer_design_no MUST be taken ONLY from the VALUE after one of these labels on the cover/identity area (page 1 preferred):
#   Style # / Style No / Style Number / Style Code / Buyer design no / Design Ref No / Style Reference / STYLE REF / STYLE NAME.
# - Do NOT return BOM/material codes (e.g., fabric codes like ND-9253) or material tables.
# - Do NOT return season/department/designer headers or names.
# - Do NOT return table/document headers (Quotation Package, Inches, POM, Tol(+/-), Review Comment).
# - If the same line continues with SIZE/SEASON/etc, return ONLY the ID part.

# Return JSON only.
# """


# def _buyer_is_junk(v: Any) -> bool:
#     s = (v or "").strip()
#     if not s:
#         return True
#     if re.search(r"(quotation\s+package|inches|pom|tol|review\s+comment|actual\s+diff|measurement\s*chart)", s, re.I):
#         return True
#     if re.search(r"\b(fbc|material|pocketing|shell|lining|trim)\b", s, re.I):
#         return True
#     if re.search(r"\b(aw|ss|fw)\s*\d{2}(\s*-\s*\d{2})?\b", s, re.I):
#         return True
#     if re.search(r"\bprinted\s+tees?\b", s, re.I):
#         return True
#     if re.search(r"\b[A-Z][a-z]+\s+[A-Z][a-z]+", s) and len(s.split()) >= 4:
#         return True
#     return False


# def _deterministic_map(page1_text: str, full_text: str, model_json: Dict[str, Any]) -> Dict[str, Any]:
#     evidence = page1_text + "\n" + full_text

#     # ✅ buyer_design_no: PAGE 1 ONLY (prevents BOM code leakage)
#     buyer = detect_buyer_design_no(page1_text)
#     if not buyer:
#         # only then consider model's value (still guarded)
#         buyer = model_json.get("buyer_design_no")
#         if _buyer_is_junk(buyer):
#             buyer = None

#     # ✅ market: never null, but cleaned from dummy/base phrases
#     evidence_for_market = _clean_for_market(evidence)
#     market = sanitize_market(model_json.get("market")) or detect_market_no_null(evidence_for_market)
#     if not market:
#         market = "Unisex"

#     # ✅ category: identity-first deterministic rules
#     category = detect_category_human(page1_text, full_text)
#     model_cat = sanitize_category(model_json.get("category"))
#     if (not category or category == "OTHER") and model_cat:
#         category = model_cat
#     if category not in ALLOWED_CATEGORIES:
#         category = "OTHER"

#     # ✅ fabric: enum family only
#     fabric = sanitize_fabric_type(model_json.get("fabric_type")) or detect_fabric_type(evidence)
#     if fabric and fabric not in ALLOWED_FABRIC_TYPES:
#         fabric = None

#     return {
#         "market": market,
#         "category": category,
#         "fabric_type": fabric,
#         "buyer_design_no": buyer,
#     }


# async def extract_techpack_data(pdf: UploadFile) -> Dict[str, Any]:
#     pdf.file.seek(0)
#     file_bytes = await pdf.read()

#     page1_text = _pdf_text(file_bytes, pages=1)
#     text_all = _pdf_text(file_bytes, pages=10)

#     uploaded = client.files.create(
#         file=(pdf.filename, file_bytes, pdf.content_type or "application/pdf"),
#         purpose="user_data",
#     )

#     resp = client.responses.create(
#         model="gpt-5.2",
#         input=[{
#             "role": "user",
#             "content": [
#                 {"type": "input_file", "file_id": uploaded.id},
#                 {"type": "input_text", "text": PROMPT_EXTRACT},
#             ],
#         }],
#         max_output_tokens=700,
#     )

#     raw: Dict[str, Any] = {}
#     try:
#         raw = json.loads(_strip_fences(_response_text(resp)))
#     except Exception:
#         raw = {}

#     full_text = "\n".join([text_all, json.dumps(raw, ensure_ascii=False)])
#     result = _deterministic_map(page1_text, full_text, raw)

#     # final buyer guard: if model gave junk, keep None rather than wrong
#     if _buyer_is_junk(result.get("buyer_design_no")):
#         result["buyer_design_no"] = detect_buyer_design_no(page1_text)

#     # ✅ FINAL OUTPUT: ONLY 4 FIELDS
#     return {
#         "market": result.get("market"),
#         "category": result.get("category"),
#         "fabric_type": result.get("fabric_type"),
#         "buyer_design_no": result.get("buyer_design_no"),
#     }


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
