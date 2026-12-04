"""Real ephemeral PostgreSQL integration for curated identities, transactions and private UI."""
import os
import uuid
import unittest
from unittest import mock
from datetime import date, datetime, timedelta, timezone

from fastapi import Response
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.curated import CuratedBatchIn, identity, ingest_curated_batch, list_curated
from app.api.ui_policies import UIPreferencesWrite, put_my_preferences, get_my_preferences
from app.models.curated import CuratedActivity


def _test_dsn():
    url = os.environ.get("FREE_EVENTS_INTEGRATION_DATABASE_URL")
    if not url:
        return None
    parsed = make_url(url)
    if parsed.host not in ("localhost", "127.0.0.1") or parsed.database != "free_events_ci" or parsed.username != "postgres":
        raise RuntimeError("Refusing to use a non-test database")
    return url


@unittest.skipUnless(os.getenv("FREE_EVENTS_INTEGRATION_DATABASE_URL"), "CI PostgreSQL sidecar required")
class CuratedPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine(_test_dsn())
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.url = f"https://example.org/events/{uuid.uuid4().hex}"

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_idempotent_retry_and_distinct_occurrences_and_readback(self):
        first = CuratedBatchIn.model_validate({"items": [
            {"title": "Session 1", "original_url": self.url,
             "occurrence_key": "day1", "importance": 5, "fee_kind": "unknown"},
            {"title": "Session 2", "original_url": self.url,
             "occurrence_key": "day2", "importance": 3, "fee_kind": "paid",
             "fee_amount": 100, "benefit_value": 300}
        ]})
        async with self.sessions() as db:
            result = await ingest_curated_batch(first, Response(), db=db)
            self.assertEqual(result["accepted"], 2)
        retry = CuratedBatchIn.model_validate({"items": [
            {"title": "Updated 1", "original_url": self.url + "?utm_source=x",
             "occurrence_key": "day1", "importance": 5},
        ]})
        async with self.sessions() as db:
            await ingest_curated_batch(retry, Response(), db=db)
            count = await db.scalar(select(func.count()).select_from(CuratedActivity)
                                    .where(CuratedActivity.original_url == self.url))
            self.assertEqual(count, 2)
            row = await db.get(CuratedActivity, identity(retry.items[0]))
            self.assertEqual(row.title, "Updated 1")
            feed = await list_curated(Response(), _user={},
                                      db=db, min_importance=5, limit=20, offset=0,
                                      city=None, category=None, starts_from=None)
            self.assertTrue(any(x["title"] == "Updated 1" for x in feed["items"]))

    async def test_frozen_pagination_excludes_new_imports_from_old_cursor(self):
        # Three distinct events, including an ongoing cross-day event, are
        # inserted before the first page; newer imports cannot shift page 2.
        from datetime import date, datetime, timedelta, timezone
        from fastapi import HTTPException
        city = "ci-pagination-" + uuid.uuid4().hex
        events = [
            {"title": "早先活動", "original_url": self.url + "/a",
             "city": city, "starts_on": "2098-01-01", "ends_on": "2099-12-31"},
            {"title": "第二個活動", "original_url": self.url + "/b",
             "city": city, "starts_on": "2099-04-01"},
            {"title": "第三個活動", "original_url": self.url + "/c",
             "city": city, "starts_on": "2099-05-01"},
        ]
        async with self.sessions() as db:
            await ingest_curated_batch(CuratedBatchIn.model_validate({"items": events}), Response(), db=db)
            first = await list_curated(Response(), _user={}, db=db,
                entry="explore", limit=1, offset=0, city=city, category=None, starts_from=None)
            self.assertTrue(first["has_more"])
            self.assertIn("+00:00", first["snapshot"])
        # New record sorts before the existing events and would shift OFFSET 1.
        fresh = CuratedBatchIn.model_validate({"items": [{
            "title": "新增較早活動", "original_url": self.url + "/new",
            "city": city, "starts_on": "2097-01-01"}]})
        async with self.sessions() as db:
            await ingest_curated_batch(fresh, Response(), db=db)
            second = await list_curated(Response(), _user={}, db=db,
                entry="explore", limit=1, offset=1, city=city, category=None,
                starts_from=None, as_of=datetime.fromisoformat(first["snapshot"]))
            self.assertEqual(second["returned"], 1)
            self.assertNotEqual(first["items"][0]["identity_key"],
                                second["items"][0]["identity_key"])
            self.assertNotIn("新增較早活動", [v["title"] for v in second["items"]])
            with self.assertRaises(HTTPException) as error:
                await list_curated(Response(), _user={}, db=db, entry="explore",
                    limit=1, offset=1, city=city, category=None, starts_from=None,
                    as_of=datetime(2026, 10, 15))
            self.assertEqual(error.exception.status_code, 422)

    async def test_owner_release_and_ai_policy_races_are_rejected(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        from app.api.ui_policies import (
            FeatureWrite, AIPolicyWrite, put_rollout, update_ai_policy,
            get_rollouts, get_my_preferences,
        )
        owner = {"sub": f"ci-policy-{uuid.uuid4().hex}", "email": "ci-owner@example.org"}
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "ci-owner@example.org"}):
            async with self.sessions() as db:
                flag = FeatureWrite(key="notes", expected_revision=0,
                                    status="beta", audience="owner")
                saved = await put_rollout(flag, user=owner, db=db)
                self.assertEqual(saved["revision"], 1)
                readback = await get_rollouts(Response(), _owner=owner, db=db)
                note = next(item for item in readback["features"] if item["key"] == "notes")
                self.assertEqual(note["status"], "beta")
                with self.assertRaises(HTTPException) as conflict:
                    await put_rollout(flag, user=owner, db=db)
                self.assertEqual(conflict.exception.status_code, 409)
                ai = AIPolicyWrite(expected_revision=0, enabled=False,
                                   allowed_providers=["gemini"])
                result = await update_ai_policy(ai, user=owner, db=db)
                self.assertFalse(result["enabled"])
                with self.assertRaises(HTTPException) as ai_conflict:
                    await update_ai_policy(ai, user=owner, db=db)
                self.assertEqual(ai_conflict.exception.status_code, 409)

    async def test_ui_preferences_revisions_and_account_isolation(self):
        owner = {"sub": f"ci-owner-{uuid.uuid4().hex}"}
        other = {"sub": f"ci-other-{uuid.uuid4().hex}"}
        first = UIPreferencesWrite(expected_revision=0, pinned=["tasks"],
                                   more_order=["notes"], home_cards=["tasks"])
        async with self.sessions() as db:
            updated = await put_my_preferences(first, user=owner, db=db)
            self.assertEqual(updated["revision"], 1)
            mine = await get_my_preferences(Response(), user=owner, db=db)
            other_view = await get_my_preferences(Response(), user=other, db=db)
            self.assertEqual(mine["pinned"], ["tasks"])
            self.assertEqual(other_view["revision"], 0)
            from fastapi import HTTPException
            with self.assertRaises(HTTPException) as ex:
                await put_my_preferences(first, user=owner, db=db)
            self.assertEqual(ex.exception.status_code, 409)

    async def test_handoff_concurrent_retry_url_change_and_stale_version(self):
        import asyncio
        from app.services.curated_handoff import HandoffItem, upsert_handoff
        key = "ci:" + uuid.uuid4().hex
        item = HandoffItem(event_key=key, record_type="main", title="穩定鍵活動",
            parent_event_key=key, organizer="主辦", opportunity_type="一般活動", evidence_summary="已核證",
            official_url=self.url, importance_star=5,
            verified_at_tpe="2026-10-10T09:00:00+08:00",
            handoff_updated_at_tpe="2026-10-10T09:00:00+08:00")
        async def apply(value, version):
            async with self.sessions() as db:
                return await upsert_handoff(db, value, version)
        result = await asyncio.gather(*[apply(item, "a"*64) for _ in range(6)])
        self.assertEqual(result.count("CREATED"), 1)
        self.assertEqual(result.count("UNCHANGED"), 5)
        conflicting = HandoffItem.model_validate({**item.model_dump(), "title": "same hash different content"})
        with self.assertRaisesRegex(ValueError, "same_hash_changed_business"):
            await apply(conflicting, "a"*64)
        updated = HandoffItem.model_validate({**item.model_dump(),
            "official_url": self.url + "/new", "handoff_updated_at_tpe": "2026-10-10T10:00:00+08:00"})
        self.assertEqual(await apply(updated, "b"*64), "UPDATED")
        with self.assertRaisesRegex(ValueError, "superseded"):
            await apply(item, "a"*64)
        async with self.sessions() as db:
            rows = (await db.execute(select(CuratedActivity).where(CuratedActivity.handoff_event_key == key))).scalars().all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].original_url, self.url + "/new")

    async def test_personal_task_retry_cancel_and_account_isolation(self):
        from app.api.curated_actions import ActionWrite, set_action, my_actions
        from app.api.tasks import _require_task
        from app.models.task import Task
        from fastapi import HTTPException
        batch = CuratedBatchIn.model_validate({"items":[{"title":"個人動作活動", "original_url":self.url}]})
        async with self.sessions() as db:
            await ingest_curated_batch(batch, Response(), db=db)
        activity_id = identity(batch.items[0])
        owner = {"sub":"action-owner:" + uuid.uuid4().hex}
        other = {"sub":"action-other:" + uuid.uuid4().hex}
        async with self.sessions() as db:
            first = await set_action(activity_id, "task", ActionWrite(active=True), owner, db)
            retry = await set_action(activity_id, "task", ActionWrite(active=True), owner, db)
            self.assertEqual(first["entity_id"], retry["entity_id"])
            self.assertTrue(retry["unchanged"])
            hidden = await my_actions(Response(), other, db)
            self.assertEqual(hidden["items"], [])
            with self.assertRaises(HTTPException) as ctx:
                await _require_task(db, first["entity_id"], other)
            self.assertEqual(ctx.exception.status_code, 404)
            await set_action(activity_id, "task", ActionWrite(active=False), owner, db)
            task = await db.get(Task, first["entity_id"])
            self.assertEqual(task.status, "cancelled")

    async def test_pending_offer_handoff_is_visible_in_unified_explore(self):
        """A new partially verified opportunity must survive handoff and explore filters."""
        from app.services.curated_handoff import HandoffItem, upsert_handoff
        key = "ci:unified:" + uuid.uuid4().hex
        city = "ci-unified-" + uuid.uuid4().hex
        item = HandoffItem(
            event_key=key + ":offer", parent_event_key=key, record_type="offer",
            title="新匯入待核限額活動", city=city, organizer="官方主辦",
            start_at_tpe="2099-05-01", end_at_tpe="2099-05-02",
            official_url=self.url, source_url=self.url,
            importance_star=3, opportunity_type="限額優惠",
            evidence_summary="活動日期與來源已核對；報名資訊待核",
            verification_status="pending_review",
            handoff_updated_at_tpe="2026-10-22T18:00:00+08:00")
        async with self.sessions() as db:
            self.assertEqual(await upsert_handoff(db, item, "e" * 64), "CREATED")
            result = await list_curated(
                Response(), _user={}, db=db, entry="explore",
                limit=10, offset=0, city=city, category=None,
                starts_from=None, verification_status="pending_review")
            self.assertEqual(result["returned"], 1)
            self.assertEqual(result["items"][0]["title"], item.title)
            self.assertEqual(result["items"][0]["verification_status"], "pending_review")
            limited = await list_curated(
                Response(), _user={}, db=db, entry="explore",
                quick="limited", limit=10, offset=0, city=city,
                category=None, starts_from=None)
            self.assertEqual(limited["returned"], 1)
            self.assertEqual(limited["items"][0]["title"], item.title)

    async def test_parent_pagination_keeps_all_distinct_offers_on_one_card(self):
        from app.services.curated_handoff import HandoffItem, upsert_handoff
        key = "ci:" + uuid.uuid4().hex
        city = uuid.uuid4().hex
        main = HandoffItem(event_key=key, record_type="main", title="主活動",
            parent_event_key=key, organizer="主辦", opportunity_type="一般活動", evidence_summary="已核證",
            city=city, official_url=self.url, importance_star=3,
            verified_at_tpe="2026-10-10T09:00:00+08:00",
            handoff_updated_at_tpe="2026-10-10T09:00:00+08:00")
        offer = HandoffItem.model_validate({**main.model_dump(), "event_key":key+":offer",
            "parent_event_key":key, "record_type":"offer", "title":"不同優惠",
            "registration_url": self.url+"/register", "importance_star":5})
        async with self.sessions() as db:
            db.add(CuratedActivity(identity_key=key, occurrence_key="legacy", title="不同的舊版活動",
                original_url=self.url+"/legacy", city=city+":other", importance=1,
                fee_kind="unknown", registration_status="unknown", on_site_spending=False,
                limited_offer=False))
            await upsert_handoff(db, main, "c"*64)
            await upsert_handoff(db, offer, "d"*64)
            feed = await list_curated(Response(), _user={}, db=db, min_importance=5,
                limit=1, offset=0, city=city, category=None, starts_from=None)
            self.assertEqual(feed["returned"], 1)
            self.assertEqual(len(feed["items"]), 2)
            self.assertEqual({r["title"] for r in feed["items"]}, {"主活動", "不同優惠"})


    @mock.patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "ci-v3-owner@example.org"})
    async def test_v3_bookmark_survives_parent_url_replacement_and_is_private(self):
        from app.api.curated_actions import set_action, ActionWrite
        from app.services.curated_handoff import HandoffItem, upsert_handoff
        from app.models.curated_actions import CuratedPersonalAction

        key = "ci:bookmark:" + uuid.uuid4().hex
        owner = {"sub": "ci-bookmark-owner-" + uuid.uuid4().hex,
                 "email": "ci-v3-owner@example.org"}
        other = {"sub": "ci-bookmark-other-" + uuid.uuid4().hex,
                 "email": "ci-v3-owner@example.org"}
        handoff = HandoffItem(
            event_key=key, parent_event_key=key, record_type="main",
            title="收藏在網址更新後仍然保留", organizer="主辦", opportunity_type="一般活動",
            evidence_summary="已核證", official_url=self.url,
            importance_star=3,
            start_at_tpe=(
                datetime.now(timezone(timedelta(hours=8))) + timedelta(days=3)
            ).replace(hour=10, minute=0, second=0, microsecond=0).isoformat(),
            verified_at_tpe="2026-10-11T10:00:00+08:00",
            handoff_updated_at_tpe="2026-10-11T10:00:00+08:00",
        )
        async with self.sessions() as db:
            await upsert_handoff(db, handoff, "c"*64)
            original = (await db.execute(select(CuratedActivity).where(
                CuratedActivity.handoff_event_key == key
            ))).scalar_one()
            first_id = original.identity_key
            saved = await set_action(first_id, "save", ActionWrite(active=True),
                                     owner, db)
            self.assertTrue(saved["active"])
            mine = await list_curated(
                Response(), _user=owner, db=db, entry="explore",
                saved_only=True, city=None, category=None, starts_from=None,
                keyword="收藏在網址更新後", quick=None, limit=5, offset=0,
                region=None, district=None, fee_kind=None,
            )
            self.assertEqual(mine["returned"], 1)
            self.assertTrue(mine["items"][0]["saved"])
            not_mine = await list_curated(
                Response(), _user=other, db=db, entry="explore",
                saved_only=True, city=None, category=None, starts_from=None,
                keyword="收藏在網址更新後", quick=None, limit=5, offset=0,
                region=None, district=None, fee_kind=None,
            )
            self.assertEqual(not_mine["returned"], 0)

            # The source identity may change when the upstream canonical URL
            # moves; the saved parent group must stay independent of URL IDs.
            original.identity_key = uuid.uuid4().hex + uuid.uuid4().hex
            await db.commit()
            remapped = await list_curated(
                Response(), _user=owner, db=db, entry="explore",
                saved_only=True, city=None, category=None, starts_from=None,
                keyword="收藏在網址更新後", quick=None, limit=5, offset=0,
                region=None, district=None, fee_kind=None,
            )
            self.assertEqual(remapped["returned"], 1)
            self.assertTrue(remapped["items"][0]["saved"])
            self.assertNotEqual(remapped["items"][0]["identity_key"], first_id)
            off = await set_action(
                remapped["items"][0]["identity_key"], "save",
                ActionWrite(active=False), owner, db,
            )
            self.assertFalse(off["active"])
            none_left = await list_curated(
                Response(), _user=owner, db=db, entry="explore",
                saved_only=True, city=None, category=None, starts_from=None,
                keyword="收藏在網址更新後", quick=None, limit=5, offset=0,
                region=None, district=None, fee_kind=None,
            )
            self.assertEqual(none_left["returned"], 0)

    async def test_map_explorer_postgres_reads_geo_locations_and_groups_layers(self):
        from decimal import Decimal
        from app.api.food_discounts import FoodDiscountIn, upsert_food_discounts_batch
        from app.api.map_explorer import list_map_items
        from app.models.geo_location import GeoLocation
        from app.services.geocoding import compute_location_key, upsert_geo_location

        city = "臺北市"
        venue = f"CI測試館舍（臺北市中正區中山南路{uuid.uuid4().hex[:4]}號）"
        loc_key = compute_location_key(city, "中正區", venue)
        future_day = (date.today() + timedelta(days=5)).isoformat()

        async with self.sessions() as db:
            await upsert_geo_location(db, {
                "location_key": loc_key,
                "city": city,
                "district": "中正區",
                "raw_query": venue,
                "latitude": 25.036123,
                "longitude": 121.519456,
                "precision": "exact_address",
                "provider": "google_geocoding",
                "status": "ok",
            })
            await db.commit()

            batch = CuratedBatchIn.model_validate({"items": [{
                "title": f"CI地圖活動-{uuid.uuid4().hex[:6]}",
                "original_url": self.url + "/map-act",
                "city": city,
                "starts_on": future_day,
                "importance": 5,
                "limited_offer": True,
            }]})
            await ingest_curated_batch(batch, Response(), db=db)
            row = await db.get(CuratedActivity, identity(batch.items[0]))
            row.handoff_details = {
                "district": "中正區",
                "venue": venue,
                "official_url": row.original_url,
                "verification_status": "verified",
            }
            await db.commit()

            food_key = f"CI-MAP-FOOD-{uuid.uuid4().hex[:6]}"
            food_loc = compute_location_key("台北市", "大安區", "台北市大安區忠孝東路四段1號")
            await upsert_geo_location(db, {
                "location_key": food_loc,
                "city": "臺北市",
                "district": "大安區",
                "raw_query": "台北市大安區忠孝東路四段1號",
                "latitude": 25.0419,
                "longitude": 121.5441,
                "precision": "exact_address",
                "provider": "google_geocoding",
                "status": "ok",
            })
            await upsert_food_discounts_batch(db, [FoodDiscountIn(
                candidate_key=food_key,
                city="台北市",
                district="大安區",
                merchant="CI地圖美食店",
                category="手搖飲",
                offer_summary="買一送一",
                offer_type="買一送一",
                address="台北市大安區忠孝東路四段1號",
                source_url="https://example.org/food-map-ci",
                first_seen_on=date.today(),
            )])

            res = await list_map_items(
                Response(),
                layers="activities,food_discounts",
                keyword=None,
                region=None,
                city=None,
                district=None,
                _user={},
                db=db,
            )
            matched_act = [
                p for p in res["points"]
                if any(it.get("id") == row.identity_key for it in p["items"])
            ]
            matched_food = [
                p for p in res["points"]
                if any(it.get("id") == food_key for it in p["items"])
            ]
            self.assertEqual(len(matched_act), 1)
            self.assertEqual(matched_act[0]["geo_precision"], "exact_address")
            self.assertAlmostEqual(matched_act[0]["lat"], 25.03612, places=4)
            self.assertEqual(len(matched_food), 1)
            self.assertEqual(matched_food[0]["geo_precision"], "exact_address")

            cached = await db.get(GeoLocation, loc_key)
            self.assertIsNotNone(cached)
            self.assertEqual(cached.latitude, Decimal("25.036123"))


if __name__ == "__main__":
    unittest.main()
