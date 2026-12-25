"""
Taiwan Activity Request Router & Adaptive Routing Cache.
Enables transparent routing between direct connections and asia-east1 Cloud Function Proxy,
with auto-learning of overseas IP blocked sites to avoid repeated timeout delays.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

DEFAULT_PROXY_URL = os.environ.get(
    "TW_PROXY_URL",
    "https://tw-activity-proxy-2oo7qbkd5q-de.a.run.app",
)

METADATA_IDENTITY_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
)

LOCAL_CACHE_PATH = Path("config/source_routing_cache.json")
DRIVE_CACHE_PATH = Path(
    "/mnt/stateful_partition/antigravity/gdrive/agy_workspace/life_assistantGPT/台灣活動探索｜排程步驟/台灣活動探索｜來源路由控制.json"
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36 LifeAssistant/1.0"
)

SOCIAL_CRAWLER_USER_AGENT = (
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
)

SOCIAL_OPENGRAPH_DOMAINS = {
    "threads.com",
    "www.threads.com",
    "threads.net",
    "www.threads.net",
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "instagram.com",
    "www.instagram.com",
}


DEFAULT_TW_PROXY_DOMAINS: Dict[str, Dict[str, str]] = {
    "cloud.culture.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "文化部全國藝文活動開放資料端點"},
    "media.taiwan.net.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "觀光署全國觀光活動ZIP資料端點"},
    "fae.moa.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "農業部食農教育平台"},
    "rse.ardswc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "農社企暨農村好物網"},
    "event.hchcc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "新竹縣政府農業處"},
    "eservices.taichung.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "臺中市政府服務e櫃檯"},
    "www.forest.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "林業保育署"},
    "www.tyfa.org.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "桃園市農會"},
    "www.hccg.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "新竹市政府"},
    "ccl.taitung.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "臺東縣文化處"},
    "culture.gov.taipei": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "臺北市政府文化局"},
    "www.culture.ntpc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "新北市政府文化局"},
    "travel.taichung.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "臺中觀光旅遊網"},
    "www.twtainan.net": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "台南旅遊網"},
    "event.ner.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "國立教育廣播電臺活動"},
    "www.hakka.ntpc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "新北市政府客家局"},
    "www.agriculture.ntpc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "新北市政府農業局"},
    "ntpc-farming.com": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "新北農業"},
    "kktix.cc": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "KKTIX"},
    "eventgo.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "EventGo"},
    "ezgo.ardswc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "農村易遊網"},
    "www.tyfa.com.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "桃園市農會官方網站"},
    "www.ardswc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "農村水保署官網"},
    "tourism.hccg.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "新竹市官方觀光旅遊網"},
    "www.twrr.ndc.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "國發會地方創生網"},
    "agriculture.hsinchu.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "新竹縣政府農業處"},
    "www.pthg.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "屏東縣政府官網"},
    "www.kinmen.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "金門縣政府官網"},
    "serv.gcis.nat.gov.tw": {"route": "TW_PROXY", "reason": "OVERSEAS_CONNECTION_TIMEOUT", "note": "經濟部商業發展署商圈與市集"},
    "www.beclass.com": {"route": "TW_PROXY", "reason": "OVERSEAS_BLOCKED", "note": "BeClass 活動報名平台"},
    "www.travel.taipei": {"route": "TW_PROXY", "reason": "TW_OFFICIAL_SITE", "note": "臺北旅遊網"},
    "www.chiayiband.com.tw": {"route": "TW_PROXY", "reason": "TW_OFFICIAL_SITE", "note": "嘉義市國際管樂節官網"},
    "tourism.hsinchu.gov.tw": {"route": "TW_PROXY", "reason": "TW_OFFICIAL_SITE", "note": "新竹市觀光旅遊網"},
    "www.hchcc.gov.tw": {"route": "TW_PROXY", "reason": "TW_OFFICIAL_SITE", "note": "新竹縣政府文化局"},
    "tour-hualien.hl.gov.tw": {"route": "TW_PROXY", "reason": "TW_OFFICIAL_SITE", "note": "花蓮觀光資訊網"},
    "pier2.org": {"route": "TW_PROXY", "reason": "TW_OFFICIAL_SITE", "note": "駁二藝術特區官網"},
    "supertaste.tvbs.com.tw": {"route": "TW_PROXY", "reason": "TW_FOOD_DISCOUNT_SOURCE", "note": "TVBS 食尚玩家美食優惠專區"},
    "www.ptt.cc": {"route": "TW_PROXY", "reason": "TW_FOOD_DISCOUNT_SOURCE", "note": "PTT Lifeismoney 省錢板"},
}

BLOCKED_HTTP_STATUSES = frozenset({403, 429, 502, 503, 504})


class TWRequestRouter:
    def __init__(
        self,
        cache_path: Path = LOCAL_CACHE_PATH,
        drive_sync_path: Optional[Path] = DRIVE_CACHE_PATH,
        proxy_url: str = DEFAULT_PROXY_URL,
        force_proxy: Optional[bool] = None,
    ):
        self.cache_path = cache_path
        self.drive_sync_path = drive_sync_path
        self.proxy_url = proxy_url
        self.force_proxy = force_proxy
        self.routes: Dict[str, Dict[str, Any]] = {}
        self._cached_token: Optional[str] = None
        self.blocked_log: list[Dict[str, Any]] = []
        self.load_cache()

    def load_cache(self) -> None:
        path_to_read = None
        if self.cache_path.exists():
            path_to_read = self.cache_path
        elif self.drive_sync_path and self.drive_sync_path.exists():
            path_to_read = self.drive_sync_path

        if path_to_read:
            try:
                with open(path_to_read, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    loaded = data.get("routes", {})
                    self.routes = dict(loaded) if isinstance(loaded, dict) else {}
            except Exception as e:
                logger.warning(f"Failed to load routing cache from {path_to_read}: {e}")
                self.routes = {}
        else:
            # 無狀態容器環境（例如 Cloud Run Job）無本機與 Drive 快取檔時，載入內建台灣 Proxy 網域清單
            self.routes = {k: dict(v) for k, v in DEFAULT_TW_PROXY_DOMAINS.items()}

    def save_cache(self) -> None:
        data = {
            "version": "1.0",
            "routes": self.routes,
        }
        # 儲存至本地快取（容器唯讀環境若失敗僅記錄 warning，不影響批次執行）
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.debug(f"Skip local routing cache save to {self.cache_path}: {e}")

        # 僅在本地開發且 Drive 掛載路徑實際存在時同步，Cloud Run 容器內完全略過
        if self.drive_sync_path and self.drive_sync_path.parent.exists():
            try:
                with open(self.drive_sync_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            except Exception as e:
                logger.debug(f"Skip routing cache sync to Drive: {e}")

    def _should_force_proxy(self) -> bool:
        if self.force_proxy is not None:
            return self.force_proxy
        return os.environ.get("TW_PROXY_FORCE_ALL", "0").strip().lower() in ("1", "true", "yes")

    def is_proxy_required(self, domain: str) -> bool:
        if self._should_force_proxy():
            return True
        norm_domain = domain.lower().strip()
        route_info = self.routes.get(norm_domain)
        if route_info and route_info.get("route") == "TW_PROXY":
            return True
        return False

    def mark_route(self, domain: str, route: str, reason: str, note: str = "") -> None:
        norm_domain = domain.lower().strip()
        from datetime import datetime, timezone, timedelta
        tpe_now = datetime.now(timezone(timedelta(hours=8))).isoformat()

        self.routes[norm_domain] = {
            "route": route,
            "reason": reason,
            "marked_at": tpe_now,
            "note": note,
        }
        self.save_cache()
        logger.info(f"[ROUTER] Updated route for {norm_domain}: route={route}, reason={reason}")

    def get_id_token(self, audience: Optional[str] = None) -> Optional[str]:
        aud = audience or self.proxy_url
        try:
            resp = requests.get(
                METADATA_IDENTITY_URL,
                params={"audience": aud, "format": "full"},
                headers={"Metadata-Flavor": "Google"},
                timeout=2.5,
            )
            if resp.status_code == 200:
                self._cached_token = resp.text.strip()
                return self._cached_token
        except Exception as e:
            logger.debug(f"[ROUTER] Could not obtain metadata identity token: {e}")
        return None

    def _build_headers(self, domain: str, headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        default_ua = (
            SOCIAL_CRAWLER_USER_AGENT
            if domain in SOCIAL_OPENGRAPH_DOMAINS
            else DEFAULT_USER_AGENT
        )
        req_headers = {"User-Agent": default_ua}
        if headers:
            req_headers.update(headers)
        return req_headers

    def _record_blocked(
        self,
        *,
        domain: str,
        url: str,
        status_code: Optional[int],
        reason: str,
        route_used: str,
        error: str = "",
        blocked_log: Optional[list[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        entry = {
            "domain": domain,
            "url": url,
            "status_code": status_code,
            "reason": reason,
            "route_used": route_used,
            "error": error[:300] if error else "",
        }
        target_log = blocked_log if blocked_log is not None else self.blocked_log
        if not any(item.get("url") == url and item.get("reason") == reason for item in target_log):
            target_log.append(entry)
        return entry

    def _request_with_route(
        self,
        url: str,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 30.0,
        direct_timeout: float = 5.0,
        allow_proxy: bool = True,
        stream: bool = False,
        **kwargs: Any,
    ) -> tuple[requests.Response, str]:
        parsed = urlparse(url)
        domain = parsed.netloc.split(":")[0].lower()
        req_headers = self._build_headers(domain, headers)

        # 1. 若網域已標記需走台灣 Proxy（或 TW_PROXY_FORCE_ALL=1），優先透過 Cloud Run Proxy 請求
        if allow_proxy and self.is_proxy_required(domain):
            logger.info(f"[ROUTER] Domain '{domain}' is cached as TW_PROXY; routing via Taiwan Proxy...")
            resp = self._call_proxy(
                target_url=url,
                method=method,
                headers=req_headers,
                timeout=timeout,
                stream=stream,
                **kwargs,
            )
            if resp.status_code == 400 and "target_not_allowed" in (getattr(resp, "text", "") or ""):
                logger.warning(
                    f"[ROUTER] Domain '{domain}' not in TW_PROXY allowlist (400 target_not_allowed); "
                    "falling back to direct request..."
                )
                direct_resp = requests.request(
                    method=method,
                    url=url,
                    headers=req_headers,
                    timeout=timeout,
                    stream=stream,
                    **kwargs,
                )
                return direct_resp, "DIRECT"
            return resp, "TW_PROXY"

        # 2. 先以有限超時嘗試直連，若遇 403 或逾時／連線錯誤再自動改走台灣 Proxy
        try:
            logger.debug(f"[ROUTER] Attempting direct {method} to {url} (timeout={direct_timeout}s)...")
            resp = requests.request(
                method=method,
                url=url,
                headers=req_headers,
                timeout=direct_timeout,
                stream=stream,
                **kwargs,
            )
            if resp.status_code == 403 and allow_proxy:
                logger.warning(f"[ROUTER] Direct request to {domain} returned 403, attempting proxy fallback...")
                proxy_resp = self._call_proxy(
                    target_url=url,
                    method=method,
                    headers=req_headers,
                    timeout=timeout,
                    stream=stream,
                    **kwargs,
                )
                if proxy_resp.status_code < 400:
                    self.mark_route(domain, "TW_PROXY", "OVERSEAS_403_BLOCKED", "Auto-learned by router")
                return proxy_resp, "TW_PROXY"
            return resp, "DIRECT"
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            if not allow_proxy:
                raise

            reason = "OVERSEAS_CONNECTION_TIMEOUT" if isinstance(exc, requests.exceptions.Timeout) else "OVERSEAS_CONNECTION_ERROR"
            logger.warning(f"[ROUTER] Direct request to {domain} failed ({reason}), falling back to Taiwan Proxy...")
            proxy_resp = self._call_proxy(
                target_url=url,
                method=method,
                headers=req_headers,
                timeout=timeout,
                stream=stream,
                **kwargs,
            )
            if proxy_resp.status_code < 400:
                self.mark_route(domain, "TW_PROXY", reason, "Auto-learned by router")
            return proxy_resp, "TW_PROXY"

    def request(
        self,
        url: str,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 30.0,
        direct_timeout: float = 5.0,
        allow_proxy: bool = True,
        stream: bool = False,
        **kwargs: Any,
    ) -> requests.Response:
        resp, _ = self._request_with_route(
            url=url,
            method=method,
            headers=headers,
            timeout=timeout,
            direct_timeout=direct_timeout,
            allow_proxy=allow_proxy,
            stream=stream,
            **kwargs,
        )
        return resp

    def fetch_with_audit(
        self,
        url: str,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 30.0,
        direct_timeout: float = 5.0,
        allow_proxy: bool = True,
        blocked_log: Optional[list[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> tuple[Optional[requests.Response], Dict[str, Any]]:
        """執行連線並回傳路由與阻擋稽核資訊，確保單一來源被擋不會中斷整個批次。"""
        parsed = urlparse(url)
        domain = parsed.netloc.split(":")[0].lower()
        route_used = "TW_PROXY" if (allow_proxy and self.is_proxy_required(domain)) else "DIRECT"
        try:
            resp, route_used = self._request_with_route(
                url=url,
                method=method,
                headers=headers,
                timeout=timeout,
                direct_timeout=direct_timeout,
                allow_proxy=allow_proxy,
                **kwargs,
            )
        except Exception as exc:
            entry = self._record_blocked(
                domain=domain,
                url=url,
                status_code=None,
                reason=type(exc).__name__,
                route_used=route_used,
                error=str(exc),
                blocked_log=blocked_log,
            )
            return None, {"blocked": True, **entry}

        if resp.status_code in BLOCKED_HTTP_STATUSES or resp.status_code >= 400:
            reason = f"HTTP_{resp.status_code}"
            if resp.status_code == 403:
                reason = "HTTP_403_FORBIDDEN_AFTER_PROXY" if route_used == "TW_PROXY" else "HTTP_403_FORBIDDEN"
            elif resp.status_code == 429:
                reason = "HTTP_429_RATE_LIMITED"
            entry = self._record_blocked(
                domain=domain,
                url=url,
                status_code=resp.status_code,
                reason=reason,
                route_used=route_used,
                error=f"HTTP {resp.status_code}",
                blocked_log=blocked_log,
            )
            return resp, {"blocked": True, **entry}

        return resp, {
            "blocked": False,
            "domain": domain,
            "url": url,
            "status_code": resp.status_code,
            "reason": "OK",
            "route_used": route_used,
            "error": "",
        }

    def _call_proxy(
        self,
        target_url: str,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 60.0,
        stream: bool = False,
        **kwargs: Any,
    ) -> requests.Response:
        # Cloud Run IAM requires a service identity ID token. Never use a
        # shared bearer secret or forward a user's Authorization header.
        token = self.get_id_token(self.proxy_url)
        if not token:
            raise RuntimeError("Taiwan proxy service identity unavailable")
        proxy_headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }

        payload = {
            "url": target_url,
            "method": method,
            "headers": headers or {},
            "timeout": timeout,
        }

        resp = requests.post(
            self.proxy_url,
            headers=proxy_headers,
            json=payload,
            timeout=timeout + 5.0,
            stream=stream,
        )
        return resp


# Singleton router instance for shared use
default_router = TWRequestRouter()


def smart_request(
    url: str,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 30.0,
    direct_timeout: float = 5.0,
    allow_proxy: bool = True,
    stream: bool = False,
    **kwargs: Any,
) -> requests.Response:
    return default_router.request(
        url=url,
        method=method,
        headers=headers,
        timeout=timeout,
        direct_timeout=direct_timeout,
        allow_proxy=allow_proxy,
        stream=stream,
        **kwargs,
    )
