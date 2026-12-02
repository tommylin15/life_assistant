"""程式化 Gemini API 探索呼叫與批次執行指令修正建議產生器。"""
import json
import logging
import os
import re
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

DEFAULT_BATCH_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_THINKING_LEVEL = "low"
GEMINI_GENERATE_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_MODELS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"

# 永遠排除非通用文字/探索的專用模型（影音、向量、機器人等）
_NON_TEXT_MODEL_TOKENS = (
    "image",
    "tts",
    "audio",
    "video",
    "omni",
    "embedding",
    "aqa",
    "robotics",
    "custom",
    "tuned",
    "banana",
)

# 自動選型額外排除實驗性或 Lite 模型
_EXCLUDED_MODEL_TOKENS = _NON_TEXT_MODEL_TOKENS + (
    "lite",
    "preview",
    "exp",
    "experimental",
)

_FALLBACK_ADMIN_MODELS = [
    {"id": "gemini-4-hydrogen", "display_name": "Gemini 4 Hydrogen", "is_lite": False},
    {"id": "gemini-4-argon", "display_name": "Gemini 4 Argon", "is_lite": False},
    {"id": "gemini-4-carbon", "display_name": "Gemini 4 Carbon", "is_lite": False},
    {"id": "gemini-4-neon", "display_name": "Gemini 4 Neon", "is_lite": False},
    {"id": "gemini-3.8-flash", "display_name": "Gemini 3.8 Flash", "is_lite": False},
    {"id": "gemini-3.8-flash-lite", "display_name": "Gemini 3.8 Flash-Lite", "is_lite": True},
    {"id": "gemini-3.1-flash-lite", "display_name": "Gemini 3.1 Flash-Lite", "is_lite": True},
]

# Gemini 4 同代模型優先序（兼顧準確度與成本：hydrogen 優先於 argon / carbon / neon）
_GEMINI4_FAMILY_RANK = {
    "hydrogen": 40,
    "argon": 30,
    "carbon": 20,
    "neon": 10,
}


def extract_gemini_key_from_bundle(raw: str) -> str:
    """從 GEMINI_KEY_BUNDLE 內容（JSON 物件/陣列、dotenv 或純字串）安全擷取 Gemini API Key。"""
    text = (raw or "").strip()
    if not text:
        return ""

    # 1. 嘗試解析 JSON（物件或陣列）
    if text[0] in ("{", "["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                for field in ("GEMINI_API_KEY", "gemini_api_key", "api_key", "key", "default", "primary"):
                    val = parsed.get(field)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
                keys_val = parsed.get("keys")
                if isinstance(keys_val, list):
                    for item in keys_val:
                        if isinstance(item, str) and item.strip():
                            return item.strip()
                if isinstance(keys_val, dict):
                    for val in keys_val.values():
                        if isinstance(val, str) and val.strip():
                            return val.strip()
                # 若鍵名非預期，退回找第一個非空字串值
                for val in parsed.values():
                    if isinstance(val, str) and val.strip():
                        return val.strip()
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, str) and item.strip():
                        return item.strip()
        except Exception:
            pass

    # 2. 嘗試解析 dotenv / KEY=VALUE 格式
    if "=" in text and ("\n" in text or text.split("=", 1)[0].strip().replace("_", "").isalnum()):
        first_valid = ""
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if not v:
                continue
            if k in ("GEMINI_API_KEY", "gemini_api_key", "api_key", "key"):
                return v
            if not first_valid:
                first_valid = v
        if first_valid:
            return first_valid

    # 3. 純字串直接作為 API Key
    return text.strip().strip('"').strip("'")


