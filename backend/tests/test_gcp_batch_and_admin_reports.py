"""GCP DB-First 批次（美食與活動）、台灣 Proxy 路由、GEMINI_KEY_BUNDLE 與 Admin 報告 API 測試。"""
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.auth import current_user
from app.db.session import Base, get_db
from app.main import app
from app.models.batch_report import BatchPromptConfig, BatchRunReport
from app.models.curated import CuratedActivity
from app.models.execution_log import ExecutionLog
from app.models.food_discount import FoodDiscount
from app.services.batch_ai_client import (
    _resolve_gemini_api_key,
    extract_gemini_key_from_bundle,
    select_latest_stable_non_lite_model,
)
from app.services.food_discount_gcp_batch import run_food_discount_gcp_batch
from app.services.tw_events_gcp_batch import run_tw_events_gcp_batch
from app.services.tw_request_router import TWRequestRouter

TAIPEI = timezone(timedelta(hours=8))

try:
    import aiosqlite  # noqa: F401
    import sqlite3  # noqa: F401

    HAS_AIOSQLITE = True
except ImportError:
    HAS_AIOSQLITE = False


class GeminiKeyBundleTests(unittest.TestCase):
    def test_extract_gemini_key_from_supported_bundle_formats(self):
        self.assertEqual(
            extract_gemini_key_from_bundle('{"GEMINI_API_KEY": "AIzaTestJsonKey1"}'),
            "AIzaTestJsonKey1",
        )
        self.assertEqual(
            extract_gemini_key_from_bundle('{"api_key": "AIzaTestJsonKey2"}'),
            "AIzaTestJsonKey2",
        )
        self.assertEqual(
            extract_gemini_key_from_bundle('["AIzaArrayKey"]'),
            "AIzaArrayKey",
        )
        self.assertEqual(
            extract_gemini_key_from_bundle("# comment\nGEMINI_API_KEY=AIzaDotenvKey\n"),
            "AIzaDotenvKey",
        )
        self.assertEqual(
            extract_gemini_key_from_bundle("AIzaPlainSecretKey"),
            "AIzaPlainSecretKey",
        )

    def test_resolve_prefers_gemini_key_bundle_env(self):
        with patch.dict(
            os.environ,
            {
                "GEMINI_KEY_BUNDLE": '{"GEMINI_API_KEY": "AIzaFromBundle"}',
                "GEMINI_API_KEY": "AIzaFallback",
            },
            clear=False,
        ):
            self.assertEqual(_resolve_gemini_api_key(), "AIzaFromBundle")

    def test_select_latest_stable_non_lite_model_prefers_gemini4_hydrogen_and_excludes_lite(self):
        models = [
            {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-hydrogen-preview", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-hydrogen", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-neon", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-4-future-embed", "supportedGenerationMethods": ["embedContent"]},
        ]
        self.assertEqual(select_latest_stable_non_lite_model(models), "gemini-4-hydrogen")

        # 若無 Gemini 4，應選最新穩定非 lite 的 3.8-flash，而不是 3.5-flash-lite
        only_3 = [
            {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
        ]
        self.assertEqual(select_latest_stable_non_lite_model(only_3), "gemini-3.8-flash")


class TWRequestRouterAuditTests(unittest.TestCase):
    def test_stateless_container_loads_builtin_tw_proxy_domains(self):
        router = TWRequestRouter(
            cache_path=Path("/nonexistent/source_routing_cache.json"),
            drive_sync_path=Path("/nonexistent/drive_routing.json"),
        )
        self.assertTrue(router.is_proxy_required("cloud.culture.tw"))
        self.assertTrue(router.is_proxy_required("culture.gov.taipei"))

    def test_direct_403_falls_back_to_proxy_and_proxy_403_logs_blocked(self):
        router = TWRequestRouter(
            cache_path=Path("/nonexistent/source_routing_cache.json"),
            drive_sync_path=None,
        )
        blocked_log: list[dict] = []

        # 情況 1：直連 403，台灣 Proxy 成功回 200
        with patch("app.services.tw_request_router.requests.request") as mock_req, patch.object(
            router, "_call_proxy"
        ) as mock_proxy:
            mock_req.return_value = SimpleNamespace(status_code=403, text="Forbidden")
            mock_proxy.return_value = SimpleNamespace(status_code=200, text="OK")
            resp, audit = router.fetch_with_audit(
                "https://new-site.gov.tw/events",
                blocked_log=blocked_log,
            )
            self.assertIsNotNone(resp)
            self.assertEqual(resp.status_code, 200)
            self.assertFalse(audit["blocked"])
            self.assertEqual(audit["route_used"], "TW_PROXY")
            self.assertEqual(len(blocked_log), 0)

        # 情況 2：經台灣 Proxy 仍回傳 403，應記錄至 blocked_log
        with patch.object(router, "_call_proxy") as mock_proxy:
            mock_proxy.return_value = SimpleNamespace(status_code=403, text="WAF Blocked")
            resp, audit = router.fetch_with_audit(
                "https://cloud.culture.tw/blocked-path",
                blocked_log=blocked_log,
            )
            self.assertIsNotNone(resp)
            self.assertTrue(audit["blocked"])
            self.assertEqual(audit["route_used"], "TW_PROXY")
            self.assertEqual(len(blocked_log), 1)
            self.assertEqual(blocked_log[0]["domain"], "cloud.culture.tw")
            self.assertEqual(blocked_log[0]["status_code"], 403)


class GCPBatchAndAdminMockedTests(IsolatedAsyncioTestCase):
    """不依賴 aiosqlite 的純邏輯與 API 合約測試，確保所有本機與 CI 環境都能完整執行。"""

    def tearDown(self):
        app.dependency_overrides.clear()

    async def test_food_discount_batch_mocked_maintenance_discovery_and_report(self):
        run_day = date(2026, 12, 2)  # 週三（探索日）
        row_exp = FoodDiscount(
            candidate_key="FOOD-EXP-1",
            merchant="到期店",
            offer_summary="買一送一",
            source_url="https://example.com/1",
            claim_status="COLLECTED_SOURCE_CLAIM",
            visibility_status="VISIBLE_SOURCE_ONLY",
            offer_ends_on=date(2026, 12, 1),
        )
        row_claim = FoodDiscount(
            candidate_key="FOOD-CLAIM-2",
            merchant="領券截止店",
            offer_summary="半價",
            source_url="https://example.com/2",
            claim_status="COLLECTED_SOURCE_CLAIM",
            visibility_status="VISIBLE_SOURCE_ONLY",
            claim_deadline_on=date(2026, 12, 1),
            offer_ends_on=date(2026, 12, 10),
        )
        row_stale = FoodDiscount(
            candidate_key="FOOD-STALE-3",
            merchant="滿30日未佐證店",
            offer_summary="8折",
            source_url="https://example.com/3",
            claim_status="COLLECTED_SOURCE_CLAIM",
            visibility_status="VISIBLE_SOURCE_ONLY",
            offer_ends_on=None,
            last_positive_on=date(2026, 10, 30),
        )

        db = AsyncMock()
        db.add = MagicMock()
        # 依序對應：get_active_prompt -> _run_db_expiry_maintenance(scalars) -> existing FoodDiscount -> existing BatchRunReport
        db.scalar = AsyncMock(side_effect=[None, None, None])
        db.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [row_exp, row_claim, row_stale]))

        router = TWRequestRouter(
            cache_path=Path("/nonexistent/source_routing_cache.json"),
            drive_sync_path=None,
        )

        async def fake_discovery(*, system_prompt, user_prompt, **kwargs):
            return {
                "ok": True,
                "error": None,
                "model": "gemini-2.5-flash",
                "items": [
                    {
                        "candidate_key": "TPE-DT-20261202-01",
                        "city": "台北市",
                        "district": "台北市大同區",
                        "merchant": "測試茶飲",
                        "category": "手搖飲",
                        "offer_summary": "大杯純茶買一送一",
                        "offer_type": "買一送一",
                        "nominal_discount": "50%",
                        "source_url": "https://blocked-food.example.tw/promo",
                        "offer_ends_on": "2026-12-15",
                    }
                ],
            }

        with patch.object(router, "fetch_with_audit") as mock_fetch:
            def _fake_audit(url, blocked_log=None, **kwargs):
                entry = {
                    "domain": "blocked-food.example.tw",
                    "url": url,
                    "status_code": 403,
                    "reason": "HTTP_403_FORBIDDEN_AFTER_PROXY",
                    "route_used": "TW_PROXY",
                    "error": "HTTP 403",
                }
                if blocked_log is not None:
                    blocked_log.append(entry)
                return None, {"blocked": True, **entry}

            mock_fetch.side_effect = _fake_audit
            report = await run_food_discount_gcp_batch(
                db,
                run_date=run_day,
                router=router,
                discovery_runner=fake_discovery,
            )

        self.assertEqual(row_exp.visibility_status, "EXPIRED")
        self.assertEqual(row_claim.visibility_status, "CLAIM_CLOSED")
        self.assertEqual(row_stale.visibility_status, "ARCHIVED_STALE")
        self.assertEqual(report.status, "PARTIAL")
        self.assertEqual(report.new_items_count, 1)
        self.assertEqual(report.expired_items_count, 1)
        self.assertEqual(report.blocked_count, 1)
        self.assertTrue(report.has_prompt_suggestion)
        self.assertIn("雙北 41 區美食優惠探索", report.ai_prompt_full)
        db.commit.assert_awaited_once()

    async def test_tw_events_batch_mocked_proxy_and_report(self):
        run_day = date(2026, 12, 2)
        db = AsyncMock()
        db.add = MagicMock()
        # 依序對應：get_active_prompt -> existing by event_key -> existing by identity -> expired count -> existing report
        db.scalar = AsyncMock(side_effect=[None, None, 2, None])
        db.get = AsyncMock(return_value=None)
        db.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: []))

        router = TWRequestRouter(
            cache_path=Path("/nonexistent/source_routing_cache.json"),
            drive_sync_path=None,
        )

        async def fake_discovery(*, system_prompt, user_prompt, **kwargs):
            return {
                "ok": True,
                "error": None,
                "model": "gemini-2.5-flash",
                "items": [
                    {
                        "event_key": "TW-TPE-20261202-001",
                        "parent_event_key": "TW-TPE-20261202-001",
                        "record_type": "main",
                        "title": "台北文化藝術季開幕市集",
                        "city": "台北市",
                        "category": "市集",
                        "organizer": "臺北市政府文化局",
                        "start_at_tpe": "2026-12-05",
                        "end_at_tpe": "2026-12-06",
                        "venue": "華山文創園區",
                        "official_url": "https://culture.gov.taipei/event/1",
                        "importance_star": 5,
                        "opportunity_type": "一般活動",
                        "nonrefundable_cost_ntd": 0,
                        "evidence_summary": "文化局官網公告免費入場市集",
                        "verification_status": "verified",
                    }
                ],
            }

        with patch.object(router, "fetch_with_audit") as mock_fetch:
            def _fake_audit(url, blocked_log=None, **kwargs):
                if "blocked.gov.tw" in url:
                    entry = {
                        "domain": "blocked.gov.tw",
                        "url": url,
                        "status_code": 403,
                        "reason": "HTTP_403_FORBIDDEN_AFTER_PROXY",
                        "route_used": "TW_PROXY",
                        "error": "HTTP 403",
                    }
                    if blocked_log is not None:
                        blocked_log.append(entry)
                    return SimpleNamespace(status_code=403, text=""), {"blocked": True, **entry}
                return (
                    SimpleNamespace(status_code=200, text="<html>台北文化藝術季開幕市集</html>"),
                    {
                        "blocked": False,
                        "domain": "culture.gov.taipei",
                        "url": url,
                        "status_code": 200,
                        "reason": "OK",
                        "route_used": "TW_PROXY",
                        "error": "",
                    },
                )

            mock_fetch.side_effect = _fake_audit
            report = await run_tw_events_gcp_batch(
                db,
                run_date=run_day,
                router=router,
                sources=[
                    {"name": "北市文化局", "url": "https://culture.gov.taipei/"},
                    {"name": "被阻擋單位", "url": "https://blocked.gov.tw/"},
                ],
                discovery_runner=fake_discovery,
            )

        self.assertEqual(report.batch_type, "tw_events")
        self.assertEqual(report.status, "PARTIAL")
        self.assertEqual(report.new_items_count, 1)
        self.assertEqual(report.expired_items_count, 2)
        self.assertEqual(report.blocked_count, 1)
        self.assertTrue(report.has_prompt_suggestion)
        db.commit.assert_awaited_once()

    def test_admin_batch_api_rbac_and_responses_mocked(self):
        sample_report = BatchRunReport(
            id="rep-1",
            batch_type="food_discounts",
            run_date=date(2026, 12, 2),
            batch_id="FOOD-GCP-20261202",
            status="PARTIAL",
            trigger_source="cloud_scheduler",
            started_at=datetime(2026, 12, 2, 4, 45, tzinfo=TAIPEI),
            finished_at=datetime(2026, 12, 2, 4, 46, tzinfo=TAIPEI),
            new_items_count=3,
            updated_items_count=2,
            expired_items_count=1,
            unchanged_items_count=80,
            blocked_count=1,
            blocked_sources=[{"domain": "example.gov.tw", "url": "https://example.gov.tw", "status_code": 403, "reason": "HTTP_403_FORBIDDEN_AFTER_PROXY", "route_used": "TW_PROXY"}],
            ai_prompt_version="default-v1",
            ai_prompt_full="完整美食探索指令內容...",
            ai_model_used="gemini-2.5-flash",
            has_prompt_suggestion=True,
            suggested_prompt_changes=[{"title": "避開 example.gov.tw", "reason": "Proxy 仍回 403", "suggested_instruction": "改採官方粉專來源", "affected_domains": ["example.gov.tw"]}],
            summary="新增 3 筆、阻擋 1 個來源",
        )
        saved_cfg: dict[str, BatchPromptConfig] = {}
        db = AsyncMock()
        db.add = MagicMock(side_effect=lambda obj: saved_cfg.update({obj.batch_type: obj}) if isinstance(obj, BatchPromptConfig) else None)
        db.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: [sample_report]))
        db.scalar = AsyncMock(side_effect=lambda *a, **kw: saved_cfg.get("food_discounts"))

        async def _override_db():
            yield db

        app.dependency_overrides[get_db] = _override_db

        # 1. 非 owner 必須回傳 403
        app.dependency_overrides[current_user] = lambda: {"sub": "user-1", "email": "other@example.com"}
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.com"}):
            client = TestClient(app)
            self.assertEqual(client.get("/api/v1/admin/batch-reports").status_code, 403)
            self.assertEqual(client.get("/api/v1/admin/batch-prompts").status_code, 403)
            self.assertEqual(
                client.put("/api/v1/admin/batch-prompts/food_discounts", json={"system_prompt": "A" * 30}).status_code,
                403,
            )

        # 2. Owner 可讀報告、讀完整指令、並更新指令
        app.dependency_overrides[current_user] = lambda: {"sub": "owner-sub", "email": "owner@example.com"}
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.com"}):
            client = TestClient(app)
            rep_res = client.get("/api/v1/admin/batch-reports?batch_type=food_discounts")
            self.assertEqual(rep_res.status_code, 200)
            self.assertEqual(rep_res.json()["count"], 1)
            self.assertEqual(rep_res.json()["items"][0]["new_items_count"], 3)
            self.assertEqual(rep_res.json()["items"][0]["blocked_count"], 1)

            prompts_res = client.get("/api/v1/admin/batch-prompts")
            self.assertEqual(prompts_res.status_code, 200)
            self.assertEqual(len(prompts_res.json()["items"]), 2)
            self.assertIn("available_models", prompts_res.json())
            self.assertGreaterEqual(len(prompts_res.json()["available_models"]), 1)

            model_put_res = client.put(
                "/api/v1/admin/batch-prompts/food_discounts",
                json={"ai_model": "gemini-3.8-flash-lite"},
            )
            self.assertEqual(model_put_res.status_code, 200)
            self.assertEqual(model_put_res.json()["ai_model"], "gemini-3.8-flash-lite")

            new_prompt = "管理員修正後的完整美食探索 AI 指令，含雙北 41 區規則與避讓網域。"
            put_res = client.put("/api/v1/admin/batch-prompts/food_discounts", json={"system_prompt": new_prompt})
            self.assertEqual(put_res.status_code, 200)
            self.assertEqual(put_res.json()["version"], "custom-v1")
            self.assertEqual(put_res.json()["system_prompt"], new_prompt)
            self.assertEqual(put_res.json()["ai_model"], "gemini-3.8-flash-lite")

            reset_model_res = client.put(
                "/api/v1/admin/batch-prompts/food_discounts",
                json={"ai_model": None},
            )
            self.assertEqual(reset_model_res.status_code, 200)
            self.assertIsNone(reset_model_res.json()["ai_model"])

    def test_build_selectable_gemini_models_includes_lite_and_excludes_non_text(self):
        from app.services.batch_ai_client import build_selectable_gemini_models

        catalog = build_selectable_gemini_models(
            [
                {"name": "models/gemini-4-hydrogen", "displayName": "Gemini 4 Hydrogen", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.8-flash-lite", "displayName": "Gemini 3.8 Flash-Lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-flash-image", "displayName": "Image", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "displayName": "Embed", "supportedGenerationMethods": ["embedContent"]},
            ]
        )
        self.assertEqual(catalog["auto_recommended_model"], "gemini-4-hydrogen")
        ids = [m["id"] for m in catalog["models"]]
        self.assertIn("gemini-4-hydrogen", ids)
        self.assertIn("gemini-3.8-flash-lite", ids)
        self.assertNotIn("gemini-2.5-flash-image", ids)
        self.assertNotIn("text-embedding-004", ids)

    async def test_combined_batch_isolates_subtask_failures(self):
        from scripts import _gcp_batch_cli

        calls: list[str] = []

        class _FakeCtx:
            async def __aenter__(self):
                return AsyncMock()

            async def __aexit__(self, *args):
                return False

        async def fail_first(db, **kwargs):
            calls.append("tw_events")
            raise RuntimeError("simulated tw_events outage")

        async def succeed_second(db, **kwargs):
            calls.append("food_discounts")
            return BatchRunReport(
                id="rep-food",
                batch_type="food_discounts",
                run_date=date(2026, 12, 2),
                batch_id="FOOD-GCP-20261202",
                status="PASS",
                trigger_source="cloud_scheduler",
                started_at=datetime(2026, 12, 2, 4, 0, tzinfo=TAIPEI),
                summary="OK",
            )

        args = SimpleNamespace(date=None, force_discovery=False, dry_run=True, trigger_source="cloud_scheduler")
        with patch.object(_gcp_batch_cli, "SessionLocal", return_value=_FakeCtx()), patch.object(
            _gcp_batch_cli, "engine", SimpleNamespace(dispose=AsyncMock())
        ):
            code = await _gcp_batch_cli._execute_combined_runners(
                [("tw_events", fail_first), ("food_discounts", succeed_second)],
                args,
            )
        self.assertEqual(calls, ["tw_events", "food_discounts"])
        self.assertEqual(code, 1)

    def test_official_sources_loaded_into_prompt_and_archive_parsers_work(self):
        import io
        import zipfile
        from app.services.batch_prompts import TW_EVENTS_DEFAULT_PROMPT
        from app.services.tw_events_gcp_batch import OFFICIAL_EVENT_SOURCES, extract_source_payload_summary

        self.assertGreaterEqual(len(OFFICIAL_EVENT_SOURCES), 50)
        self.assertIn("ezgo.ardswc.gov.tw", TW_EVENTS_DEFAULT_PROMPT)
        self.assertIn("農業易遊網農遊行事曆", TW_EVENTS_DEFAULT_PROMPT)
        self.assertIn("回傳 HTTP 403", TW_EVENTS_DEFAULT_PROMPT)
        self.assertIn("回傳 HTTP 502", TW_EVENTS_DEFAULT_PROMPT)
        self.assertIn("官方FB粉專僅供 Google 搜尋參考：https://www.facebook.com/ntpchakka", TW_EVENTS_DEFAULT_PROMPT)
        for src in OFFICIAL_EVENT_SOURCES:
            self.assertNotIn("|", src["url"])
            self.assertNotIn("facebook.com", src["url"])

        # 驗證記憶體內 ZIP（含 JSON）解析
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("events.json", '[{"title": "測試市集", "startDate": "2026-12-10"}]')
        zip_res = extract_source_payload_summary("https://example.gov.tw/events.zip", buf.getvalue(), "application/zip")
        self.assertEqual(zip_res["format"], "zip")
        self.assertEqual(zip_res["records_extracted"], 1)
        self.assertIn("測試市集", zip_res["summary"])

        # 驗證記憶體內 CSV 解析
        csv_bytes = "活動名稱,地點\n冬至市集,台北市\n".encode("utf-8")
        csv_res = extract_source_payload_summary("https://example.gov.tw/events.csv", csv_bytes, "text/csv")
        self.assertEqual(csv_res["format"], "csv")
        self.assertEqual(csv_res["records_extracted"], 1)
        self.assertIn("冬至市集", csv_res["summary"])


@unittest.skipUnless(HAS_AIOSQLITE, "aiosqlite + sqlite3 required")
class GCPBatchAndAdminReportTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.Session = async_sessionmaker(self.engine, expire_on_commit=False)

    async def asyncTearDown(self):
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def test_food_discount_db_first_maintenance_discovery_and_report(self):
        run_day = date(2026, 12, 2)  # 週三（探索日）
        async with self.Session() as db:
            db.add_all(
                [
                    FoodDiscount(
                        candidate_key="FOOD-EXPIRE-01",
                        merchant="到期品牌",
                        offer_summary="買一送一",
                        source_url="https://example.com/a",
                        claim_status="COLLECTED_SOURCE_CLAIM",
                        visibility_status="VISIBLE_SOURCE_ONLY",
                        offer_ends_on=date(2026, 12, 1),
                    ),
                    FoodDiscount(
                        candidate_key="FOOD-CLAIM-02",
                        merchant="領券截止品牌",
                        offer_summary="半價優惠",
                        source_url="https://example.com/b",
                        claim_status="COLLECTED_SOURCE_CLAIM",
                        visibility_status="VISIBLE_SOURCE_ONLY",
                        claim_deadline_on=date(2026, 12, 1),
                        offer_ends_on=date(2026, 12, 10),
                    ),
                    FoodDiscount(
                        candidate_key="FOOD-STALE-03",
                        merchant="滿30日未佐證品牌",
                        offer_summary="8折優惠",
                        source_url="https://example.com/c",
                        claim_status="COLLECTED_SOURCE_CLAIM",
                        visibility_status="VISIBLE_SOURCE_ONLY",
                        offer_ends_on=None,
                        last_positive_on=date(2026, 10, 30),
                    ),
                ]
            )
            await db.commit()

            router = TWRequestRouter(
                cache_path=Path("/nonexistent/source_routing_cache.json"),
                drive_sync_path=None,
            )

            async def fake_discovery(*, system_prompt, user_prompt, **kwargs):
                return {
                    "ok": True,
                    "error": None,
                    "model": "gemini-2.5-flash",
                    "items": [
                        {
                            "candidate_key": "TPE-DT-20261202-01",
                            "city": "台北市",
                            "district": "台北市大同區",
                            "merchant": "測試茶飲",
                            "category": "手搖飲",
                            "offer_summary": "大杯純茶買一送一",
                            "offer_type": "買一送一",
                            "nominal_discount": "50%",
                            "source_url": "https://blocked-food.example.tw/promo",
                            "offer_ends_on": "2026-12-15",
                        }
                    ],
                }

            with patch.object(router, "fetch_with_audit") as mock_fetch:
                def _fake_audit(url, blocked_log=None, **kwargs):
                    entry = {
                        "domain": "blocked-food.example.tw",
                        "url": url,
                        "status_code": 403,
                        "reason": "HTTP_403_FORBIDDEN_AFTER_PROXY",
                        "route_used": "TW_PROXY",
                        "error": "HTTP 403",
                    }
                    if blocked_log is not None:
                        blocked_log.append(entry)
                    return None, {"blocked": True, **entry}

                mock_fetch.side_effect = _fake_audit
                report = await run_food_discount_gcp_batch(
                    db,
                    run_date=run_day,
                    router=router,
                    discovery_runner=fake_discovery,
                )

            self.assertEqual(report.batch_type, "food_discounts")
            self.assertEqual(report.status, "PARTIAL")
            self.assertEqual(report.new_items_count, 1)
            self.assertEqual(report.expired_items_count, 1)
            self.assertEqual(report.blocked_count, 1)
            self.assertTrue(report.has_prompt_suggestion)
            self.assertIn("雙北 41 區美食優惠探索", report.ai_prompt_full)

            r_exp = await db.get(FoodDiscount, "FOOD-EXPIRE-01")
            r_claim = await db.get(FoodDiscount, "FOOD-CLAIM-02")
            r_stale = await db.get(FoodDiscount, "FOOD-STALE-03")
            r_new = await db.get(FoodDiscount, "TPE-DT-20261202-01")
            self.assertEqual(r_exp.visibility_status, "EXPIRED")
            self.assertEqual(r_claim.visibility_status, "CLAIM_CLOSED")
            self.assertEqual(r_stale.visibility_status, "ARCHIVED_STALE")
            self.assertIsNotNone(r_new)

    async def test_tw_events_db_first_proxy_and_report(self):
        run_day = date(2026, 12, 2)
        async with self.Session() as db:
            router = TWRequestRouter(
                cache_path=Path("/nonexistent/source_routing_cache.json"),
                drive_sync_path=None,
            )

            async def fake_discovery(*, system_prompt, user_prompt, **kwargs):
                return {
                    "ok": True,
                    "error": None,
                    "model": "gemini-2.5-flash",
                    "items": [
                        {
                            "event_key": "TW-TPE-20261202-001",
                            "parent_event_key": "TW-TPE-20261202-001",
                            "record_type": "main",
                            "title": "台北文化藝術季開幕市集",
                            "city": "台北市",
                            "category": "市集",
                            "organizer": "臺北市政府文化局",
                            "start_at_tpe": "2026-12-05",
                            "end_at_tpe": "2026-12-06",
                            "venue": "華山文創園區",
                            "official_url": "https://culture.gov.taipei/event/1",
                            "importance_star": 5,
                            "opportunity_type": "一般活動",
                            "nonrefundable_cost_ntd": 0,
                            "evidence_summary": "文化局官網公告免費入場市集",
                            "verification_status": "verified",
                        }
                    ],
                }

            with patch.object(router, "fetch_with_audit") as mock_fetch:
                def _fake_audit(url, blocked_log=None, **kwargs):
                    if "blocked.gov.tw" in url:
                        entry = {
                            "domain": "blocked.gov.tw",
                            "url": url,
                            "status_code": 403,
                            "reason": "HTTP_403_FORBIDDEN_AFTER_PROXY",
                            "route_used": "TW_PROXY",
                            "error": "HTTP 403",
                        }
                        if blocked_log is not None:
                            blocked_log.append(entry)
                        return SimpleNamespace(status_code=403, text=""), {"blocked": True, **entry}
                    return (
                        SimpleNamespace(status_code=200, text="<html>台北文化藝術季開幕市集</html>"),
                        {
                            "blocked": False,
                            "domain": "culture.gov.taipei",
                            "url": url,
                            "status_code": 200,
                            "reason": "OK",
                            "route_used": "TW_PROXY",
                            "error": "",
                        },
                    )

                mock_fetch.side_effect = _fake_audit
                report = await run_tw_events_gcp_batch(
                    db,
                    run_date=run_day,
                    router=router,
                    sources=[
                        {"name": "北市文化局", "url": "https://culture.gov.taipei/"},
                        {"name": "被阻擋單位", "url": "https://blocked.gov.tw/"},
                    ],
                    discovery_runner=fake_discovery,
                )

            self.assertEqual(report.batch_type, "tw_events")
            self.assertEqual(report.status, "PARTIAL")
            self.assertEqual(report.new_items_count, 1)
            self.assertEqual(report.blocked_count, 1)
            self.assertTrue(report.has_prompt_suggestion)

            saved_event = await db.scalar(
                select(CuratedActivity).where(CuratedActivity.handoff_event_key == "TW-TPE-20261202-001")
            )
            self.assertIsNotNone(saved_event)
            self.assertEqual(saved_event.title, "台北文化藝術季開幕市集")

    async def test_admin_batch_reports_and_prompts_api_rbac_and_crud(self):
        async with self.Session() as db:
            db.add(
                BatchRunReport(
                    id="rep-1",
                    batch_type="food_discounts",
                    run_date=date(2026, 12, 2),
                    batch_id="FOOD-GCP-20261202",
                    status="PARTIAL",
                    trigger_source="cloud_scheduler",
                    started_at=datetime(2026, 12, 2, 4, 45, tzinfo=TAIPEI),
                    finished_at=datetime(2026, 12, 2, 4, 46, tzinfo=TAIPEI),
                    new_items_count=3,
                    updated_items_count=2,
                    expired_items_count=1,
                    unchanged_items_count=80,
                    blocked_count=1,
                    blocked_sources=[
                        {
                            "domain": "example.gov.tw",
                            "url": "https://example.gov.tw/offer",
                            "status_code": 403,
                            "reason": "HTTP_403_FORBIDDEN_AFTER_PROXY",
                            "route_used": "TW_PROXY",
                            "error": "HTTP 403",
                        }
                    ],
                    ai_prompt_version="default-v1",
                    ai_prompt_full="完整美食探索指令內容...",
                    ai_model_used="gemini-2.5-flash",
                    has_prompt_suggestion=True,
                    suggested_prompt_changes=[
                        {
                            "title": "避開 example.gov.tw",
                            "reason": "Proxy 仍回 403",
                            "suggested_instruction": "改採官方粉專來源",
                            "affected_domains": ["example.gov.tw"],
                        }
                    ],
                    summary="新增 3 筆、阻擋 1 個來源",
                )
            )
            await db.commit()

        async def _override_db():
            async with self.Session() as session:
                yield session

        app.dependency_overrides[get_db] = _override_db

        # 1. 非 owner 應被拒絕 (403)
        app.dependency_overrides[current_user] = lambda: {"sub": "user-1", "email": "other@example.com"}
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.com"}):
            client = TestClient(app)
            self.assertEqual(client.get("/api/v1/admin/batch-reports").status_code, 403)
            self.assertEqual(client.get("/api/v1/admin/batch-prompts").status_code, 403)
            self.assertEqual(
                client.put(
                    "/api/v1/admin/batch-prompts/food_discounts",
                    json={"system_prompt": "A" * 30},
                ).status_code,
                403,
            )

        # 2. Owner 應可完整讀取報告、讀取完整指令與更新指令
        app.dependency_overrides[current_user] = lambda: {"sub": "owner-sub", "email": "owner@example.com"}
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.com"}):
            client = TestClient(app)
            rep_res = client.get("/api/v1/admin/batch-reports?batch_type=food_discounts")
            self.assertEqual(rep_res.status_code, 200)
            rep_json = rep_res.json()
            self.assertEqual(rep_json["count"], 1)
            self.assertEqual(rep_json["items"][0]["new_items_count"], 3)
            self.assertEqual(rep_json["items"][0]["blocked_count"], 1)
            self.assertTrue(rep_json["items"][0]["has_prompt_suggestion"])

            prompts_res = client.get("/api/v1/admin/batch-prompts")
            self.assertEqual(prompts_res.status_code, 200)
            self.assertEqual(len(prompts_res.json()["items"]), 2)

            new_prompt_text = "這是管理員調整後的完整美食優惠探索 AI 指令內容，包含雙北 41 區規則。"
            put_res = client.put(
                "/api/v1/admin/batch-prompts/food_discounts",
                json={"system_prompt": new_prompt_text},
            )
            self.assertEqual(put_res.status_code, 200)
            self.assertEqual(put_res.json()["version"], "custom-v1")
            self.assertEqual(put_res.json()["system_prompt"], new_prompt_text)

            # 確認 DB 確實存下指令與 ExecutionLog
            async with self.Session() as db:
                cfg = await db.get(BatchPromptConfig, "food_discounts")
                self.assertIsNotNone(cfg)
                self.assertEqual(cfg.version, "custom-v1")
                log = await db.scalar(
                    select(ExecutionLog).where(ExecutionLog.action_type == "admin.batch_prompt.food_discounts")
                )
                self.assertIsNotNone(log)
