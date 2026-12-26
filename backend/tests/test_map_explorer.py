"""Unit, API contract, and SQLite integration tests for unified Google Maps explorer."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from types import SimpleNamespace
import unittest
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_user
from app.api.curated import CuratedBatchIn, ingest_curated_batch
from app.api.food_discounts import FoodDiscountIn, upsert_food_discounts_batch
from app.api.map_explorer import get_map_config, list_map_items, trigger_geocode_backfill
from app.db.session import Base, get_db
from app.main import app
from app.models.curated import CuratedActivity, FeatureRollout
from app.models.curated_actions import CuratedPersonalAction  # noqa: F401
from app.models.execution_log import ExecutionLog  # noqa: F401
from app.models.food_discount import FoodDiscount  # noqa: F401
from app.models.geo_location import GeoLocation
from app.services.geocoding import (
    backfill_geo_locations,
    build_google_maps_search_url,
    classify_location_input,
    compute_location_key,
    geocode_query_google,
    is_within_taiwan_bounds,
    lookup_taiwan_centroid,
    matches_expected_city,
    normalize_taiwan_city,
)

try:
    import aiosqlite  # noqa: F401
    import sqlite3  # noqa: F401

    HAS_AIOSQLITE = True
except ImportError:
    HAS_AIOSQLITE = False


class MapGeocodingUnitTests(IsolatedAsyncioTestCase):
    def test_city_normalization_and_centroids(self):
        self.assertEqual(normalize_taiwan_city("台北市"), "臺北市")
        self.assertEqual(normalize_taiwan_city("台中"), "臺中市")
        self.assertEqual(normalize_taiwan_city("雙北"), "雙北")

        daan = lookup_taiwan_centroid("台北市", "台北市大安區")
        self.assertIsNotNone(daan)
        self.assertTrue(is_within_taiwan_bounds(*daan))

        banqiao = lookup_taiwan_centroid("新北市", "板橋區")
        self.assertIsNotNone(banqiao)
        self.assertIsNone(lookup_taiwan_centroid("雙北", "未指定"))

    def test_location_classification_variants(self):
        exact = classify_location_input(
            "臺南市",
            "中西區",
            "國立臺灣文學館 B1文學樂園（臺南市中西區中正路1號）",
        )
        self.assertEqual(exact.kind, "exact_address")
        self.assertIn("臺南市中西區", exact.geocode_query)
        self.assertIn("中正路1號", exact.geocode_query)

        poi = classify_location_input("彰化縣", "和美鎮", "彰化縣和美鎮立圖書館")
        self.assertEqual(poi.kind, "venue_poi")
        self.assertFalse(poi.is_multi_venue)

        multi = classify_location_input(
            "高雄市",
            "彌陀區",
            "彌陀漁港、中芸漁港、前鎮夢時代、永安漁港",
        )
        self.assertEqual(multi.kind, "multi_venue")
        self.assertTrue(multi.is_multi_venue)
        self.assertIn("彌陀漁港", multi.geocode_query)

        dist_only = classify_location_input("臺中市", "中區", "臺中市中區")
        self.assertEqual(dist_only.kind, "district_only")

        food_wide = classify_location_input("雙北", "未指定（雙北門市）", "各門市")
        self.assertEqual(food_wide.kind, "district_only")

        online = classify_location_input("全臺／線上", None, "OPENTIX 官方網站或App")
        self.assertEqual(online.kind, "online")

        hybrid = classify_location_input("臺北市", "中正區", "第一家園7樓研習教室；另有線上直播")
        self.assertNotEqual(hybrid.kind, "online")

    def test_bounds_city_guard_and_maps_url(self):
        self.assertTrue(is_within_taiwan_bounds(25.033, 121.565))
        self.assertFalse(is_within_taiwan_bounds(0.0, 0.0))
        self.assertFalse(is_within_taiwan_bounds(35.68, 139.76))

        ok_res = {
            "formatted_address": "106台灣台北市大安區仁愛路四段",
            "address_components": [{"long_name": "台北市", "short_name": "台北市"}],
        }
        self.assertTrue(matches_expected_city(ok_res, "臺北市"))

        wrong_city_res = {
            "formatted_address": "800台灣高雄市新興區中正三路",
            "address_components": [{"long_name": "高雄市", "short_name": "高雄市"}],
        }
        self.assertFalse(matches_expected_city(wrong_city_res, "臺北市"))

        exact_url = build_google_maps_search_url(
            25.033, 121.565, "exact_address", "臺北市", "信義區", "市府路1號"
        )
        self.assertEqual(
            exact_url, "https://www.google.com/maps/search/?api=1&query=25.033000,121.565000"
        )
        text_url = build_google_maps_search_url(
            25.03, 121.54, "district_centroid", "臺北市", "大安區", "中正公園"
        )
        self.assertTrue(text_url.startswith("https://www.google.com/maps/search/?api=1&query="))
        self.assertNotIn("25.030000", text_url)

    async def test_google_geocode_client_guards_city_and_bounds(self):
        def make_client(status_code: int, payload: dict):
            resp = MagicMock()
            resp.status_code = status_code
            resp.json.return_value = payload
            client = AsyncMock()
            client.get.return_value = resp
            return client

        rooftop_client = make_client(200, {
            "status": "OK",
            "results": [{
                "formatted_address": "100台灣台北市中正區中山南路21號",
                "place_id": "place-123",
                "types": ["establishment", "point_of_interest"],
                "address_components": [{"long_name": "台北市", "short_name": "台北市"}],
                "geometry": {
                    "location": {"lat": 25.0367, "lng": 121.5192},
                    "location_type": "ROOFTOP",
                },
            }],
        })
        good = await geocode_query_google(
            "臺北市中正區 中山南路21號",
            expected_city="臺北市",
            api_key="test-key",
            client=rooftop_client,
        )
        self.assertEqual(good["status"], "ok")
        self.assertEqual(good["precision"], "exact_address")
        self.assertEqual(good["google_place_id"], "place-123")

        mismatch_client = make_client(200, {
            "status": "OK",
            "results": [{
                "formatted_address": "802台灣高雄市苓雅區中正一路",
                "place_id": "place-wrong",
                "types": ["park"],
                "address_components": [{"long_name": "高雄市", "short_name": "高雄市"}],
                "geometry": {
                    "location": {"lat": 22.627, "lng": 120.312},
                    "location_type": "GEOMETRIC_CENTER",
                },
            }],
        })
        mismatch = await geocode_query_google(
            "臺北市 中正公園",
            expected_city="臺北市",
            api_key="test-key",
            client=mismatch_client,
        )
        self.assertEqual(mismatch["status"], "city_mismatch")
        self.assertIsNone(mismatch["latitude"])
        self.assertEqual(mismatch["precision"], "unmapped")

        zero_client = make_client(200, {"status": "ZERO_RESULTS", "results": []})
        zero = await geocode_query_google(
            "臺北市 不存在地點", expected_city="臺北市", api_key="test-key", client=zero_client
        )
        self.assertEqual(zero["status"], "zero_results")


class MapExplorerContractTests(unittest.TestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    def test_auth_and_owner_guards(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/v1/map/items?saved_only=true").status_code, 401)
            self.assertEqual(client.post("/api/v1/map/geocode:backfill").status_code, 401)

        # Anonymous guest can read public map config (without server geocoding flag).
        app.dependency_overrides[get_db] = lambda: object()
        with TestClient(app) as client:
            guest_cfg = client.get("/api/v1/map/config")
            self.assertEqual(guest_cfg.status_code, 200)
            self.assertFalse(guest_cfg.json()["geocoding_configured"])
            self.assertIn("public", guest_cfg.headers.get("cache-control", ""))
        app.dependency_overrides.clear()

        app.dependency_overrides[current_user] = lambda: {
            "sub": "regular-user",
            "email": "user@example.org",
        }
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.org"}):
            with TestClient(app) as client:
                self.assertEqual(client.post("/api/v1/map/geocode:backfill").status_code, 403)

    def test_config_exposes_browser_key_only_never_server_key(self):
        app.dependency_overrides[current_user] = lambda: {
            "sub": "u-1",
            "email": "owner@example.org",
        }
        app.dependency_overrides[get_db] = lambda: object()

        with patch.dict(
            os.environ,
            {
                "GOOGLE_MAPS_SERVER_API_KEY": "super-secret-server-key",
                "GOOGLE_MAPS_BROWSER_API_KEY": "",
                "GOOGLE_MAPS_API_KEY": "",
            },
            clear=False,
        ):
            with TestClient(app) as client:
                resp = client.get("/api/v1/map/config")
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertFalse(body["configured"])
                self.assertTrue(body["geocoding_configured"])
                self.assertEqual(body["browser_api_key"], "")
                self.assertNotIn("super-secret-server-key", resp.text)

        with patch.dict(
            os.environ,
            {
                "GOOGLE_MAPS_SERVER_API_KEY": "super-secret-server-key",
                "GOOGLE_MAPS_BROWSER_API_KEY": "public-browser-key",
                "GOOGLE_MAPS_MAP_ID": "demo-map-id",
            },
            clear=False,
        ):
            with TestClient(app) as client:
                resp = client.get("/api/v1/map/config")
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertTrue(body["configured"])
                self.assertEqual(body["browser_api_key"], "public-browser-key")
                self.assertEqual(body["map_id"], "demo-map-id")
                self.assertNotIn("super-secret-server-key", resp.text)

    def test_invalid_layer_rejected(self):
        app.dependency_overrides[current_user] = lambda: {"sub": "u-1", "email": "u@example.org"}
        app.dependency_overrides[get_db] = lambda: object()
        with TestClient(app) as client:
            resp = client.get("/api/v1/map/items?layers=unknown_layer")
            self.assertEqual(resp.status_code, 422)

    def test_ui_preferences_accept_map_in_pinned_and_more_order(self):
        from app.api.ui_policies import FEATURES, UIPreferencesWrite

        self.assertEqual(FEATURES["map"][0], "/more/map")
        prefs = UIPreferencesWrite.model_validate({
            "expected_revision": 0,
            "pinned": ["tasks", "explore", "map"],
            "more_order": ["explore", "food_discounts", "map"],
            "home_cards": ["explore", "food_discounts"],
        })
        self.assertIn("map", prefs.pinned)
        self.assertIn("map", prefs.more_order)


class MapRolloutPolicyTests(IsolatedAsyncioTestCase):
    async def test_map_inherits_explore_or_food_rollout_and_respects_explicit_hide(self):
        from app.api.ui_policies import effective_features, feature_gate

        def mock_db(rollouts: list[FeatureRollout], *, explicit_map: FeatureRollout | None = None):
            db = AsyncMock(spec=AsyncSession)
            exec_res = MagicMock()
            exec_res.scalars.return_value.all.return_value = rollouts
            db.execute.return_value = exec_res
            db.get.return_value = explicit_map
            return db

        regular_user = {"sub": "u-regular", "email": "user@example.org"}
        owner_user = {"sub": "u-owner", "email": "owner@example.org"}

        # 1. Ordinary user gets map when explore is enabled for all (no explicit map row)
        db_explore = mock_db([
            FeatureRollout(feature_key="explore", status="enabled", audience="all", revision=1),
            FeatureRollout(feature_key="food_discounts", status="hidden", audience="all", revision=1),
            FeatureRollout(feature_key="opportunities", status="hidden", audience="all", revision=1),
        ])
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.org"}):
            feats = {item["key"]: item for item in await effective_features(db_explore, regular_user)}
            self.assertTrue(feats["map"]["available"])
            await feature_gate("map")(user=regular_user, db=db_explore)

        # 2. Ordinary user gets map when only food_discounts is enabled for all
        db_food = mock_db([
            FeatureRollout(feature_key="explore", status="hidden", audience="all", revision=1),
            FeatureRollout(feature_key="opportunities", status="hidden", audience="all", revision=1),
            FeatureRollout(feature_key="food_discounts", status="enabled", audience="all", revision=1),
        ])
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.org"}):
            feats = {item["key"]: item for item in await effective_features(db_food, regular_user)}
            self.assertTrue(feats["map"]["available"])
            await feature_gate("map")(user=regular_user, db=db_food)

        # 3. Ordinary user is blocked when all discovery dependencies are hidden
        db_none = mock_db([
            FeatureRollout(feature_key="explore", status="hidden", audience="all", revision=1),
            FeatureRollout(feature_key="opportunities", status="hidden", audience="all", revision=1),
            FeatureRollout(feature_key="food_discounts", status="hidden", audience="all", revision=1),
        ])
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.org"}):
            feats = {item["key"]: item for item in await effective_features(db_none, regular_user)}
            self.assertFalse(feats["map"]["available"])
            from fastapi import HTTPException
            with self.assertRaises(HTTPException) as exc:
                await feature_gate("map")(user=regular_user, db=db_none)
            self.assertEqual(exc.exception.status_code, 403)
            # Owner with beta/owner rollout still blocked if dependencies explicitly hidden
            feats_owner = {item["key"]: item for item in await effective_features(db_none, owner_user)}
            self.assertFalse(feats_owner["map"]["available"])

        # 4. Explicit hidden policy on map overrides dependencies
        hidden_map = FeatureRollout(feature_key="map", status="hidden", audience="all", revision=2)
        db_hidden_map = mock_db(
            [
                FeatureRollout(feature_key="explore", status="enabled", audience="all", revision=1),
                hidden_map,
            ],
            explicit_map=hidden_map,
        )
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.org"}):
            feats = {item["key"]: item for item in await effective_features(db_hidden_map, regular_user)}
            self.assertFalse(feats["map"]["available"])
            from fastapi import HTTPException
            with self.assertRaises(HTTPException) as exc:
                await feature_gate("map")(user=regular_user, db=db_hidden_map)
            self.assertEqual(exc.exception.status_code, 403)


@unittest.skipUnless(HAS_AIOSQLITE, "aiosqlite + sqlite3 required")
class MapExplorerSqliteIntegrationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.Session = async_sessionmaker(self.engine, expire_on_commit=False)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_multi_layer_grouping_centroids_online_and_backfill(self):
        today = date.today()
        user = {"sub": "owner-sub", "email": "owner@example.org"}
        shared_venue = "國立臺灣文學館（臺南市中西區中正路1號）"
        shared_key = compute_location_key("臺南市", "中西區", shared_venue)

        async with self.Session() as db:
            db.add_all([
                FeatureRollout(feature_key="explore", status="enabled", audience="all", revision=1),
                FeatureRollout(feature_key="food_discounts", status="enabled", audience="all", revision=1),
            ])
            db.add_all([
                CuratedActivity(
                    identity_key="a" * 64,
                    handoff_event_key="act:1",
                    parent_event_key="act:1",
                    occurrence_key="main",
                    title="文學館故事時間 A",
                    original_url="https://example.org/events/1",
                    city="臺南市",
                    starts_on=today + timedelta(days=2),
                    importance=5,
                    limited_offer=True,
                    fee_kind="free",
                    handoff_details={
                        "district": "中西區",
                        "venue": shared_venue,
                        "official_url": "https://example.org/events/1",
                        "registration_url": "https://example.org/events/1/register",
                        "verification_status": "verified",
                    },
                ),
                CuratedActivity(
                    identity_key="b" * 64,
                    handoff_event_key="act:2",
                    parent_event_key="act:2",
                    occurrence_key="main",
                    title="文學館特展 B",
                    original_url="https://example.org/events/2",
                    city="臺南市",
                    starts_on=today + timedelta(days=3),
                    importance=3,
                    fee_kind="free",
                    handoff_details={
                        "district": "中西區",
                        "venue": shared_venue,
                        "official_url": "https://example.org/events/2",
                        "verification_status": "verified",
                    },
                ),
                CuratedActivity(
                    identity_key="c" * 64,
                    handoff_event_key="act:3",
                    parent_event_key="act:3",
                    occurrence_key="main",
                    title="復興山林散策",
                    original_url="https://example.org/events/3",
                    city="桃園市",
                    starts_on=today + timedelta(days=4),
                    importance=3,
                    handoff_details={
                        "district": "復興區",
                        "venue": "桃園市復興區",
                        "official_url": "https://example.org/events/3",
                        "verification_status": "pending_review",
                    },
                ),
                CuratedActivity(
                    identity_key="d" * 64,
                    handoff_event_key="act:4",
                    parent_event_key="act:4",
                    occurrence_key="main",
                    title="線上藝文講座",
                    original_url="https://example.org/events/4",
                    city="全臺／線上",
                    starts_on=today + timedelta(days=5),
                    importance=3,
                    handoff_details={
                        "venue": "線上（連結於主辦共筆）",
                        "official_url": "https://example.org/events/4",
                    },
                ),
            ])
            await db.flush()

            db.add(
                GeoLocation(
                    location_key=shared_key,
                    city="臺南市",
                    district="中西區",
                    raw_query=shared_venue,
                    latitude=Decimal("22.991800"),
                    longitude=Decimal("120.204400"),
                    precision="exact_address",
                    provider="google_geocoding",
                    status="ok",
                )
            )
            await db.commit()

            await upsert_food_discounts_batch(
                db,
                [
                    FoodDiscountIn(
                        candidate_key="FOOD-TPE-01",
                        city="台北市",
                        district="台北市大安區",
                        merchant="大安茶飲",
                        category="手搖飲",
                        offer_summary="純茶買一送一",
                        offer_type="買一送一",
                        address="台北市大安區復興南路一段100號",
                        source_url="https://example.org/food/1",
                        first_seen_on=today,
                    ),
                    FoodDiscountIn(
                        candidate_key="FOOD-WIDE-02",
                        city="雙北",
                        district="未指定",
                        merchant="雙北連鎖咖啡",
                        category="咖啡甜點",
                        offer_summary="第二杯半價",
                        offer_type="第二杯半價",
                        source_url="https://example.org/food/2",
                        first_seen_on=today,
                    ),
                ],
            )

            # 1. Activities only with approximate enabled:
            res_act = await list_map_items(
                Response(),
                layers="activities",
                include_approximate=True,
                _user=user,
                db=db,
            )
            self.assertEqual(res_act["summary"]["points_count"], 2)
            self.assertEqual(res_act["summary"]["exact_items_count"], 2)
            self.assertEqual(res_act["summary"]["approximate_items_count"], 1)
            self.assertEqual(res_act["summary"]["unmapped_count"], 1)

            exact_pt = next(p for p in res_act["points"] if not p["is_approximate"])
            self.assertEqual(exact_pt["count"], 2)
            self.assertTrue(exact_pt["has_priority"])
            self.assertEqual(exact_pt["geo_precision"], "exact_address")
            self.assertEqual(len(exact_pt["items"][0]["group_items"]), 1)

            # 2. Exclude approximate moves centroid to unmapped:
            res_no_approx = await list_map_items(
                Response(),
                layers="activities",
                include_approximate=False,
                _user=user,
                db=db,
            )
            self.assertEqual(res_no_approx["summary"]["points_count"], 1)
            self.assertEqual(res_no_approx["summary"]["unmapped_count"], 2)

            # 3. Backfill geocodes the uncached food street address using mocked Google API:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {
                "status": "OK",
                "results": [{
                    "formatted_address": "106台灣台北市大安區復興南路一段100號",
                    "place_id": "place-daan",
                    "types": ["street_address"],
                    "address_components": [{"long_name": "台北市", "short_name": "台北市"}],
                    "geometry": {
                        "location": {"lat": 25.0431, "lng": 121.5437},
                        "location_type": "ROOFTOP",
                    },
                }],
            }
            mock_client = AsyncMock()
            mock_client.get.return_value = mock_resp

            with patch.dict(os.environ, {"GOOGLE_MAPS_SERVER_API_KEY": "server-key"}):
                stats = await backfill_geo_locations(
                    db,
                    layers=("activities", "food_discounts"),
                    limit=50,
                    client=mock_client,
                )
            self.assertEqual(stats["geocoded_ok"], 1)
            self.assertEqual(stats["already_cached"], 1)
            self.assertEqual(stats["local_resolved"], 3)

            # 4. Combined overlay returns exact food + exact activity + centroid points:
            res_both = await list_map_items(
                Response(),
                layers="activities,food_discounts",
                include_approximate=True,
                _user=user,
                db=db,
            )
            self.assertEqual(res_both["summary"]["activities_count"], 4)
            self.assertEqual(res_both["summary"]["food_discounts_count"], 2)
            self.assertEqual(res_both["summary"]["points_count"], 3)
            self.assertEqual(res_both["summary"]["unmapped_count"], 2)
            food_pt = next(p for p in res_both["points"] if "food_discounts" in p["layers"])
            self.assertEqual(food_pt["geo_precision"], "exact_address")
            self.assertAlmostEqual(food_pt["lat"], 25.0431, places=4)


if __name__ == "__main__":
    unittest.main()
