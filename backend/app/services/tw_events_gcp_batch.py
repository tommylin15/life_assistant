"""台灣官方活動 GCP DB-First 每日批次服務（淘汰 Excel 與 rclone，支援完整官網清單與 ZIP/XLSX/CSV/JSON 記憶體解析）。"""
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import io
import json
import logging
from pathlib import Path
import re
from typing import Any, Optional
from urllib.parse import urljoin
import uuid
import xml.etree.ElementTree as ET
import zipfile

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.curated import identity
from app.models.batch_report import BatchRunReport
from app.models.curated import CuratedActivity
from app.models.execution_log import ExecutionLog
from app.services.batch_ai_client import generate_prompt_suggestions, run_grounded_json_discovery
from app.services.batch_prompts import get_active_prompt
from app.services.curated_dedup import find_canonical_parent
from app.services.curated_handoff import BUSINESS_FIELDS, HandoffItem
from app.services.tw_request_router import TWRequestRouter

logger = logging.getLogger(__name__)
TAIPEI = timezone(timedelta(hours=8))
_SOURCES_JSON_PATH = Path(__file__).resolve().parents[1] / "data" / "tw_official_event_sources.json"
_XLSX_NS = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

_FALLBACK_EVENT_SOURCES: list[dict[str, str]] = [
    {"source_key": "culture-detail", "name": "文化部全國藝文活動", "url": "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=all", "category": "官方開放資料", "priority": "P0", "format": "json"},
    {"source_key": "tdx-tourism-json", "name": "交通部觀光署觀光活動", "url": "https://media.taiwan.net.tw/XMLReleaseALL_public/activity_C_f.json", "category": "官方開放資料", "priority": "P0", "format": "json"},
    {"source_key": "taipei-culture", "name": "臺北市政府文化局", "url": "https://culture.gov.taipei/", "category": "地方政府", "priority": "P0", "format": "auto"},
    {"source_key": "ntpc-culture", "name": "新北市政府文化局", "url": "https://www.culture.ntpc.gov.tw/", "category": "地方政府", "priority": "P0", "format": "auto"},
]


def load_official_event_sources() -> list[dict[str, str]]:
    """從打包之 JSON 檔載入完整台灣指定官網來源清單。"""
    if _SOURCES_JSON_PATH.exists():
        try:
            payload = json.loads(_SOURCES_JSON_PATH.read_text(encoding="utf-8"))
            items = payload.get("sources") or []
            if isinstance(items, list) and items:
                return items
        except Exception as exc:
            logger.warning("Failed to load tw_official_event_sources.json: %s", exc)
    return list(_FALLBACK_EVENT_SOURCES)


OFFICIAL_EVENT_SOURCES: list[dict[str, str]] = load_official_event_sources()