def _resolve_gemini_api_key() -> str:
    # 優先讀取 GCP Secret Manager 掛載之 GEMINI_KEY_BUNDLE（絕不輸出原文至 log）
    bundle_raw = os.environ.get("GEMINI_KEY_BUNDLE", "")
    from_bundle = extract_gemini_key_from_bundle(bundle_raw)
    if from_bundle:
        return from_bundle
    return (settings.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")).strip()


def _model_sort_key(model_id: str) -> tuple[int, int, int, str]:
    """為穩定、非 lite 的 Gemini 模型計算版本排序鍵（越大越優先）。"""
    low = model_id.lower()
    # Gemini 4 系列（例如 gemini-4-hydrogen）
    m4 = re.match(r"^gemini-4-([a-z]+)(?:-(\d+))?$", low)
    if m4:
        family = m4.group(1)
        rev = int(m4.group(2) or 0)
        return (4, _GEMINI4_FAMILY_RANK.get(family, 5), rev, low)

    # Gemini 3.x / 2.x 系列（例如 gemini-3.8-flash）
    mv = re.match(r"^gemini-(\d+)(?:\.(\d+))?-(flash|pro)(?:-(\d+))?$", low)
    if mv:
        major = int(mv.group(1))
        minor = int(mv.group(2) or 0)
        tier = 20 if mv.group(3) == "flash" else 10
        rev = int(mv.group(4) or 0)
        return (major, minor * 100 + tier, rev, low)

    return (0, 0, 0, low)


def select_latest_stable_non_lite_model(models: list[dict[str, Any]]) -> str:
    """從 /v1beta/models 回傳清單中，挑選最新穩定、支援 generateContent 且非 lite 的模型。"""
    candidates: list[str] = []
    for entry in models:
        if not isinstance(entry, dict):
            continue
        methods = entry.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        raw_name = str(entry.get("name") or "").strip()
        model_id = raw_name.removeprefix("models/").strip()
        if not model_id:
            continue
        low = model_id.lower()
        if not low.startswith("gemini-"):
            continue
        if any(token in low for token in _EXCLUDED_MODEL_TOKENS):
            continue
        # 排除已公告淘汰的 2.5-flash / 2.5-pro
        if low in ("gemini-2.5-flash", "gemini-2.5-pro"):
            continue
        candidates.append(model_id)

    if not candidates:
        return DEFAULT_BATCH_GEMINI_MODEL

    candidates.sort(key=_model_sort_key, reverse=True)
    return candidates[0]


async def discover_latest_gemini_model(api_key: str, *, timeout_seconds: float = 15.0) -> str:
    """查詢 Gemini /v1beta/models 並自動挑選最新穩定、非 lite 的 generateContent 模型。"""
    if not api_key:
        return DEFAULT_BATCH_GEMINI_MODEL
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.get(
                GEMINI_MODELS_ENDPOINT,
                headers={"x-goog-api-key": api_key},
                params={"pageSize": 1000},
            )
        if resp.status_code != 200:
            logger.warning("Gemini models discovery failed status=%s, fallback=%s", resp.status_code, DEFAULT_BATCH_GEMINI_MODEL)
            return DEFAULT_BATCH_GEMINI_MODEL
        models = resp.json().get("models") or []
        selected = select_latest_stable_non_lite_model(models)
        logger.info("Auto-selected Gemini batch model: %s", selected)
        return selected
    except Exception as exc:
        logger.warning("Gemini models discovery error=%s, fallback=%s", exc, DEFAULT_BATCH_GEMINI_MODEL)
        return DEFAULT_BATCH_GEMINI_MODEL


def build_selectable_gemini_models(models: list[dict[str, Any]]) -> dict[str, Any]:
    """整理供 Admin 選用的 Gemini generateContent 模型清單（含穩定版與 Lite 版）與系統自動推薦值。"""
    auto_model = select_latest_stable_non_lite_model(models)
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in models:
        if not isinstance(entry, dict):
            continue
        methods = entry.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        raw_name = str(entry.get("name") or "").strip()
        model_id = raw_name.removeprefix("models/").strip()
        if not model_id or model_id in seen:
            continue
        low = model_id.lower()
        if not low.startswith("gemini-"):
            continue
        if any(token in low for token in _NON_TEXT_MODEL_TOKENS):
            continue
        if any(token in low for token in ("exp", "experimental")):
            continue
        if low in ("gemini-2.5-flash", "gemini-2.5-pro"):
            continue
        seen.add(model_id)
        items.append(
            {
                "id": model_id,
                "display_name": str(entry.get("displayName") or model_id).strip(),
                "is_lite": "lite" in low,
                "is_auto_recommended": model_id == auto_model,
            }
        )

    items.sort(
        key=lambda m: (
            1 if m["is_auto_recommended"] else 0,
            0 if m["is_lite"] else 1,
            _model_sort_key(m["id"].replace("-lite", "")),
            m["id"],
        ),
        reverse=True,
    )
    return {
        "auto_recommended_model": auto_model,
        "models": items,
    }


async def list_available_gemini_models(*, timeout_seconds: float = 10.0) -> dict[str, Any]:
    """查詢目前可用於批次探索的 Gemini API 模型清單，失敗時回傳安全預設清單。"""
    api_key = _resolve_gemini_api_key()
    if api_key:
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.get(
                    GEMINI_MODELS_ENDPOINT,
                    headers={"x-goog-api-key": api_key},
                    params={"pageSize": 1000},
                )
            if resp.status_code == 200:
                parsed = build_selectable_gemini_models(resp.json().get("models") or [])
                if parsed["models"]:
                    return {**parsed, "source": "live"}
        except Exception as exc:
            logger.warning("Gemini models list fetch failed: %s", exc)

    fallback = [
        {**m, "is_auto_recommended": m["id"] == DEFAULT_BATCH_GEMINI_MODEL}
        for m in _FALLBACK_ADMIN_MODELS
    ]
    return {
        "auto_recommended_model": DEFAULT_BATCH_GEMINI_MODEL,
        "models": fallback,
        "source": "fallback",
    }


async def _resolve_model(api_key: str, model: str | None = None) -> str:
    explicit = (model or os.environ.get("BATCH_GEMINI_MODEL", "")).strip()
    if explicit:
        return explicit
    return await discover_latest_gemini_model(api_key)


def _extract_json_array(raw_text: str) -> list[dict[str, Any]]:
    """從 Gemini 回應文字中安全萃取 JSON 陣列（容錯處理 markdown code fence）。"""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("empty_ai_response")

    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("json_array_not_found")
        parsed = json.loads(text[start : end + 1])

    if not isinstance(parsed, list):
        raise ValueError("expected_json_array")
    return [item for item in parsed if isinstance(item, dict)]


async def run_grounded_json_discovery(
    *,
    system_prompt: str,
    user_prompt: str,
    model: str | None = None,
    thinking_level: str | None = None,
    use_google_search: bool = True,
    timeout_seconds: float = 90.0,
) -> dict[str, Any]:
    """呼叫 Gemini API（可啟用 Google Search Grounding）並解析為結構化 JSON 陣列。"""
    api_key = _resolve_gemini_api_key()
    if not api_key:
        return {
            "ok": False,
            "error": "missing_gemini_api_key",
            "items": [],
            "model": model or DEFAULT_BATCH_GEMINI_MODEL,
            "raw_text": "",
        }

    resolved_model = await _resolve_model(api_key, model)
    resolved_thinking = (
        thinking_level
        or os.environ.get("BATCH_GEMINI_THINKING_LEVEL", "").strip()
        or DEFAULT_THINKING_LEVEL
    ).lower()

    generation_config: dict[str, Any] = {"temperature": 0.1}
    if resolved_model.lower().startswith(("gemini-4", "gemini-3")):
        generation_config["thinkingConfig"] = {"thinkingLevel": resolved_thinking}

    payload: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": generation_config,
    }
    if use_google_search:
        payload["tools"] = [{"google_search": {}}]

    url = GEMINI_GENERATE_ENDPOINT.format(model=resolved_model)
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
            )
    except httpx.HTTPError as exc:
        logger.warning("Gemini discovery HTTP error: %s", exc)
        return {
            "ok": False,
            "error": f"gemini_http_error:{type(exc).__name__}",
            "items": [],
            "model": resolved_model,
            "raw_text": "",
        }

    if resp.status_code != 200:
        logger.warning("Gemini discovery status=%s body=%s", resp.status_code, resp.text[:300])
        return {
            "ok": False,
            "error": f"gemini_status_{resp.status_code}",
            "items": [],
            "model": resolved_model,
            "raw_text": resp.text[:500],
        }

    try:
        data = resp.json()
        candidates = data.get("candidates") or []
        parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
        raw_text = "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
        items = _extract_json_array(raw_text)
    except Exception as exc:
        logger.warning("Gemini discovery parse failed: %s", exc)
        return {
            "ok": False,
            "error": f"gemini_parse_error:{exc}",
            "items": [],
            "model": resolved_model,
            "raw_text": resp.text[:500],
        }

    return {
        "ok": True,
        "error": None,
        "items": items,
        "model": resolved_model,
        "raw_text": raw_text,
    }


