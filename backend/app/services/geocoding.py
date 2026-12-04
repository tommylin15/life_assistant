"""Taiwan-aware geocoding, precision classification, and DB cache backfill."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import os
import re
from urllib.parse import quote_plus

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.curated import CuratedActivity
from app.models.food_discount import FoodDiscount
from app.models.geo_location import GeoLocation

TAIPEI = timezone(timedelta(hours=8))

GOOGLE_GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"

TAIWAN_CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "臺北市": (25.0375, 121.5637),
    "新北市": (25.0123, 121.4657),
    "基隆市": (25.1283, 121.7419),
    "桃園市": (24.9936, 121.3010),
    "新竹市": (24.8066, 120.9686),
    "新竹縣": (24.8387, 121.0177),
    "苗栗縣": (24.5602, 120.8214),
    "臺中市": (24.1477, 120.6736),
    "彰化縣": (24.0757, 120.5446),
    "南投縣": (23.9157, 120.6869),
    "雲林縣": (23.7092, 120.4313),
    "嘉義市": (23.4801, 120.4491),
    "嘉義縣": (23.4589, 120.2929),
    "臺南市": (22.9997, 120.2270),
    "高雄市": (22.6273, 120.3014),
    "屏東縣": (22.6690, 120.4861),
    "宜蘭縣": (24.7570, 121.7533),
    "花蓮縣": (23.9911, 121.6112),
    "臺東縣": (22.7583, 121.1444),
    "澎湖縣": (23.5712, 119.5793),
    "金門縣": (24.4367, 118.3186),
    "連江縣": (26.1588, 119.9513),
}

TAIWAN_DISTRICT_CENTROIDS: dict[tuple[str, str], tuple[float, float]] = {
    # 臺北市 (12)
    ("臺北市", "中正區"): (25.0324, 121.5199),
    ("臺北市", "大同區"): (25.0631, 121.5133),
    ("臺北市", "中山區"): (25.0685, 121.5382),
    ("臺北市", "松山區"): (25.0542, 121.5576),
    ("臺北市", "大安區"): (25.0267, 121.5436),
    ("臺北市", "萬華區"): (25.0294, 121.4970),
    ("臺北市", "信義區"): (25.0306, 121.5720),
    ("臺北市", "士林區"): (25.0928, 121.5245),
    ("臺北市", "北投區"): (25.1324, 121.5014),
    ("臺北市", "內湖區"): (25.0835, 121.5924),
    ("臺北市", "南港區"): (25.0553, 121.6171),
    ("臺北市", "文山區"): (24.9929, 121.5704),
    # 新北市 (29)
    ("新北市", "板橋區"): (25.0114, 121.4628),
    ("新北市", "三重區"): (25.0615, 121.4881),
    ("新北市", "中和區"): (24.9994, 121.4981),
    ("新北市", "永和區"): (25.0079, 121.5159),
    ("新北市", "新莊區"): (25.0359, 121.4504),
    ("新北市", "新店區"): (24.9675, 121.5417),
    ("新北市", "樹林區"): (24.9912, 121.4205),
    ("新北市", "鶯歌區"): (24.9554, 121.3543),
    ("新北市", "三峽區"): (24.9344, 121.3690),
    ("新北市", "淡水區"): (25.1695, 121.4408),
    ("新北市", "汐止區"): (25.0621, 121.6584),
    ("新北市", "瑞芳區"): (25.1089, 121.8100),
    ("新北市", "土城區"): (24.9722, 121.4434),
    ("新北市", "蘆洲區"): (25.0849, 121.4737),
    ("新北市", "五股區"): (25.0827, 121.4381),
    ("新北市", "泰山區"): (25.0588, 121.4308),
    ("新北市", "林口區"): (25.0775, 121.3916),
    ("新北市", "深坑區"): (25.0023, 121.6156),
    ("新北市", "石碇區"): (24.9918, 121.6588),
    ("新北市", "坪林區"): (24.9373, 121.7112),
    ("新北市", "三芝區"): (25.2577, 121.5008),
    ("新北市", "石門區"): (25.2903, 121.5685),
    ("新北市", "八里區"): (25.1467, 121.3982),
    ("新北市", "平溪區"): (25.0258, 121.7386),
    ("新北市", "雙溪區"): (25.0338, 121.8657),
    ("新北市", "貢寮區"): (25.0219, 121.9082),
    ("新北市", "金山區"): (25.2219, 121.6344),
    ("新北市", "萬里區"): (25.1795, 121.6889),
    ("新北市", "烏來區"): (24.8654, 121.5513),
    # 桃園市主要行政區
    ("桃園市", "桃園區"): (24.9936, 121.3010),
    ("桃園市", "中壢區"): (24.9537, 121.2257),
    ("桃園市", "平鎮區"): (24.9457, 121.2183),
    ("桃園市", "八德區"): (24.9286, 121.2846),
    ("桃園市", "楊梅區"): (24.9076, 121.1458),
    ("桃園市", "蘆竹區"): (25.0456, 121.2950),
    ("桃園市", "大溪區"): (24.8805, 121.2869),
    ("桃園市", "龍潭區"): (24.8639, 121.2165),
    ("桃園市", "龜山區"): (24.9925, 121.3377),
    ("桃園市", "大園區"): (25.0645, 121.2016),
    ("桃園市", "復興區"): (24.8211, 121.3517),
    # 臺中市主要行政區
    ("臺中市", "中區"): (24.1436, 120.6795),
    ("臺中市", "東區"): (24.1369, 120.6968),
    ("臺中市", "南區"): (24.1197, 120.6626),
    ("臺中市", "西區"): (24.1419, 120.6634),
    ("臺中市", "北區"): (24.1592, 120.6819),
    ("臺中市", "西屯區"): (24.1654, 120.6409),
    ("臺中市", "南屯區"): (24.1387, 120.6357),
    ("臺中市", "北屯區"): (24.1823, 120.6869),
    ("臺中市", "豐原區"): (24.2521, 120.7185),
    ("臺中市", "東勢區"): (24.2587, 120.8277),
    ("臺中市", "清水區"): (24.2686, 120.5597),
    ("臺中市", "大里區"): (24.0994, 120.6773),
    ("臺中市", "太平區"): (24.1264, 120.7185),
    ("臺中市", "霧峰區"): (24.0615, 120.7002),
    ("臺中市", "烏日區"): (24.1045, 120.6238),
    # 臺南市主要行政區
    ("臺南市", "中西區"): (22.9927, 120.2050),
    ("臺南市", "東區"): (22.9806, 120.2286),
    ("臺南市", "南區"): (22.9612, 120.1886),
    ("臺南市", "北區"): (23.0108, 120.2059),
    ("臺南市", "安平區"): (22.9985, 120.1619),
    ("臺南市", "安南區"): (23.0472, 120.1846),
    ("臺南市", "永康區"): (23.0260, 120.2570),
    ("臺南市", "鹽水區"): (23.3198, 120.2663),
    ("臺南市", "新營區"): (23.3102, 120.3167),
    ("臺南市", "善化區"): (23.1322, 120.2968),
    ("臺南市", "麻豆區"): (23.1819, 120.2484),
    # 高雄市主要行政區
    ("高雄市", "鹽埕區"): (22.6247, 120.2830),
    ("高雄市", "鼓山區"): (22.6368, 120.2801),
    ("高雄市", "左營區"): (22.6901, 120.2932),
    ("高雄市", "楠梓區"): (22.7285, 120.3282),
    ("高雄市", "三民區"): (22.6476, 120.3230),
    ("高雄市", "新興區"): (22.6311, 120.3046),
    ("高雄市", "前金區"): (22.6267, 120.2943),
    ("高雄市", "苓雅區"): (22.6218, 120.3125),
    ("高雄市", "前鎮區"): (22.5865, 120.3156),
    ("高雄市", "旗津區"): (22.6054, 120.2683),
    ("高雄市", "小港區"): (22.5641, 120.3621),
    ("高雄市", "鳳山區"): (22.6272, 120.3578),
    ("高雄市", "岡山區"): (22.7963, 120.2958),
    ("高雄市", "旗山區"): (22.8884, 120.4815),
    ("高雄市", "美濃區"): (22.9001, 120.5416),
    ("高雄市", "彌陀區"): (22.7829, 120.2469),
    ("高雄市", "永安區"): (22.8186, 120.2254),
}

CITY_ENGLISH_ALIASES: dict[str, tuple[str, ...]] = {
    "臺北市": ("taipei city", "taipei"),
    "新北市": ("new taipei city", "new taipei"),
    "基隆市": ("keelung city", "keelung"),
    "桃園市": ("taoyuan city", "taoyuan"),
    "新竹市": ("hsinchu city",),
    "新竹縣": ("hsinchu county",),
    "苗栗縣": ("miaoli county", "miaoli"),
    "臺中市": ("taichung city", "taichung"),
    "彰化縣": ("changhua county", "changhua"),
    "南投縣": ("nantou county", "nantou"),
    "雲林縣": ("yunlin county", "yunlin"),
    "嘉義市": ("chiayi city",),
    "嘉義縣": ("chiayi county",),
    "臺南市": ("tainan city", "tainan"),
    "高雄市": ("kaohsiung city", "kaohsiung"),
    "屏東縣": ("pingtung county", "pingtung"),
    "宜蘭縣": ("yilan county", "yilan"),
    "花蓮縣": ("hualien county", "hualien"),
    "臺東縣": ("taitung county", "taitung"),
    "澎湖縣": ("penghu county", "penghu"),
    "金門縣": ("kinmen county", "kinmen"),
    "連江縣": ("lienchiang county", "lienchiang", "matsu"),
}

_SHORT_CITY_MAP = {
    "台北": "臺北市",
    "臺北": "臺北市",
    "新北": "新北市",
    "基隆": "基隆市",
    "桃園": "桃園市",
    "台中": "臺中市",
    "臺中": "臺中市",
    "彰化": "彰化縣",
    "南投": "南投縣",
    "雲林": "雲林縣",
    "台南": "臺南市",
    "臺南": "臺南市",
    "高雄": "高雄市",
    "屏東": "屏東縣",
    "宜蘭": "宜蘭縣",
    "花蓮": "花蓮縣",
    "台東": "臺東縣",
    "臺東": "臺東縣",
    "澎湖": "澎湖縣",
    "金門": "金門縣",
    "連江": "連江縣",
    "馬祖": "連江縣",
}

_ONLINE_TOKENS = (
    "google meet",
    "zoom",
    "microsoft teams",
    "teams",
    "opentix 官方網站或app",
    "線上直播",
    "線上活動",
    "網路活動",
    "全臺／線上",
    "全國線上",
    "線上報名徵件",
)
_WIDE_PLACE_EXACT = {
    "未指定",
    "未分區",
    "各門市",
    "雙北通用",
    "雙北門市",
    "全台門市",
    "全臺門市",
    "全國門市",
    "全門市",
    "依各門市",
    "詳見官網",
    "線上",
    "線上（連結於主辦共筆）",
}
_MULTI_VENUE_TOKENS = ("全台", "全臺", "全國", "巡迴", "各區", "各地", "全縣", "全市")
_STREET_ADDR_RE = re.compile(r"(?:[路街道巷弄段]\s*[一二三四五六七八九十\d]*\s*\d*號|\d+號|[路街道]\s*[一二三四五六七八九十\d]+段)")
_PAREN_SEGMENT_RE = re.compile(r"[（(]([^()（）]{4,180})[）)]")


@dataclass(frozen=True)
class LocationClassification:
    location_key: str
    normalized_city: str | None
    normalized_district: str | None
    raw_query: str
    geocode_query: str
    kind: str  # online | district_only | exact_address | venue_poi | multi_venue
    is_multi_venue: bool


def get_maps_browser_api_key() -> str:
    for candidate in (
        os.environ.get("GOOGLE_MAPS_BROWSER_API_KEY", ""),
        settings.google_maps_browser_api_key,
        os.environ.get("GOOGLE_MAPS_API_KEY", ""),
        settings.google_maps_api_key,
    ):
        value = (candidate or "").strip()
        if value:
            return value
    return ""


def get_maps_server_api_key() -> str:
    for candidate in (
        os.environ.get("GOOGLE_MAPS_SERVER_API_KEY", ""),
        settings.google_maps_server_api_key,
        os.environ.get("GOOGLE_MAPS_API_KEY", ""),
        settings.google_maps_api_key,
    ):
        value = (candidate or "").strip()
        if value:
            return value
    return ""


def get_maps_map_id() -> str:
    for candidate in (
        os.environ.get("GOOGLE_MAPS_MAP_ID", ""),
        settings.google_maps_map_id,
    ):
        value = (candidate or "").strip()
        if value:
            return value
    return ""


def _collapse_ws(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


def normalize_taiwan_city(city: str | None) -> str | None:
    text = _collapse_ws(city)
    if not text:
        return None
    canonical = text.replace("台", "臺")
    if canonical in TAIWAN_CITY_CENTROIDS:
        return canonical
    if canonical in _SHORT_CITY_MAP:
        return _SHORT_CITY_MAP[canonical]
    return text


def _split_city_district(city: str | None, district: str | None) -> tuple[str | None, str | None]:
    norm_city = normalize_taiwan_city(city)
    raw_dist = _collapse_ws(district)
    if not raw_dist:
        return (norm_city if norm_city in TAIWAN_CITY_CENTROIDS else norm_city), None

    first_dist = re.split(r"[/／、,]", raw_dist)[0].strip()
    canonical_dist = first_dist.replace("台", "臺")
    for candidate_city in TAIWAN_CITY_CENTROIDS:
        if canonical_dist.startswith(candidate_city):
            if norm_city not in TAIWAN_CITY_CENTROIDS:
                norm_city = candidate_city
            remainder = canonical_dist[len(candidate_city):].strip()
            return norm_city, remainder or None
    return norm_city, canonical_dist


def lookup_taiwan_centroid(city: str | None, district: str | None) -> tuple[float, float] | None:
    norm_city, clean_dist = _split_city_district(city, district)
    if norm_city not in TAIWAN_CITY_CENTROIDS:
        return None
    if clean_dist and (norm_city, clean_dist) in TAIWAN_DISTRICT_CENTROIDS:
        return TAIWAN_DISTRICT_CENTROIDS[(norm_city, clean_dist)]
    return TAIWAN_CITY_CENTROIDS.get(norm_city)


def compute_location_key(city: str | None, district: str | None, place_text: str | None) -> str:
    norm_city, clean_dist = _split_city_district(city, district)
    clean_place = _collapse_ws(place_text)
    payload = f"{norm_city or ''}|{clean_dist or ''}|{clean_place}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _has_street_address(text: str) -> bool:
    return bool(_STREET_ADDR_RE.search(text))


def _extract_parenthesized_address(text: str) -> str | None:
    for match in _PAREN_SEGMENT_RE.finditer(text):
        inner = match.group(1).strip()
        if _has_street_address(inner):
            return inner
    return None


def _is_city_or_district_only(text: str, norm_city: str | None, clean_dist: str | None) -> bool:
    if not text:
        return True
    canon = text.replace("台", "臺")
    candidates = {
        c for c in (
            norm_city,
            clean_dist,
            f"{norm_city or ''}{clean_dist or ''}",
            f"{norm_city or ''} {clean_dist or ''}".strip(),
        ) if c
    }
    if canon in candidates:
        return True
    if len(canon) <= 7 and (canon.endswith(("區", "鄉", "鎮", "市", "縣")) or canon in TAIWAN_CITY_CENTROIDS):
        return True
    return False


def _prefix_city_district(query: str, norm_city: str | None, clean_dist: str | None) -> str:
    q = _collapse_ws(query)
    if not q:
        return " ".join(p for p in (norm_city, clean_dist) if p)
    canon_q = q.replace("台", "臺")
    parts: list[str] = []
    if norm_city and norm_city in TAIWAN_CITY_CENTROIDS and norm_city not in canon_q:
        parts.append(norm_city)
    if clean_dist and clean_dist not in canon_q and clean_dist not in ("未指定", "未分區"):
        parts.append(clean_dist)
    parts.append(q)
    if len(parts) == 1:
        return parts[0]
    if norm_city and parts[0] == norm_city and clean_dist and len(parts) >= 2 and parts[1] == clean_dist:
        prefix = f"{parts[0]}{parts[1]}"
        return f"{prefix} {' '.join(parts[2:])}".strip() if len(parts) > 2 else prefix
    return " ".join(parts)


def classify_location_input(
    city: str | None,
    district: str | None,
    place_text: str | None,
) -> LocationClassification:
    norm_city, clean_dist = _split_city_district(city, district)
    clean_place = _collapse_ws(place_text)
    loc_key = compute_location_key(city, district, place_text)

    city_lower = (norm_city or "").lower()
    place_lower = clean_place.lower()
    has_physical = _has_street_address(clean_place)

    has_hybrid_physical = bool(
        re.search(r"另有線上|[;；/／]\s*(?:同步|另)?線上", clean_place)
        and re.search(r"[樓廳館室院場園路街道巷弄號]", clean_place.split("；", 1)[0])
    )
    is_online = (
        not has_physical
        and not has_hybrid_physical
        and (
            city_lower in ("線上", "全臺／線上", "全國線上", "全台／線上")
            or clean_place.startswith("線上")
            or any(tok in place_lower for tok in _ONLINE_TOKENS)
            or any(tok in city_lower for tok in ("線上", "網路"))
        )
    )
    if is_online:
        return LocationClassification(
            location_key=loc_key,
            normalized_city=norm_city,
            normalized_district=clean_dist,
            raw_query=clean_place or (norm_city or ""),
            geocode_query="",
            kind="online",
            is_multi_venue=False,
        )

    is_wide_exact = (
        clean_place in _WIDE_PLACE_EXACT
        or bool(re.match(r"^(全台|全臺|全國|雙北)(各)?(門市|分店|地區|適用)?$", clean_place))
    )
    if is_wide_exact or _is_city_or_district_only(clean_place, norm_city, clean_dist):
        raw_q = " ".join(p for p in (norm_city, clean_dist, clean_place) if p).strip() or "臺灣"
        return LocationClassification(
            location_key=loc_key,
            normalized_city=norm_city,
            normalized_district=clean_dist,
            raw_query=raw_q,
            geocode_query="",
            kind="district_only",
            is_multi_venue=False,
        )

    is_multi = (
        clean_place.count("、") >= 2
        or clean_place.count("／") >= 2
        or clean_place.count("/") >= 2
        or any(tok in clean_place for tok in _MULTI_VENUE_TOKENS)
    )

    primary_target = clean_place
    if is_multi:
        segments = [s.strip() for s in re.split(r"[、；／/]", clean_place) if s.strip()]
        primary_target = segments[0] if segments else clean_place
        if (
            not primary_target
            or any(tok in primary_target for tok in _MULTI_VENUE_TOKENS)
            or _is_city_or_district_only(primary_target, norm_city, clean_dist)
        ):
            raw_q = _prefix_city_district(clean_place, norm_city, clean_dist)
            return LocationClassification(
                location_key=loc_key,
                normalized_city=norm_city,
                normalized_district=clean_dist,
                raw_query=raw_q[:600],
                geocode_query="",
                kind="district_only",
                is_multi_venue=True,
            )

    paren_addr = _extract_parenthesized_address(primary_target)
    if paren_addr:
        geocode_q = _prefix_city_district(paren_addr, norm_city, clean_dist)
        kind = "multi_venue" if is_multi else "exact_address"
    elif _has_street_address(primary_target):
        geocode_q = _prefix_city_district(primary_target, norm_city, clean_dist)
        kind = "multi_venue" if is_multi else "exact_address"
    else:
        geocode_q = _prefix_city_district(primary_target, norm_city, clean_dist)
        kind = "multi_venue" if is_multi else "venue_poi"

    raw_q = _prefix_city_district(clean_place, norm_city, clean_dist)
    return LocationClassification(
        location_key=loc_key,
        normalized_city=norm_city,
        normalized_district=clean_dist,
        raw_query=raw_q[:600],
        geocode_query=geocode_q[:600],
        kind=kind,
        is_multi_venue=is_multi,
    )


def build_google_maps_search_url(
    lat: float | None,
    lng: float | None,
    precision: str,
    city: str | None,
    district: str | None,
    place_text: str | None,
) -> str:
    if lat is not None and lng is not None and precision in (
        "exact_address",
        "venue_poi",
        "multi_venue_primary",
    ):
        return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lng:.6f}"
    norm_city, clean_dist = _split_city_district(city, district)
    clean_place = _collapse_ws(place_text)
    parts: list[str] = []
    for part in (norm_city, clean_dist, clean_place):
        if not part or part in ("未指定", "未分區", "雙北通用"):
            continue
        if any(part in existing for existing in parts):
            continue
        parts.append(part)
    query_text = " ".join(parts).strip()
    if not query_text:
        return "https://www.google.com/maps"
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(query_text)}"


def is_within_taiwan_bounds(lat: float, lng: float) -> bool:
    return 21.7 <= lat <= 26.5 and 118.0 <= lng <= 122.2


def matches_expected_city(result: dict, expected_city: str | None) -> bool:
    norm_expected = normalize_taiwan_city(expected_city)
    if not norm_expected or norm_expected not in TAIWAN_CITY_CENTROIDS:
        return True

    texts: list[str] = []
    formatted = result.get("formatted_address")
    if isinstance(formatted, str) and formatted:
        texts.append(formatted)
    for comp in result.get("address_components") or []:
        if isinstance(comp, dict):
            for key in ("long_name", "short_name"):
                val = comp.get(key)
                if isinstance(val, str) and val:
                    texts.append(val)

    combined_zh = " ".join(texts).replace("台", "臺")
    combined_en = combined_zh.lower()

    if norm_expected in combined_zh:
        return True
    expected_en = CITY_ENGLISH_ALIASES.get(norm_expected, ())
    if any(alias in combined_en for alias in expected_en):
        return True

    # Reject if another distinct Taiwan city/county clearly appears instead.
    for other_city, other_aliases in CITY_ENGLISH_ALIASES.items():
        if other_city == norm_expected:
            continue
        if other_city in combined_zh or any(alias in combined_en for alias in other_aliases):
            return False
    return True


async def geocode_query_google(
    query: str,
    *,
    expected_city: str | None,
    api_key: str,
    is_multi_venue: bool = False,
    client: httpx.AsyncClient | None = None,
) -> dict:
    if not query or not api_key:
        return {
            "latitude": None,
            "longitude": None,
            "precision": "unmapped",
            "provider": "none",
            "formatted_address": None,
            "google_place_id": None,
            "status": "error",
        }
    params = {
        "address": query,
        "region": "tw",
        "language": "zh-TW",
        "components": "country:TW",
        "key": api_key,
    }
    try:
        if client is not None:
            resp = await client.get(GOOGLE_GEOCODE_URL, params=params, timeout=10.0)
        else:
            async with httpx.AsyncClient(timeout=10.0) as local_client:
                resp = await local_client.get(GOOGLE_GEOCODE_URL, params=params)
        if resp.status_code != 200:
            return {
                "latitude": None,
                "longitude": None,
                "precision": "unmapped",
                "provider": "google_geocoding",
                "formatted_address": None,
                "google_place_id": None,
                "status": "error",
            }
        payload = resp.json()
    except Exception:
        return {
            "latitude": None,
            "longitude": None,
            "precision": "unmapped",
            "provider": "google_geocoding",
            "formatted_address": None,
            "google_place_id": None,
            "status": "error",
        }

    api_status = str(payload.get("status") or "")
    results = payload.get("results") or []
    if api_status == "ZERO_RESULTS" or (api_status == "OK" and not results):
        return {
            "latitude": None,
            "longitude": None,
            "precision": "unmapped",
            "provider": "google_geocoding",
            "formatted_address": None,
            "google_place_id": None,
            "status": "zero_results",
        }
    if api_status != "OK":
        return {
            "latitude": None,
            "longitude": None,
            "precision": "unmapped",
            "provider": "google_geocoding",
            "formatted_address": None,
            "google_place_id": None,
            "status": "error",
        }

    top = results[0]
    geom = top.get("geometry") or {}
    loc = geom.get("location") or {}
    try:
        lat = float(loc["lat"])
        lng = float(loc["lng"])
    except (KeyError, TypeError, ValueError):
        return {
            "latitude": None,
            "longitude": None,
            "precision": "unmapped",
            "provider": "google_geocoding",
            "formatted_address": None,
            "google_place_id": None,
            "status": "error",
        }

    formatted = str(top.get("formatted_address") or "")[:600] or None
    place_id = str(top.get("place_id") or "")[:255] or None

    if not is_within_taiwan_bounds(lat, lng):
        return {
            "latitude": None,
            "longitude": None,
            "precision": "unmapped",
            "provider": "google_geocoding",
            "formatted_address": formatted,
            "google_place_id": place_id,
            "status": "out_of_bounds",
        }
    if not matches_expected_city(top, expected_city):
        return {
            "latitude": None,
            "longitude": None,
            "precision": "unmapped",
            "provider": "google_geocoding",
            "formatted_address": formatted,
            "google_place_id": place_id,
            "status": "city_mismatch",
        }

    loc_type = str(geom.get("location_type") or "")
    types = set(top.get("types") or [])
    if is_multi_venue:
        precision = "multi_venue_primary"
    elif loc_type in ("ROOFTOP", "RANGE_INTERPOLATED") or _has_street_address(query):
        precision = "exact_address"
    elif loc_type == "APPROXIMATE" and any(t.startswith("administrative_area") or t == "locality" for t in types):
        precision = "district_centroid"
    else:
        precision = "venue_poi"

    return {
        "latitude": round(lat, 6),
        "longitude": round(lng, 6),
        "precision": precision,
        "provider": "google_geocoding",
        "formatted_address": formatted,
        "google_place_id": place_id,
        "status": "ok",
    }


async def upsert_geo_location(db: AsyncSession, record: dict) -> None:
    now = datetime.now(timezone.utc)
    lat = Decimal(str(round(float(record["latitude"]), 6))) if record.get("latitude") is not None else None
    lng = Decimal(str(round(float(record["longitude"]), 6))) if record.get("longitude") is not None else None
    values = {
        "location_key": record["location_key"],
        "city": (record.get("city") or None),
        "district": (record.get("district") or None),
        "raw_query": str(record.get("raw_query") or "")[:600],
        "latitude": lat,
        "longitude": lng,
        "precision": str(record.get("precision") or "unmapped")[:32],
        "provider": str(record.get("provider") or "none")[:32],
        "formatted_address": (record.get("formatted_address") or None),
        "google_place_id": (record.get("google_place_id") or None),
        "status": str(record.get("status") or "ok")[:24],
        "geocoded_at": now,
        "updated_at": now,
    }
    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    update_fields = {k: v for k, v in values.items() if k != "location_key"}
    if dialect_name == "postgresql":
        stmt = pg_insert(GeoLocation).values(**values).on_conflict_do_update(
            index_elements=[GeoLocation.location_key],
            set_=update_fields,
        )
        await db.execute(stmt)
    elif dialect_name == "sqlite":
        stmt = sqlite_insert(GeoLocation).values(**values).on_conflict_do_update(
            index_elements=[GeoLocation.location_key],
            set_=update_fields,
        )
        await db.execute(stmt)
    else:
        existing = await db.get(GeoLocation, values["location_key"])
        if existing is None:
            db.add(GeoLocation(**values))
        else:
            for k, v in update_fields.items():
                setattr(existing, k, v)


async def backfill_geo_locations(
    db: AsyncSession,
    *,
    layers: tuple[str, ...] = ("activities", "food_discounts"),
    limit: int = 100,
    dry_run: bool = False,
    force_retry_errors: bool = False,
    client: httpx.AsyncClient | None = None,
) -> dict:
    from app.api.curated import _active_activity_predicate
    from app.api.food_discounts import _active_discount_predicate

    today = datetime.now(TAIPEI).date()
    candidates: dict[str, LocationClassification] = {}

    if "activities" in layers:
        activity_rows = (
            await db.scalars(
                select(CuratedActivity).where(_active_activity_predicate(today, "explore"))
            )
        ).all()
        for row in activity_rows:
            details = row.handoff_details or {}
            cls = classify_location_input(
                row.city,
                details.get("district"),
                details.get("venue"),
            )
            candidates.setdefault(cls.location_key, cls)

    if "food_discounts" in layers:
        food_rows = (
            await db.scalars(
                select(FoodDiscount).where(_active_discount_predicate(today))
            )
        ).all()
        for row in food_rows:
            cls = classify_location_input(
                row.city,
                row.district,
                row.address or row.merchant,
            )
            candidates.setdefault(cls.location_key, cls)

    existing_map: dict[str, GeoLocation] = {}
    if candidates:
        existing_rows = (
            await db.scalars(
                select(GeoLocation).where(GeoLocation.location_key.in_(list(candidates.keys())))
            )
        ).all()
        existing_map = {row.location_key: row for row in existing_rows}

    server_key = get_maps_server_api_key()
    stats = {
        "candidates_total": len(candidates),
        "already_cached": 0,
        "local_resolved": 0,
        "geocoded_ok": 0,
        "geocoded_failed": 0,
        "skipped_no_api_key": 0,
        "skipped_limit": 0,
        "dry_run": dry_run,
        "api_key_configured": bool(server_key),
    }

    api_calls = 0
    for loc_key, cls in candidates.items():
        existing = existing_map.get(loc_key)
        if existing is not None:
            if existing.status == "ok" or not force_retry_errors:
                stats["already_cached"] += 1
                continue

        if cls.kind == "online":
            stats["local_resolved"] += 1
            if not dry_run:
                await upsert_geo_location(db, {
                    "location_key": loc_key,
                    "city": cls.normalized_city,
                    "district": cls.normalized_district,
                    "raw_query": cls.raw_query,
                    "latitude": None,
                    "longitude": None,
                    "precision": "unmapped",
                    "provider": "none",
                    "status": "ok",
                })
            continue

        if cls.kind == "district_only":
            centroid = lookup_taiwan_centroid(cls.normalized_city, cls.normalized_district)
            stats["local_resolved"] += 1
            if not dry_run:
                await upsert_geo_location(db, {
                    "location_key": loc_key,
                    "city": cls.normalized_city,
                    "district": cls.normalized_district,
                    "raw_query": cls.raw_query,
                    "latitude": centroid[0] if centroid else None,
                    "longitude": centroid[1] if centroid else None,
                    "precision": "district_centroid" if centroid else "unmapped",
                    "provider": "taiwan_centroid" if centroid else "none",
                    "status": "ok",
                })
            continue

        if not server_key:
            stats["skipped_no_api_key"] += 1
            continue
        if api_calls >= limit:
            stats["skipped_limit"] += 1
            continue

        api_calls += 1
        if dry_run:
            stats["geocoded_ok"] += 1
            continue

        geo = await geocode_query_google(
            cls.geocode_query,
            expected_city=cls.normalized_city,
            api_key=server_key,
            is_multi_venue=cls.is_multi_venue,
            client=client,
        )
        # If Google returned non-ok (or city mismatch / out_of_bounds), fall back
        # honestly to district_centroid if available, keeping diagnostic status.
        if geo["status"] != "ok":
            stats["geocoded_failed"] += 1
            centroid = lookup_taiwan_centroid(cls.normalized_city, cls.normalized_district)
            await upsert_geo_location(db, {
                "location_key": loc_key,
                "city": cls.normalized_city,
                "district": cls.normalized_district,
                "raw_query": cls.raw_query,
                "latitude": centroid[0] if centroid else None,
                "longitude": centroid[1] if centroid else None,
                "precision": "district_centroid" if centroid else "unmapped",
                "provider": "taiwan_centroid" if centroid else geo["provider"],
                "formatted_address": geo["formatted_address"],
                "google_place_id": geo["google_place_id"],
                "status": geo["status"],
            })
        else:
            stats["geocoded_ok"] += 1
            await upsert_geo_location(db, {
                "location_key": loc_key,
                "city": cls.normalized_city,
                "district": cls.normalized_district,
                "raw_query": cls.raw_query,
                **geo,
            })

    if not dry_run:
        await db.commit()
    return stats
