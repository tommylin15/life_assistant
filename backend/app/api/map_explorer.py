"""Unified multi-layer Google Maps API (curated activities + food discounts)."""
from datetime import date, datetime, timezone
import hashlib
import re
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import optional_current_user
from app.services.public_rate_limit import enforce_public_rate_limit
from app.api.curated import (
    REGIONS,
    TAIPEI,
    _activity_filters,
    _group_key_value,
    sanitize_handoff_details,
)
from app.api.food_discounts import FOOD_MACRO_CATEGORIES, _active_discount_predicate
from app.api.ui_policies import effective_features, owner_only
from app.db.session import get_db
from app.errors import current_request_id
from app.models.curated import CuratedActivity
from app.models.curated_actions import CuratedPersonalAction
from app.models.execution_log import ExecutionLog
from app.models.food_discount import FoodDiscount
from app.models.geo_location import GeoLocation
from app.services.geocoding import (
    backfill_geo_locations,
    build_google_maps_search_url,
    classify_location_input,
    get_maps_browser_api_key,
    get_maps_map_id,
    get_maps_server_api_key,
    lookup_taiwan_centroid,
    normalize_taiwan_city,
)

router = APIRouter(prefix="/map", tags=["map-explorer"])

VALID_LAYERS = ("activities", "food_discounts")
ALLOWED_ACTIVITY_QUICKS = frozenset({
    "all_latest",
    "latest",
    "latest_3d",
    "ongoing",
    "weekend",
    "next_7",
    "next_30",
    "free",
    "opening_soon",
    "opening_today",
    "closing_soon",
    "limited",
    "unknown_time",
})
_PRECISION_RANK = {
    "exact_address": 0,
    "venue_poi": 1,
    "multi_venue_primary": 2,
    "district_centroid": 3,
    "unmapped": 4,
}


async def _permitted_map_layers(db: AsyncSession, user: dict | None) -> list[str]:
    if (user is not None and not user) or not isinstance(db, AsyncSession):
        return list(VALID_LAYERS)
    features = await effective_features(db, user)
    available = {item["key"]: bool(item.get("available")) for item in features}
    layers: list[str] = []
    if available.get("explore") or available.get("opportunities"):
        layers.append("activities")
    if available.get("food_discounts"):
        layers.append("food_discounts")
    return layers


def _serialize_curated_row(row: CuratedActivity, *, saved: bool, is_anonymous: bool = False) -> dict:
    details = row.handoff_details or {}
    return {
        **{
            field: getattr(row, field)
            for field in (
                "identity_key",
                "title",
                "original_url",
                "occurrence_key",
                "summary",
                "city",
                "category",
                "starts_on",
                "ends_on",
                "fee_kind",
                "fee_amount",
                "benefit_value",
                "on_site_spending",
                "registration_required",
                "registration_status",
                "limited_offer",
                "registration_deadline",
                "created_at",
                "updated_at",
                "handoff_event_key",
                "parent_event_key",
            )
        },
        "handoff_details": sanitize_handoff_details(details, is_anonymous=is_anonymous),
        "tags": details.get("tags", []),
        "verification_status": details.get("verification_status", "unknown"),
        "saved": saved,
    }


def _clean_venue_label(
    layer: str,
    *,
    is_approx: bool,
    city: str | None,
    district: str | None,
    raw_place: str | None,
    fallback_title: str,
) -> str:
    if is_approx:
        prefix = "".join(p for p in (city or "", district or "") if p)
        return f"{prefix}（概略位置）" if prefix else "行政區概略位置"
    text = re.sub(r"\s+", " ", (raw_place or "")).strip()
    if text:
        short = re.split(r"[（(]", text, maxsplit=1)[0].strip()
        return (short or text)[:60]
    return fallback_title[:60]