def _deterministic_prompt_suggestions(
    *,
    batch_type: str,
    run_metrics: dict[str, Any],
    blocked_sources: list[dict[str, Any]],
    parse_errors: list[str],
) -> list[dict[str, Any]]:
    """依據實際阻擋、解析失敗與探索產出異常，產生確定性基礎指令修正建議。"""
    suggestions: list[dict[str, Any]] = []

    # 1. 有來源即使透過台灣 Proxy 仍被阻擋
    if blocked_sources:
        domains = sorted({str(b.get("domain", "")).strip() for b in blocked_sources if b.get("domain")})
        suggestions.append(
            {
                "title": f"針對 {len(domains)} 個被阻擋來源調整探索指令",
                "reason": "部分目標網域即使透過台灣 Proxy 仍回傳阻擋或逾時，建議在 AI 指令中排除或改用替代公開來源。",
                "suggested_instruction": (
                    f"針對以下連續失敗或受 WAF 阻擋網域（{', '.join(domains)}），"
                    "請改優先搜尋該單位官方 Facebook 粉專、文化部／縣市政府新聞稿或公開開放資料頁作為替代來源，避免對封鎖網域重複試探。"
                ),
                "affected_domains": domains,
            }
        )

    # 2. 解析或欄位驗證錯誤過多
    if parse_errors:
        sample_err = "; ".join(parse_errors[:3])
        suggestions.append(
            {
                "title": "補強 AI 結構化 JSON 欄位驗證規範",
                "reason": f"本次有 {len(parse_errors)} 筆資料因格式或欄位驗證未通過（範例：{sample_err}）。",
                "suggested_instruction": (
                    "請在指令最後再次強調：必須僅輸出純 JSON 陣列，且不得包含註解、缺漏必填欄位，"
                    "日期必須嚴格使用 YYYY-MM-DD（或 ISO8601 +08:00），未知欄位一律填 null。"
                ),
                "affected_domains": [],
            }
        )

    # 3. 探索日有執行 AI 搜尋卻完全沒有新增項目
    if run_metrics.get("discovery_ran") and run_metrics.get("new_items_count", 0) == 0 and not run_metrics.get("ai_error"):
        label = "雙北美食優惠" if batch_type == "food_discounts" else "台灣官方活動"
        suggestions.append(
            {
                "title": f"{label}探索日新增為 0，建議擴大搜尋關鍵字與來源",
                "reason": "本次排程已執行 AI 探索，但未產生任何新入庫資料（可能查詢詞過窄或與既有資料重複）。",
                "suggested_instruction": (
                    "建議在指令中新增當月節慶檔期關鍵字、週年慶／新開幕優惠，或擴展至商圈協會與捷運站周邊品牌官方公告。"
                ),
                "affected_domains": [],
            }
        )

    return suggestions