def _canonical_event_hash(item: HandoffItem) -> str:
    payload = item.model_dump(mode="json", exclude={"handoff_updated_at_tpe"})
    filtered = {k: payload.get(k) for k in BUSINESS_FIELDS}
    raw = json.dumps(filtered, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _to_decimal_or_none(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp950", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_xlsx_bytes(raw: bytes, max_rows: int = 30, max_chars: int = 600) -> tuple[int, str]:
    """使用標準庫 zipfile + ElementTree 在記憶體內解析 .xlsx 內容，不依賴 openpyxl 與磁碟。"""
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        sst: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sst_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sst_root.findall("main:si", _XLSX_NS):
                sst.append("".join(t.text or "" for t in si.findall(".//main:t", _XLSX_NS)))

        sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_names:
            return 0, ""

        total_rows = 0
        lines: list[str] = []
        for sname in sheet_names[:2]:
            root = ET.fromstring(zf.read(sname))
            rows = root.findall(".//main:row", _XLSX_NS)
            for row in rows:
                vals: list[str] = []
                for cell in row.findall("main:c", _XLSX_NS):
                    ctype = cell.attrib.get("t")
                    v_node = cell.find("main:v", _XLSX_NS)
                    if v_node is None:
                        is_node = cell.find("main:is", _XLSX_NS)
                        val = "".join(t.text or "" for t in is_node.findall(".//main:t", _XLSX_NS)) if is_node is not None else ""
                    elif ctype == "s" and v_node.text is not None:
                        idx = int(v_node.text)
                        val = sst[idx] if idx < len(sst) else v_node.text
                    else:
                        val = v_node.text or ""
                    if val.strip():
                        vals.append(val.strip())
                if vals:
                    total_rows += 1
                    if len(lines) < max_rows:
                        lines.append(" | ".join(vals[:8]))

        return max(0, total_rows - 1), " ; ".join(lines)[:max_chars]


def _parse_csv_bytes(raw: bytes, max_rows: int = 20, max_chars: int = 600) -> tuple[int, str]:
    text = _decode_bytes(raw)
    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if any(c.strip() for c in r)]
    lines = [" | ".join(c.strip() for c in r[:8] if c.strip()) for r in rows[:max_rows]]
    return max(0, len(rows) - 1), " ; ".join(lines)[:max_chars]


def _parse_json_bytes(raw: bytes, max_items: int = 12, max_chars: int = 600) -> tuple[int, str]:
    data = json.loads(_decode_bytes(raw))
    items: list[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        # 支援觀光署 XML_Head.Infos.Info 結構與一般 records/data/items 鍵
        if isinstance(data.get("XML_Head"), dict):
            infos = (data["XML_Head"].get("Infos") or {}).get("Info")
            if isinstance(infos, list):
                items = infos
        if not items:
            for key in ("items", "data", "records", "results", "events"):
                if isinstance(data.get(key), list):
                    items = data[key]
                    break
        if not items:
            items = [data]

    summaries: list[str] = []
    for entry in items[:max_items]:
        if isinstance(entry, dict):
            compact = {
                k: entry[k]
                for k in ("title", "Name", "name", "showName", "startDate", "Start", "endDate", "End", "location", "Add", "showInfo")
                if k in entry and entry[k]
            }
            summaries.append(json.dumps(compact or dict(list(entry.items())[:5]), ensure_ascii=False))
        else:
            summaries.append(str(entry)[:120])
    return len(items), " ; ".join(summaries)[:max_chars]


def _find_download_links_in_html(base_url: str, html_text: str) -> list[str]:
    matches = re.findall(r"""href\s*=\s*["']([^"']+\.(?:xlsx|csv|zip|json)(?:\?[^"']*)?)["']""", html_text, flags=re.IGNORECASE)
    links: list[str] = []
    for href in matches:
        full = urljoin(base_url, href)
        if full.startswith(("http://", "https://")) and full not in links:
            links.append(full)
    return links[:2]


def extract_source_payload_summary(
    url: str,
    content_bytes: bytes,
    content_type: str = "",
    *,
    max_chars: int = 600,
) -> dict[str, Any]:
    """依內容型態於記憶體內解析 JSON / XLSX / CSV / ZIP 或 HTML 網頁摘要。"""
    low_url = url.lower().split("?")[0]
    low_ct = (content_type or "").lower()
    is_pk = content_bytes.startswith(b"PK\x03\x04")

    # 1. ZIP 或 XLSX
    if is_pk or low_url.endswith((".xlsx", ".zip")) or "spreadsheetml" in low_ct or "zip" in low_ct:
        if is_pk:
            with zipfile.ZipFile(io.BytesIO(content_bytes)) as zf:
                names = zf.namelist()
                if "xl/workbook.xml" in names or low_url.endswith(".xlsx"):
                    count, summary = _parse_xlsx_bytes(content_bytes, max_chars=max_chars)
                    return {"format": "xlsx", "records_extracted": count, "summary": summary}

                # 一般 ZIP 壓縮檔：優先讀取內含的 json / csv / xlsx
                total_count = 0
                parts: list[str] = []
                for inner in names[:5]:
                    if inner.endswith("/"):
                        continue
                    inner_bytes = zf.read(inner)
                    low_inner = inner.lower()
                    if low_inner.endswith(".json"):
                        c, s = _parse_json_bytes(inner_bytes, max_chars=max_chars)
                    elif low_inner.endswith(".csv"):
                        c, s = _parse_csv_bytes(inner_bytes, max_chars=max_chars)
                    elif low_inner.endswith(".xlsx"):
                        c, s = _parse_xlsx_bytes(inner_bytes, max_chars=max_chars)
                    else:
                        c, s = 0, _decode_bytes(inner_bytes)[:200]
                    total_count += c
                    if s:
                        parts.append(f"[{inner}] {s}")
                return {
                    "format": "zip",
                    "records_extracted": total_count,
                    "summary": " | ".join(parts)[:max_chars],
                }

    # 2. JSON
    if low_url.endswith(".json") or "json" in low_ct or content_bytes.lstrip().startswith((b"[", b"{")):
        try:
            count, summary = _parse_json_bytes(content_bytes, max_chars=max_chars)
            return {"format": "json", "records_extracted": count, "summary": summary}
        except Exception:
            pass

    # 3. CSV
    if low_url.endswith(".csv") or "text/csv" in low_ct:
        count, summary = _parse_csv_bytes(content_bytes, max_chars=max_chars)
        return {"format": "csv", "records_extracted": count, "summary": summary}

    # 4. HTML / 純文字
    decoded = _decode_bytes(content_bytes)
    cleaned = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>", " ", decoded, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()[:max_chars]
    attachment_links = _find_download_links_in_html(url, decoded)
    return {
        "format": "html",
        "records_extracted": 0,
        "summary": cleaned,
        "attachment_links": attachment_links,
    }


async def run_tw_events_gcp_batch(
    db: AsyncSession,
    *,
    run_date: Optional[date] = None,
    force_discovery: bool = False,
    dry_run: bool = False,
    trigger_source: str = "cloud_scheduler",
    router: Optional[TWRequestRouter] = None,
    sources: Optional[list[dict[str, str]]] = None,
    discovery_runner=run_grounded_json_discovery,
) -> BatchRunReport:
    """執行台灣活動 GCP DB-First 每日批次，並產出 BatchRunReport（含完整官網抓取與檔案下載解析統計）。"""
    started_at = datetime.now(timezone.utc)
    target_date = run_date or datetime.now(TAIPEI).date()
    batch_id = f"TW-EVENTS-GCP-{target_date.strftime('%Y%m%d')}"
    req_router = router or TWRequestRouter()
    seed_sources = sources if sources is not None else OFFICIAL_EVENT_SOURCES

    active_prompt = await get_active_prompt(db, "tw_events")
    # 讀完設定後立即結束只讀交易，避免長耗時網路抓取與 AI 呼叫期間持有 DB 連線導致超時斷線
    await db.rollback()

    blocked_sources: list[dict[str, Any]] = []
    source_digests: list[dict[str, Any]] = []
    source_results: list[dict[str, Any]] = []
    format_stats: dict[str, int] = {}
    proxy_used_domains: list[str] = []

    # Step 1：依指定官網來源清單逐站抓取（遇海外封鎖自動走 shared-tw-proxy），並支援 ZIP/XLSX/CSV/JSON 下載解析
    for src in seed_sources:
        url = src["url"]
        src_name = src.get("name", url)
        src_key = src.get("source_key", "")
        resp, audit = req_router.fetch_with_audit(
            url,
            method="GET",
            direct_timeout=4.0,
            timeout=15.0,
            blocked_log=blocked_sources,
        )
        route_used = str(audit.get("route_used", "DIRECT"))
        if route_used == "TW_PROXY" and audit.get("domain"):
            proxy_used_domains.append(str(audit["domain"]))

        if resp is None or audit.get("blocked"):
            source_results.append(
                {
                    "source_key": src_key,
                    "name": src_name,
                    "url": url,
                    "format": src.get("format", "auto"),
                    "route_used": route_used,
                    "status": "BLOCKED",
                    "status_code": audit.get("status_code"),
                    "records_extracted": 0,
                    "error": audit.get("reason", "BLOCKED"),
                }
            )
            continue

        try:
            raw_bytes = getattr(resp, "content", None)
            if raw_bytes is None:
                raw_bytes = str(getattr(resp, "text", "")).encode("utf-8")
            resp_headers = getattr(resp, "headers", None) or {}
            ct = resp_headers.get("Content-Type", "") if hasattr(resp_headers, "get") else ""
            parsed = extract_source_payload_summary(url, raw_bytes, ct, max_chars=450)

            # 若網頁內含開放資料附件（xlsx/csv/zip/json），自動下載第一個附件並於記憶體解析
            attachment_links = parsed.get("attachment_links") or []
            if parsed["format"] == "html" and attachment_links:
                att_url = attachment_links[0]
                att_resp, att_audit = req_router.fetch_with_audit(
                    att_url,
                    method="GET",
                    direct_timeout=4.0,
                    timeout=20.0,
                    blocked_log=blocked_sources,
                )
                if att_resp is not None and not att_audit.get("blocked"):
                    att_bytes = getattr(att_resp, "content", None)
                    if att_bytes is None:
                        att_bytes = str(getattr(att_resp, "text", "")).encode("utf-8")
                    att_headers = getattr(att_resp, "headers", None) or {}
                    att_ct = att_headers.get("Content-Type", "") if hasattr(att_headers, "get") else ""
                    att_parsed = extract_source_payload_summary(att_url, att_bytes, att_ct, max_chars=450)
                    if att_parsed.get("summary"):
                        parsed = {
                            "format": att_parsed["format"],
                            "records_extracted": att_parsed["records_extracted"],
                            "summary": att_parsed["summary"],
                            "attachment_url": att_url,
                        }

            fmt = str(parsed.get("format", "html"))
            format_stats[fmt] = format_stats.get(fmt, 0) + 1
            rec_count = int(parsed.get("records_extracted") or 0)
            source_results.append(
                {
                    "source_key": src_key,
                    "name": src_name,
                    "url": parsed.get("attachment_url") or url,
                    "format": fmt,
                    "route_used": route_used,
                    "status": "OK",
                    "status_code": audit.get("status_code", 200),
                    "records_extracted": rec_count,
                    "error": "",
                }
            )
            source_digests.append(
                {
                    "name": src_name,
                    "url": parsed.get("attachment_url") or url,
                    "format": fmt,
                    "route_used": route_used,
                    "records_extracted": rec_count,
                    "excerpt": parsed.get("summary", ""),
                }
            )
        except Exception as exc:
            source_results.append(
                {
                    "source_key": src_key,
                    "name": src_name,
                    "url": url,
                    "format": src.get("format", "auto"),
                    "route_used": route_used,
                    "status": "PARSE_ERROR",
                    "status_code": audit.get("status_code"),
                    "records_extracted": 0,
                    "error": f"{type(exc).__name__}: {exc}"[:200],
                }
            )

    # Step 2：程式化呼叫 Gemini 探索與結構化萃取（傳入有界摘要以避免超過 Prompt 上限）
    new_items_count = 0
    updated_items_count = 0
    unchanged_items_count = 0
    parse_errors: list[str] = []
    ai_model_used: Optional[str] = None
    ai_error: Optional[str] = None

    user_prompt = (
        f"執行日期（台北時間）：{target_date.isoformat()}\n"
        f"模式：{'強制全量探索' if force_discovery else '每日定期探索'}\n"
        f"本次指定網站共檢查 {len(seed_sources)} 站，成功 {len(source_digests)} 站，被阻擋 {len(blocked_sources)} 站。\n"
        f"成功來源摘要（前 35 站）：\n"
        f"{json.dumps(source_digests[:35], ensure_ascii=False)}\n"
        "請結合上述官方來源與開放資料解析摘要以及 Google 搜尋，整理今日最新或高價值台灣活動，回傳純 JSON 陣列。"
    )
    ai_res = await discovery_runner(
        system_prompt=active_prompt.system_prompt,
        user_prompt=user_prompt,
        model=active_prompt.ai_model,
    )
    ai_model_used = ai_res.get("model")

    if not ai_res.get("ok"):
        ai_error = str(ai_res.get("error") or "unknown_ai_error")
    else:
        now_tpe = datetime.now(TAIPEI)
        for idx, raw_item in enumerate(ai_res.get("items") or []):
            try:
                payload = {
                    "event_key": raw_item.get("event_key"),
                    "parent_event_key": raw_item.get("parent_event_key") or raw_item.get("event_key"),
                    "record_type": raw_item.get("record_type") or "main",
                    "title": raw_item.get("title"),
                    "city": raw_item.get("city"),
                    "district": raw_item.get("district"),
                    "category": raw_item.get("category"),
                    "organizer": raw_item.get("organizer") or "未註明主辦單位",
                    "start_at_tpe": raw_item.get("start_at_tpe"),
                    "end_at_tpe": raw_item.get("end_at_tpe"),
                    "venue": raw_item.get("venue"),
                    "official_url": raw_item.get("official_url"),
                    "registration_url": raw_item.get("registration_url"),
                    "source_url": raw_item.get("source_url"),
                    "importance_star": int(raw_item.get("importance_star") or 3),
                    "opportunity_type": raw_item.get("opportunity_type") or "一般活動",
                    "registration_open_at_tpe": raw_item.get("registration_open_at_tpe"),
                    "registration_deadline_at_tpe": raw_item.get("registration_deadline_at_tpe"),
                    "nonrefundable_cost_ntd": _to_decimal_or_none(raw_item.get("nonrefundable_cost_ntd")),
                    "refundable_deposit_ntd": _to_decimal_or_none(raw_item.get("refundable_deposit_ntd")),
                    "verified_benefit_ntd": _to_decimal_or_none(raw_item.get("verified_benefit_ntd")),
                    "eligibility_limit": raw_item.get("eligibility_limit"),
                    "evidence_summary": raw_item.get("evidence_summary"),
                    "verified_at_tpe": raw_item.get("verified_at_tpe"),
                    "verification_status": raw_item.get("verification_status") or "unknown",
                    "handoff_updated_at_tpe": now_tpe,
                }
                item = HandoffItem.model_validate(payload)
                version = _canonical_event_hash(item)
                incoming = item.curated()

                existing = await db.scalar(
                    select(CuratedActivity).where(CuratedActivity.handoff_event_key == item.event_key)
                )
                if existing is None:
                    existing = await db.get(CuratedActivity, identity(incoming))
                    if existing is not None and existing.handoff_event_key not in (None, item.event_key):
                        raise ValueError("legacy_identity_conflict")

                if existing is None:
                    new_items_count += 1
                    if not dry_run:
                        row = CuratedActivity(
                            identity_key=hashlib.sha256(("chatgpt_drive_handoff\n" + item.event_key).encode()).hexdigest()
                        )
                        for k, v in incoming.model_dump().items():
                            setattr(row, k, v)
                        row.handoff_event_key = item.event_key
                        row.parent_event_key = item.parent_event_key
                        row.content_hash = version
                        row.handoff_details = item.model_dump(mode="json")

                        if item.record_type == "main" and item.parent_event_key == item.event_key and item.city:
                            city_rows = (
                                await db.scalars(select(CuratedActivity).where(CuratedActivity.city == item.city))
                            ).all()
                            canonical = find_canonical_parent(
                                [
                                    {
                                        "event_key": ex.handoff_event_key,
                                        "parent_event_key": ex.parent_event_key,
                                        "title": ex.title,
                                        "city": ex.city,
                                        "starts_on": ex.starts_on,
                                        "ends_on": ex.ends_on,
                                    }
                                    for ex in city_rows
                                    if ex.handoff_event_key != item.event_key
                                ],
                                {
                                    "title": item.title,
                                    "city": item.city,
                                    "starts_on": incoming.starts_on,
                                    "ends_on": incoming.ends_on,
                                },
                            )
                            if canonical:
                                target_parent = canonical.get("parent_event_key") or canonical.get("event_key") or item.event_key
                                row.parent_event_key = target_parent
                                row.handoff_details["parent_event_key"] = target_parent
                                row.handoff_details["record_type"] = "session"

                        row.updated_at = datetime.now(timezone.utc)
                        db.add(row)
                elif existing.content_hash != version:
                    updated_items_count += 1
                    if not dry_run:
                        for k, v in incoming.model_dump().items():
                            setattr(existing, k, v)
                        existing.handoff_event_key = item.event_key
                        existing.parent_event_key = item.parent_event_key
                        existing.content_hash = version
                        existing.handoff_details = item.model_dump(mode="json")
                        existing.updated_at = datetime.now(timezone.utc)
                else:
                    unchanged_items_count += 1
            except Exception as exc:
                parse_errors.append(f"item[{idx}]: {exc}")

    # Step 3：統計已過期活動筆數並產生批次報告
    expired_items_count = int(
        (
            await db.scalar(
                select(func.count())
                .select_from(CuratedActivity)
                .where(CuratedActivity.ends_on.is_not(None), CuratedActivity.ends_on < target_date)
            )
        )
        or 0
    )

    run_metrics = {
        "discovery_ran": True,
        "new_items_count": new_items_count,
        "updated_items_count": updated_items_count,
        "expired_items_count": expired_items_count,
        "blocked_count": len(blocked_sources),
        "parse_error_count": len(parse_errors),
        "ai_error": ai_error,
    }
    suggestions = await generate_prompt_suggestions(
        batch_type="tw_events",
        current_prompt=active_prompt.system_prompt,
        run_metrics=run_metrics,
        blocked_sources=blocked_sources,
        parse_errors=parse_errors,
    )

    if ai_error and len(source_digests) == 0:
        status = "FAIL"
    elif ai_error or blocked_sources or parse_errors:
        status = "PARTIAL"
    else:
        status = "PASS"

    summary = (
        f"[{target_date.isoformat()}] 台灣活動批次："
        f"檢查官網 {len(seed_sources)} 站（成功 {len(source_digests)} / 阻擋 {len(blocked_sources)}）、"
        f"新增 {new_items_count} 筆、更新 {updated_items_count} 筆、"
        f"已到期活動 {expired_items_count} 筆"
        + (f"、AI錯誤={ai_error}" if ai_error else "")
    )
    finished_at = datetime.now(timezone.utc)

    report_row = await db.scalar(select(BatchRunReport).where(BatchRunReport.batch_id == batch_id))
    if report_row is None:
        report_row = BatchRunReport(id=str(uuid.uuid4()), batch_id=batch_id)
        if not dry_run:
            db.add(report_row)

    report_row.batch_type = "tw_events"
    report_row.run_date = target_date
    report_row.status = status
    report_row.trigger_source = trigger_source
    report_row.started_at = started_at
    report_row.finished_at = finished_at
    report_row.new_items_count = new_items_count
    report_row.updated_items_count = updated_items_count
    report_row.expired_items_count = expired_items_count
    report_row.unchanged_items_count = unchanged_items_count
    report_row.blocked_count = len(blocked_sources)
    report_row.blocked_sources = blocked_sources
    report_row.ai_prompt_version = active_prompt.version
    report_row.ai_prompt_full = active_prompt.system_prompt
    report_row.ai_model_used = ai_model_used
    report_row.has_prompt_suggestion = bool(suggestions)
    report_row.suggested_prompt_changes = suggestions
    report_row.summary = summary
    report_row.details = {
        "dry_run": dry_run,
        "sources_checked": len(seed_sources),
        "sources_succeeded": len(source_digests),
        "format_stats": format_stats,
        "source_results": source_results,
        "proxy_used_domains": sorted(set(proxy_used_domains)),
        "parse_errors": parse_errors[:20],
        "ai_error": ai_error,
    }

    if not dry_run:
        db.add(
            ExecutionLog(
                id=str(uuid.uuid4()),
                request_id=batch_id,
                user_sub=f"job:{trigger_source}",
                action_type="batch.tw_events",
                provider="gcp_cloud_run_job",
                status="success" if status == "PASS" else "partial",
                result=status.lower(),
                entity_type="batch_run_reports",
                entity_id=report_row.id,
                summary=summary[:500],
                finished_at=finished_at,
            )
        )
        await db.commit()

    return report_row