@router.get("/config")
async def get_map_config(
    response: Response,
    request: Request = None,
    _user: dict | None = Depends(optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    is_anonymous = _user is None
    if is_anonymous:
        enforce_public_rate_limit(request, bucket_name="map_config")
    available_layers = await _permitted_map_layers(db, _user)
    if not available_layers:
        raise HTTPException(403, "Map features unavailable")
    browser_key = get_maps_browser_api_key()
    server_key = get_maps_server_api_key()
    map_id = get_maps_map_id()
    response.headers["Cache-Control"] = "public, max-age=60" if is_anonymous else "no-store"
    return {
        "configured": bool(browser_key),
        "provider": "google_maps",
        "browser_api_key": browser_key,
        "map_id": map_id,
        "geocoding_configured": False if is_anonymous else bool(server_key),
        "default_center": {"lat": 23.75, "lng": 120.95},
        "default_zoom": 8,
        "available_layers": available_layers,
    }


@router.get("/items")
async def list_map_items(
    response: Response,
    request: Request = None,
    layers: str = Query("activities", max_length=64),
    keyword: str | None = Query(None, max_length=120),
    region: Literal["north", "central", "south", "east", "islands"] | None = None,
    city: str | None = Query(None, max_length=100),
    district: str | None = Query(None, max_length=100),
    quick: str | None = Query(None, max_length=24),
    category: str | None = Query(None, max_length=100),
    fee_kind: Literal["free", "paid", "conditional_free", "unknown"] | None = None,
    verification_status: Literal["unknown", "pending_review", "verified"] | None = None,
    starts_from: date | None = None,
    saved_only: bool = False,
    food_category: str | None = Query(None, max_length=100),
    offer_type: Literal["bogo", "second_cup", "percent"] | None = None,
    include_approximate: bool = True,
    limit: int = Query(300, ge=1, le=500),
    _user: dict | None = Depends(optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    is_anonymous = _user is None
    if is_anonymous:
        enforce_public_rate_limit(request, bucket_name="map_items")
        if saved_only:
            raise HTTPException(401, "Login required to filter saved map items")
    # Normalize FastAPI Query descriptors when invoked directly in unit tests.
    if not isinstance(layers, str):
        layers = "activities"
    if not isinstance(keyword, (str, type(None))):
        keyword = None
    if not isinstance(city, (str, type(None))):
        city = None
    if not isinstance(district, (str, type(None))):
        district = None
    if not isinstance(quick, (str, type(None))):
        quick = None
    if not isinstance(category, (str, type(None))):
        category = None
    if not isinstance(food_category, (str, type(None))):
        food_category = None
    if not isinstance(limit, int):
        limit = 300

    requested_layers: list[str] = []
    for raw_part in layers.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if part not in VALID_LAYERS:
            raise HTTPException(422, f"Unsupported map layer: {part}")
        if part not in requested_layers:
            requested_layers.append(part)
    if not requested_layers:
        requested_layers = ["activities"]

    permitted = await _permitted_map_layers(db, _user)
    active_layers = [layer for layer in requested_layers if layer in permitted]
    if not active_layers:
        raise HTTPException(403, "Map layers unavailable")

    if quick and "activities" in active_layers and quick not in ALLOWED_ACTIVITY_QUICKS:
        raise HTTPException(422, "Unsupported quick filter")

    today = datetime.now(TAIPEI).date()
    candidates: list[dict] = []

    if "activities" in active_layers:
        saved_activity_ids: set[str] = set()
        saved_parent_groups: set[str] = set()
        user_sub = (_user or {}).get("sub", "")
        if user_sub:
            saved_rows = (
                await db.execute(
                    select(
                        CuratedPersonalAction.activity_id,
                        CuratedPersonalAction.payload,
                    ).where(
                        CuratedPersonalAction.kind == "save",
                        CuratedPersonalAction.active.is_(True),
                        CuratedPersonalAction.user_sub == user_sub,
                    )
                )
            ).all()
            for srow in saved_rows:
                if srow.activity_id:
                    saved_activity_ids.add(srow.activity_id)
                if isinstance(srow.payload, dict):
                    pg = srow.payload.get("parent_group")
                    if isinstance(pg, str) and pg:
                        saved_parent_groups.add(pg)

        stmt = _activity_filters(
            select(CuratedActivity),
            entry="explore",
            quick=quick,
            keyword=keyword,
            region=region,
            city=city,
            district=district,
            category=category,
            fee_kind=fee_kind,
            starts_from=starts_from,
            today=today,
            saved_only=saved_only,
            user_sub=user_sub,
        )
        if verification_status:
            stored_verification = func.coalesce(
                CuratedActivity.handoff_details["verification_status"].as_string(),
                literal("unknown"),
            )
            stmt = stmt.where(stored_verification == verification_status)

        skip_activities_query = False
        if saved_only:
            handoff_keys = [
                g[len("handoff:"):]
                for g in saved_parent_groups
                if g.startswith("handoff:")
            ]
            legacy_keys = [
                g[len("legacy:"):]
                for g in saved_parent_groups
                if g.startswith("legacy:")
            ]
            saved_preds = []
            if saved_activity_ids:
                saved_preds.append(CuratedActivity.identity_key.in_(saved_activity_ids))
            if legacy_keys:
                saved_preds.append(CuratedActivity.identity_key.in_(legacy_keys))
            if handoff_keys:
                saved_preds.append(CuratedActivity.parent_event_key.in_(handoff_keys))
                saved_preds.append(CuratedActivity.handoff_event_key.in_(handoff_keys))
            if saved_preds:
                stmt = stmt.where(or_(*saved_preds))
            else:
                skip_activities_query = True

        raw_rows = (
            []
            if skip_activities_query
            else (
                await db.scalars(
                    stmt.order_by(
                        CuratedActivity.created_at.desc(),
                        CuratedActivity.identity_key.asc(),
                    ).limit(limit * 4)
                )
            ).all()
        )

        grouped_rows: dict[str, list[CuratedActivity]] = {}
        group_order: list[str] = []
        for row in raw_rows:
            gkey = _group_key_value(row)
            if gkey not in grouped_rows:
                if len(group_order) >= limit:
                    continue
                grouped_rows[gkey] = []
                group_order.append(gkey)
            grouped_rows[gkey].append(row)

        for gkey in group_order:
            items = grouped_rows[gkey]
            items.sort(
                key=lambda r: (
                    0 if (r.handoff_details or {}).get("record_type") == "main" else 1,
                    r.identity_key,
                )
            )
            primary = items[0]
            details = primary.handoff_details or {}
            venue_text = details.get("venue") or primary.city
            dist_text = details.get("district")
            cls = classify_location_input(primary.city, dist_text, venue_text)
            official_url = details.get("official_url") or primary.original_url
            registration_url = details.get("registration_url")
            source_url = details.get("source_url") or primary.original_url
            is_saved = (
                gkey in saved_parent_groups
                or any(r.identity_key in saved_activity_ids for r in items)
            )
            serialized_group = [_serialize_curated_row(r, saved=is_saved, is_anonymous=is_anonymous) for r in items]

            candidates.append(
                {
                    "layer": "activities",
                    "id": primary.identity_key,
                    "group_key": gkey,
                    "title": primary.title,
                    "city": cls.normalized_city or primary.city,
                    "district": cls.normalized_district or dist_text,
                    "venue": details.get("venue") or "",
                    "organizer": details.get("organizer") or "",
                    "category": primary.category,
                    "starts_on": primary.starts_on.isoformat() if primary.starts_on else None,
                    "ends_on": primary.ends_on.isoformat() if primary.ends_on else None,
                    "start_at_tpe": details.get("start_at_tpe")
                    or (primary.starts_on.isoformat() if primary.starts_on else None),
                    "end_at_tpe": details.get("end_at_tpe")
                    or (primary.ends_on.isoformat() if primary.ends_on else None),
                    "registration_open_at_tpe": details.get("registration_open_at_tpe"),
                    "registration_deadline_at_tpe": details.get("registration_deadline_at_tpe")
                    or (
                        primary.registration_deadline.isoformat()
                        if primary.registration_deadline
                        else None
                    ),
                    "official_url": official_url,
                    "registration_url": registration_url,
                    "source_url": source_url,
                    "fee_kind": primary.fee_kind,
                    "fee_amount": str(primary.fee_amount) if primary.fee_amount is not None else None,
                    "limited_offer": bool(primary.limited_offer),
                    "importance": primary.importance,
                    "has_priority": bool(primary.limited_offer or primary.importance >= 5),
                    "verification_status": details.get("verification_status", "unknown"),
                    "eligibility_limit": details.get("eligibility_limit"),
                    "tags": details.get("tags", []),
                    "saved": is_saved,
                    "group_count": len(serialized_group),
                    "group_items": serialized_group,
                    "_cls": cls,
                    "_raw_place": details.get("venue") or "",
                }
            )

    if "food_discounts" in active_layers:
        fstmt = select(FoodDiscount).where(_active_discount_predicate(today))
        if keyword:
            normalized_kw = re.sub(r"\s+", " ", keyword).strip()
            if normalized_kw:
                pattern = (
                    "%"
                    + normalized_kw.replace("\\", "\\\\")
                    .replace("%", r"\%")
                    .replace("_", r"\_")
                    + "%"
                )
                fstmt = fstmt.where(
                    or_(
                        FoodDiscount.merchant.ilike(pattern, escape="\\"),
                        FoodDiscount.offer_summary.ilike(pattern, escape="\\"),
                        FoodDiscount.district.ilike(pattern, escape="\\"),
                        FoodDiscount.address.ilike(pattern, escape="\\"),
                        FoodDiscount.notes.ilike(pattern, escape="\\"),
                        FoodDiscount.category.ilike(pattern, escape="\\"),
                    )
                )
        if region and not city:
            fstmt = fstmt.where(
                or_(
                    FoodDiscount.city.in_(REGIONS[region]),
                    *(FoodDiscount.district.ilike(f"%{c}%") for c in REGIONS[region]),
                )
            )
        if city:
            if city == "雙北通用":
                fstmt = fstmt.where(
                    or_(
                        FoodDiscount.city == "雙北",
                        FoodDiscount.city.is_(None),
                        FoodDiscount.district.ilike("%未指定%"),
                        FoodDiscount.district.ilike("%未分區%"),
                        FoodDiscount.district.ilike("%雙北%"),
                    )
                )
            else:
                norm_c = normalize_taiwan_city(city) or city
                alt_c = norm_c.replace("臺", "台")
                city_variants = tuple({city, norm_c, alt_c})
                fstmt = fstmt.where(
                    or_(
                        FoodDiscount.city.in_(city_variants),
                        *(FoodDiscount.district.ilike(f"%{cv}%") for cv in city_variants),
                    )
                )
        if district:
            fstmt = fstmt.where(FoodDiscount.district.ilike(f"%{district}%"))
        if food_category:
            if food_category in FOOD_MACRO_CATEGORIES:
                kws = FOOD_MACRO_CATEGORIES[food_category]
                fstmt = fstmt.where(
                    or_(*(FoodDiscount.category.ilike(f"%{kw}%") for kw in kws))
                )
            else:
                fstmt = fstmt.where(FoodDiscount.category == food_category)
        if offer_type == "bogo":
            fstmt = fstmt.where(
                or_(
                    FoodDiscount.offer_type.ilike("%買%送%"),
                    FoodDiscount.offer_summary.ilike("%買一送一%"),
                    FoodDiscount.offer_summary.ilike("%買2送2%"),
                    FoodDiscount.offer_summary.ilike("%買7送7%"),
                )
            )
        elif offer_type == "second_cup":
            fstmt = fstmt.where(
                or_(
                    FoodDiscount.offer_type.ilike("%第二%"),
                    FoodDiscount.offer_summary.ilike("%第二杯%"),
                    FoodDiscount.offer_summary.ilike("%第二件%"),
                )
            )
        elif offer_type == "percent":
            fstmt = fstmt.where(
                or_(
                    FoodDiscount.offer_type.ilike("%百分比%"),
                    FoodDiscount.offer_type.ilike("%票券%"),
                    FoodDiscount.offer_summary.ilike("%折%"),
                )
            )

        food_rows = (
            await db.scalars(
                fstmt.order_by(
                    FoodDiscount.first_seen_on.desc().nulls_last(),
                    FoodDiscount.updated_at.desc(),
                    FoodDiscount.candidate_key.asc(),
                ).limit(limit)
            )
        ).all()

        for row in food_rows:
            cls = classify_location_input(row.city, row.district, row.address)
            raw_place = row.address or row.merchant
            candidates.append(
                {
                    "layer": "food_discounts",
                    "id": row.candidate_key,
                    "candidate_key": row.candidate_key,
                    "title": row.merchant,
                    "merchant": row.merchant,
                    "offer_summary": row.offer_summary,
                    "offer_type": row.offer_type,
                    "nominal_discount": row.nominal_discount,
                    "category": row.category,
                    "city": cls.normalized_city or row.city,
                    "district": cls.normalized_district or row.district,
                    "address": row.address or "",
                    "venue": row.address or row.district or "",
                    "period_text": row.period_text,
                    "offer_ends_on": row.offer_ends_on.isoformat() if row.offer_ends_on else None,
                    "claim_deadline_on": (
                        row.claim_deadline_on.isoformat() if row.claim_deadline_on else None
                    ),
                    "official_url": row.source_url,
                    "source_url": row.source_url,
                    "notes": row.notes,
                    "disclosure": row.disclosure,
                    "has_priority": False,
                    "_cls": cls,
                    "_raw_place": raw_place,
                }
            )

    location_keys = list({c["_cls"].location_key for c in candidates})
    geo_map: dict[str, GeoLocation] = {}
    if location_keys:
        geo_rows = (
            await db.scalars(
                select(GeoLocation).where(GeoLocation.location_key.in_(location_keys))
            )
        ).all()
        geo_map = {row.location_key: row for row in geo_rows}

    point_buckets: dict[tuple[float, float, bool], dict] = {}
    unmapped: list[dict] = []
    exact_items_count = 0
    approximate_items_count = 0
    needs_geocoding_count = 0
    activities_count = 0
    food_discounts_count = 0

    for item in candidates:
        cls = item.pop("_cls")
        raw_place = item.pop("_raw_place")
        if item["layer"] == "activities":
            activities_count += 1
        else:
            food_discounts_count += 1

        cached = geo_map.get(cls.location_key)
        lat: float | None = None
        lng: float | None = None
        precision = "unmapped"
        needs_geocoding = False

        if cached is not None and cached.latitude is not None and cached.longitude is not None:
            lat = float(cached.latitude)
            lng = float(cached.longitude)
            precision = cached.precision
        elif cls.kind == "online" or (
            cached is not None and cached.status == "ok" and cached.precision == "unmapped"
        ):
            precision = "unmapped"
        else:
            centroid = lookup_taiwan_centroid(cls.normalized_city, cls.normalized_district)
            if centroid is not None:
                lat, lng = centroid
                precision = "district_centroid"
            needs_geocoding = cls.kind != "district_only"

        if needs_geocoding:
            needs_geocoding_count += 1

        item["geo_precision"] = precision
        item["is_multi_venue"] = cls.is_multi_venue
        item["google_maps_url"] = build_google_maps_search_url(
            lat,
            lng,
            precision,
            cls.normalized_city,
            cls.normalized_district,
            raw_place,
        )

        is_approx = precision == "district_centroid"
        if lat is None or lng is None or precision == "unmapped" or (is_approx and not include_approximate):
            unmapped.append(item)
            continue

        if is_approx:
            approximate_items_count += 1
        else:
            exact_items_count += 1

        lat5 = round(lat, 5)
        lng5 = round(lng, 5)
        bucket_key = (lat5, lng5, is_approx)
        bucket = point_buckets.get(bucket_key)
        if bucket is None:
            point_id = hashlib.sha256(
                f"{lat5:.5f}:{lng5:.5f}:{int(is_approx)}".encode("utf-8")
            ).hexdigest()[:16]
            bucket = {
                "point_id": point_id,
                "lat": lat5,
                "lng": lng5,
                "geo_precision": precision,
                "is_approximate": is_approx,
                "venue_label": _clean_venue_label(
                    item["layer"],
                    is_approx=is_approx,
                    city=item.get("city"),
                    district=item.get("district"),
                    raw_place=raw_place,
                    fallback_title=item.get("title", ""),
                ),
                "city": item.get("city"),
                "district": item.get("district"),
                "layers": [],
                "has_priority": False,
                "count": 0,
                "items": [],
            }
            point_buckets[bucket_key] = bucket

        if _PRECISION_RANK.get(precision, 9) < _PRECISION_RANK.get(bucket["geo_precision"], 9):
            bucket["geo_precision"] = precision
        if item["layer"] not in bucket["layers"]:
            bucket["layers"].append(item["layer"])
        if item.get("has_priority"):
            bucket["has_priority"] = True
        bucket["items"].append(item)
        bucket["count"] = len(bucket["items"])

    points = sorted(
        point_buckets.values(),
        key=lambda p: (
            1 if p["is_approximate"] else 0,
            0 if p["has_priority"] else 1,
            -p["count"],
            p["point_id"],
        ),
    )
    for point in points:
        point["layers"].sort()

    response.headers["Cache-Control"] = "public, max-age=60" if is_anonymous else "no-store"
    return {
        "points": points,
        "unmapped": unmapped,
        "summary": {
            "points_count": len(points),
            "mapped_items_count": exact_items_count + approximate_items_count,
            "unmapped_count": len(unmapped),
            "exact_items_count": exact_items_count,
            "approximate_items_count": approximate_items_count,
            "needs_geocoding_count": needs_geocoding_count,
            "activities_count": activities_count,
            "food_discounts_count": food_discounts_count,
            "permitted_layers": permitted,
        },
    }


@router.post("/geocode:backfill")
async def trigger_geocode_backfill(
    response: Response,
    layers: str = Query("activities,food_discounts", max_length=64),
    limit: int = Query(50, ge=1, le=200),
    dry_run: bool = False,
    force_retry_errors: bool = False,
    user: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    selected = tuple(
        part.strip()
        for part in layers.split(",")
        if part.strip() in VALID_LAYERS
    )
    if not selected:
        raise HTTPException(422, "At least one valid layer is required")

    stats = await backfill_geo_locations(
        db,
        layers=selected,
        limit=limit,
        dry_run=dry_run,
        force_retry_errors=force_retry_errors,
    )
    if not dry_run:
        db.add(
            ExecutionLog(
                id=str(uuid.uuid4()),
                request_id=current_request_id(),
                user_sub=user.get("sub", "owner"),
                action_type="map.geocode_backfill",
                provider="google_geocoding",
                status="success",
                result="completed",
                entity_type="geo_locations",
                summary=(
                    f"layers={','.join(selected)} geocoded={stats['geocoded_ok']} "
                    f"local={stats['local_resolved']} failed={stats['geocoded_failed']}"
                )[:500],
                finished_at=datetime.now(timezone.utc),
            )
        )
        await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return stats