async def generate_prompt_suggestions(
    *,
    batch_type: str,
    current_prompt: str,
    run_metrics: dict[str, Any],
    blocked_sources: list[dict[str, Any]],
    parse_errors: list[str],
    enable_ai_refine: bool = True,
) -> list[dict[str, Any]]:
    """分析本次批次執行狀況並產生「新建議的 AI 執行指令」清單。"""
    base_suggestions = _deterministic_prompt_suggestions(
        batch_type=batch_type,
        run_metrics=run_metrics,
        blocked_sources=blocked_sources,
        parse_errors=parse_errors,
    )
    if not base_suggestions:
        return []

    if not enable_ai_refine or not _resolve_gemini_api_key():
        return base_suggestions

    # 有設定 GEMINI_API_KEY 時，嘗試請 Gemini 產生更貼合目前指令全文的具體修改建議
    refine_sys = (
        "你是自動化批次排程的 Prompt 維運工程師。請根據執行結果、被阻擋來源與目前完整 AI 指令，"
        "產出 1 到 3 筆具體可執行的『AI 執行指令修正建議』，僅回傳 JSON 陣列，"
        "每個物件包含 title, reason, suggested_instruction, affected_domains (字串陣列)。"
    )
    refine_user = json.dumps(
        {
            "batch_type": batch_type,
            "run_metrics": run_metrics,
            "blocked_sources": blocked_sources[:15],
            "parse_errors": parse_errors[:10],
            "current_prompt_excerpt": current_prompt[:2500],
        },
        ensure_ascii=False,
    )
    ai_res = await run_grounded_json_discovery(
        system_prompt=refine_sys,
        user_prompt=refine_user,
        use_google_search=False,
        timeout_seconds=45.0,
    )
    if ai_res["ok"] and ai_res["items"]:
        cleaned: list[dict[str, Any]] = []
        for item in ai_res["items"][:3]:
            title = str(item.get("title") or "").strip()
            reason = str(item.get("reason") or "").strip()
            instruction = str(item.get("suggested_instruction") or "").strip()
            domains = [str(d).strip() for d in (item.get("affected_domains") or []) if str(d).strip()]
            if title and instruction:
                cleaned.append(
                    {
                        "title": title,
                        "reason": reason or "AI 依據本次執行異常自動歸納",
                        "suggested_instruction": instruction,
                        "affected_domains": domains,
                    }
                )
        if cleaned:
            return cleaned

    return base_suggestions
