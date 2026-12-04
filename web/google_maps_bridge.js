(() => {
  'use strict';

  const LOAD_TIMEOUT_MS = 12000;
  let scriptPromise = null;
  let loadedKey = null;

  const instances = new Map();
  const containers = new Map();

  function escapeHtml(raw) {
    return String(raw ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function safeJsonParse(raw, fallback) {
    if (typeof raw !== 'string' || !raw.trim()) return fallback;
    try {
      return JSON.parse(raw);
    } catch (_) {
      return fallback;
    }
  }

  function notifyAllErrors(message) {
    for (const state of instances.values()) {
      if (typeof state.onError === 'function') {
        try {
          state.onError(message);
        } catch (_) {}
      }
    }
  }

  function loadGoogleMaps(apiKey) {
    if (window.google && window.google.maps && window.google.maps.Map) {
      return Promise.resolve();
    }
    if (!apiKey) {
      return Promise.reject(new Error('Google Maps API key is missing.'));
    }
    if (scriptPromise && loadedKey === apiKey) {
      return scriptPromise;
    }

    loadedKey = apiKey;
    const prevAuthFailure = window.gm_authFailure;
    window.gm_authFailure = () => {
      if (typeof prevAuthFailure === 'function') {
        try {
          prevAuthFailure();
        } catch (_) {}
      }
      scriptPromise = null;
      notifyAllErrors('Google Maps 授權驗證失敗，請檢查 API Key 與網域限制設定。');
    };

    scriptPromise = new Promise((resolve, reject) => {
      const callbackName = '__lifeAssistantGoogleMapsInit_' + Date.now();
      let settled = false;
      const timer = window.setTimeout(() => {
        if (settled) return;
        settled = true;
        delete window[callbackName];
        scriptPromise = null;
        reject(new Error('Google Maps 載入逾時，請檢查網路連線。'));
      }, LOAD_TIMEOUT_MS);

      window[callbackName] = () => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        delete window[callbackName];
        resolve();
      };

      const script = document.createElement('script');
      script.async = true;
      script.defer = true;
      script.src =
        'https://maps.googleapis.com/maps/api/js?key=' +
        encodeURIComponent(apiKey) +
        '&v=weekly&language=zh-TW&region=TW&callback=' +
        encodeURIComponent(callbackName);
      script.onerror = () => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        delete window[callbackName];
        scriptPromise = null;
        reject(new Error('Google Maps 腳本載入失敗。'));
      };
      document.head.appendChild(script);
    });

    return scriptPromise;
  }

  function pointColor(point) {
    const layers = Array.isArray(point.layers) ? point.layers : [];
    if (layers.length > 1) return '#7C3AED';
    if (point.has_priority) return '#D94E28';
    if (layers[0] === 'food_discounts') return '#D97706';
    return '#0F766E';
  }

  function buildPointIcon(point, isSelected) {
    const gmaps = window.google.maps;
    const color = pointColor(point);
    const count = Number(point.count || 1);
    const labelText = count > 1 ? (count > 99 ? '99+' : String(count)) : '';

    if (point.is_approximate) {
      const size = isSelected ? 38 : 30;
      const r = isSelected ? 15 : 12;
      const stroke = isSelected ? '#1E293B' : color;
      const sw = isSelected ? 3 : 2;
      const svg =
        `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">` +
        `<circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="${color}" fill-opacity="0.34" stroke="${stroke}" stroke-width="${sw}" stroke-dasharray="4 3"/>` +
        (labelText
          ? `<text x="50%" y="54%" dominant-baseline="middle" text-anchor="middle" fill="#1E293B" font-family="sans-serif" font-size="11" font-weight="700">${escapeHtml(labelText)}</text>`
          : `<circle cx="${size / 2}" cy="${size / 2}" r="4" fill="${color}"/>`) +
        '</svg>';
      return {
        url: 'data:image/svg+xml;charset=UTF-8,' + encodeURIComponent(svg),
        scaledSize: new gmaps.Size(size, size),
        anchor: new gmaps.Point(size / 2, size / 2),
      };
    }

    const w = isSelected ? 40 : 32;
    const h = isSelected ? 48 : 40;
    const ring = isSelected ? '#111827' : '#FFFFFF';
    const rw = isSelected ? 2.5 : 1.8;
    const svg =
      `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 32 40">` +
      `<path d="M16 1C8.3 1 2 7.3 2 15c0 9.8 14 24 14 24s14-14.2 14-24C30 7.3 23.7 1 16 1z" fill="${color}" stroke="${ring}" stroke-width="${rw}"/>` +
      (labelText
        ? `<text x="16" y="16" dominant-baseline="middle" text-anchor="middle" fill="#FFFFFF" font-family="sans-serif" font-size="${labelText.length >= 3 ? 9 : 11}" font-weight="700">${escapeHtml(labelText)}</text>`
        : '<circle cx="16" cy="14.5" r="4.5" fill="#FFFFFF"/>') +
      '</svg>';
    return {
      url: 'data:image/svg+xml;charset=UTF-8,' + encodeURIComponent(svg),
      scaledSize: new gmaps.Size(w, h),
      anchor: new gmaps.Point(w / 2, h),
    };
  }

  function buildClusterIcon(count, hasPriority, hasFood, hasActivity) {
    const gmaps = window.google.maps;
    const color =
      hasFood && hasActivity
        ? '#7C3AED'
        : hasPriority
        ? '#D94E28'
        : hasFood
        ? '#D97706'
        : '#0F766E';
    const label = count > 999 ? '999+' : String(count);
    const size = count >= 20 ? 46 : 40;
    const svg =
      `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 44 44">` +
      `<circle cx="22" cy="22" r="20" fill="${color}" fill-opacity="0.22"/>` +
      `<circle cx="22" cy="22" r="15" fill="${color}" stroke="#FFFFFF" stroke-width="2.2"/>` +
      `<text x="22" y="23" dominant-baseline="middle" text-anchor="middle" fill="#FFFFFF" font-family="sans-serif" font-size="12" font-weight="700">${escapeHtml(label)}</text>` +
      '</svg>';
    return {
      url: 'data:image/svg+xml;charset=UTF-8,' + encodeURIComponent(svg),
      scaledSize: new gmaps.Size(size, size),
      anchor: new gmaps.Point(size / 2, size / 2),
    };
  }

  function formatPointPreviewHtml(point) {
    const items = Array.isArray(point.items) ? point.items : [];
    const first = items[0] || {};
    const title = escapeHtml(first.title || point.venue_label || '活動地點');
    const venue = escapeHtml(point.venue_label || '');
    const count = Number(point.count || items.length || 1);
    const approxBadge = point.is_approximate
      ? '<span style="display:inline-block;margin-left:6px;padding:1px 6px;border-radius:10px;background:#FEF3C7;color:#92400E;font-size:11px;">概略位置</span>'
      : '';
    const dateLine =
      first.layer === 'food_discounts'
        ? escapeHtml(first.offer_summary || first.period_text || '')
        : escapeHtml(
            [first.starts_on, first.ends_on && first.ends_on !== first.starts_on ? first.ends_on : null]
              .filter(Boolean)
              .join(' ~ ')
          );
    const countLine =
      count > 1
        ? `<div style="margin-top:4px;color:#0F766E;font-size:12px;font-weight:600;">此地點共有 ${count} 筆（請於詳細卡片切換查看）</div>`
        : '';
    return (
      '<div style="max-width:250px;font-family:sans-serif;line-height:1.4;color:#1F2937;">' +
      `<div style="font-weight:700;font-size:13px;">${title}${approxBadge}</div>` +
      (venue ? `<div style="font-size:12px;color:#4B5563;margin-top:2px;">${venue}</div>` : '') +
      (dateLine ? `<div style="font-size:12px;color:#374151;margin-top:3px;">${dateLine}</div>` : '') +
      countLine +
      '</div>'
    );
  }

  function clearMarkers(state) {
    for (const marker of state.markers) {
      marker.setMap(null);
    }
    state.markers = [];
  }

  function openPointInfoWindow(state, marker, point) {
    if (!state.infoWindow) {
      state.infoWindow = new window.google.maps.InfoWindow();
    }
    state.infoWindow.setContent(formatPointPreviewHtml(point));
    state.infoWindow.open({ map: state.map, anchor: marker });
  }

  function renderMarkers(state) {
    if (!state.map || !window.google?.maps) return;
    const gmaps = window.google.maps;
    clearMarkers(state);

    const points = state.points || [];
    const zoom = state.map.getZoom() ?? 8;
    const shouldCluster = zoom < 12 && points.length > 35;

    if (!shouldCluster) {
      for (const point of points) {
        const selected = point.point_id === state.selectedPointId;
        const marker = new gmaps.Marker({
          map: state.map,
          position: { lat: Number(point.lat), lng: Number(point.lng) },
          title: point.venue_label || '',
          icon: buildPointIcon(point, selected),
          zIndex: selected ? 999 : point.has_priority ? 500 : point.is_approximate ? 50 : 200,
        });
        marker.addListener('click', () => {
          state.selectedPointId = point.point_id;
          renderMarkers(state);
          const refreshed = state.markers.find((m) => m.__lifePointId === point.point_id) || marker;
          openPointInfoWindow(state, refreshed, point);
          if (typeof state.onSelectPoint === 'function') {
            state.onSelectPoint(String(point.point_id));
          }
        });
        marker.__lifePointId = point.point_id;
        state.markers.push(marker);
      }
      return;
    }

    const cellDeg = Math.max(0.015, 45 / Math.pow(2, zoom));
    const buckets = new Map();
    for (const point of points) {
      const gx = Math.floor(Number(point.lat) / cellDeg);
      const gy = Math.floor(Number(point.lng) / cellDeg);
      const key = `${gx}:${gy}`;
      let bucket = buckets.get(key);
      if (!bucket) {
        bucket = { points: [], latSum: 0, lngSum: 0, itemTotal: 0, hasPriority: false, hasFood: false, hasActivity: false };
        buckets.set(key, bucket);
      }
      bucket.points.push(point);
      bucket.latSum += Number(point.lat);
      bucket.lngSum += Number(point.lng);
      bucket.itemTotal += Number(point.count || 1);
      if (point.has_priority) bucket.hasPriority = true;
      const layers = Array.isArray(point.layers) ? point.layers : [];
      if (layers.includes('food_discounts')) bucket.hasFood = true;
      if (layers.includes('activities')) bucket.hasActivity = true;
    }

    for (const bucket of buckets.values()) {
      if (bucket.points.length === 1) {
        const point = bucket.points[0];
        const selected = point.point_id === state.selectedPointId;
        const marker = new gmaps.Marker({
          map: state.map,
          position: { lat: Number(point.lat), lng: Number(point.lng) },
          title: point.venue_label || '',
          icon: buildPointIcon(point, selected),
          zIndex: selected ? 999 : point.has_priority ? 500 : point.is_approximate ? 50 : 200,
        });
        marker.addListener('click', () => {
          state.selectedPointId = point.point_id;
          renderMarkers(state);
          const refreshed = state.markers.find((m) => m.__lifePointId === point.point_id) || marker;
          openPointInfoWindow(state, refreshed, point);
          if (typeof state.onSelectPoint === 'function') {
            state.onSelectPoint(String(point.point_id));
          }
        });
        marker.__lifePointId = point.point_id;
        state.markers.push(marker);
      } else {
        const center = {
          lat: bucket.latSum / bucket.points.length,
          lng: bucket.lngSum / bucket.points.length,
        };
        const marker = new gmaps.Marker({
          map: state.map,
          position: center,
          title: `此區域共 ${bucket.itemTotal} 筆`,
          icon: buildClusterIcon(bucket.itemTotal, bucket.hasPriority, bucket.hasFood, bucket.hasActivity),
          zIndex: bucket.hasPriority ? 600 : 300,
        });
        marker.addListener('click', () => {
          const nextZoom = Math.min(15, (state.map.getZoom() ?? 8) + 2);
          state.map.panTo(center);
          state.map.setZoom(nextZoom);
        });
        state.markers.push(marker);
      }
    }
  }

  function fitMapToPoints(state) {
    const gmaps = window.google?.maps;
    if (!gmaps || !state.map) return;
    const points = state.points || [];
    if (points.length === 0) {
      state.map.setCenter(state.defaultCenter);
      state.map.setZoom(state.defaultZoom);
      return;
    }
    if (points.length === 1) {
      state.map.setCenter({ lat: Number(points[0].lat), lng: Number(points[0].lng) });
      state.map.setZoom(points[0].is_approximate ? 13 : 15);
      return;
    }
    const bounds = new gmaps.LatLngBounds();
    for (const p of points) {
      bounds.extend({ lat: Number(p.lat), lng: Number(p.lng) });
    }
    state.map.fitBounds(bounds, 48);
    gmaps.event.addListenerOnce(state.map, 'idle', () => {
      if ((state.map.getZoom() ?? 8) > 15) {
        state.map.setZoom(15);
      }
    });
  }

  async function initMapForView(viewId, el, state) {
    try {
      await loadGoogleMaps(state.config.browser_api_key);
      if (state.disposed) return;

      const gmaps = window.google.maps;
      const mapOptions = {
        center: state.defaultCenter,
        zoom: state.defaultZoom,
        mapTypeControl: false,
        streetViewControl: false,
        fullscreenControl: true,
        gestureHandling: 'greedy',
      };
      if (state.config.map_id) {
        mapOptions.mapId = state.config.map_id;
      }
      state.map = new gmaps.Map(el, mapOptions);
      state.zoomListener = state.map.addListener('zoom_changed', () => {
        if (!state.disposed) {
          renderMarkers(state);
        }
      });

      renderMarkers(state);
      if (state.points && state.points.length > 0) {
        fitMapToPoints(state);
      }
    } catch (err) {
      if (!state.disposed && typeof state.onError === 'function') {
        state.onError(err?.message || 'Google Maps 初始化失敗。');
      }
    }
  }

  function createContainer(viewId) {
    const el = document.createElement('div');
    el.id = `life-gmap-${viewId}`;
    el.style.width = '100%';
    el.style.height = '100%';
    el.style.position = 'relative';
    el.style.overflow = 'hidden';
    el.style.borderRadius = '12px';
    containers.set(viewId, el);

    const pending = instances.get(viewId);
    if (pending && !pending.map && !pending.initStarted) {
      pending.initStarted = true;
      window.requestAnimationFrame(() => initMapForView(viewId, el, pending));
    }
    return el;
  }

  function mount(viewId, configJson, pointsJson, selectedPointId, onSelectPoint, onError) {
    const config = safeJsonParse(configJson, {});
    const points = safeJsonParse(pointsJson, []);
    const defaultCenter = config.default_center || { lat: 23.75, lng: 120.95 };
    const defaultZoom = Number(config.default_zoom || 8);

    const existing = instances.get(viewId);
    if (existing) {
      existing.disposed = true;
      clearMarkers(existing);
    }

    const state = {
      viewId,
      config,
      points: Array.isArray(points) ? points : [],
      selectedPointId: selectedPointId || null,
      defaultCenter,
      defaultZoom,
      onSelectPoint,
      onError,
      map: null,
      infoWindow: null,
      markers: [],
      userMarker: null,
      zoomListener: null,
      initStarted: false,
      disposed: false,
    };
    instances.set(viewId, state);

    const el = containers.get(viewId);
    if (el) {
      state.initStarted = true;
      window.requestAnimationFrame(() => initMapForView(viewId, el, state));
    }
  }

  function updatePoints(viewId, pointsJson, selectedPointId, shouldFitBounds) {
    const state = instances.get(viewId);
    if (!state || state.disposed) return;
    const points = safeJsonParse(pointsJson, []);
    state.points = Array.isArray(points) ? points : [];
    state.selectedPointId = selectedPointId || null;
    if (state.infoWindow) {
      state.infoWindow.close();
    }
    if (state.map) {
      renderMarkers(state);
      if (shouldFitBounds) {
        fitMapToPoints(state);
      }
    }
  }

  function focusPoint(viewId, lat, lng, pointId) {
    const state = instances.get(viewId);
    if (!state || state.disposed) return;
    state.selectedPointId = pointId || null;
    if (!state.map) return;

    const targetLat = Number(lat);
    const targetLng = Number(lng);
    if (Number.isFinite(targetLat) && Number.isFinite(targetLng)) {
      state.map.panTo({ lat: targetLat, lng: targetLng });
      if ((state.map.getZoom() ?? 8) < 14) {
        state.map.setZoom(14);
      }
    }
    renderMarkers(state);
    const point = (state.points || []).find((p) => p.point_id === pointId);
    const marker = state.markers.find((m) => m.__lifePointId === pointId);
    if (point && marker) {
      openPointInfoWindow(state, marker, point);
    }
  }

  function locateUser(viewId, onError) {
    const state = instances.get(viewId);
    if (!state || state.disposed) return;
    if (!navigator.geolocation) {
      if (typeof onError === 'function') {
        onError('此瀏覽器不支援定位功能。');
      }
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (state.disposed || !state.map || !window.google?.maps) return;
        const gmaps = window.google.maps;
        const userPos = {
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
        };
        state.map.panTo(userPos);
        if ((state.map.getZoom() ?? 8) < 13) {
          state.map.setZoom(13);
        }
        if (state.userMarker) {
          state.userMarker.setMap(null);
        }
        state.userMarker = new gmaps.Marker({
          map: state.map,
          position: userPos,
          title: '目前位置',
          zIndex: 1000,
          icon: {
            path: gmaps.SymbolPath.CIRCLE,
            scale: 8,
            fillColor: '#2563EB',
            fillOpacity: 1,
            strokeColor: '#FFFFFF',
            strokeWeight: 2.5,
          },
        });
      },
      () => {
        if (typeof onError === 'function') {
          onError('無法取得目前位置，請確認瀏覽器定位權限。');
        }
      },
      { enableHighAccuracy: false, timeout: 8000 }
    );
  }

  function dispose(viewId) {
    const state = instances.get(viewId);
    if (state) {
      state.disposed = true;
      clearMarkers(state);
      if (state.userMarker) {
        state.userMarker.setMap(null);
      }
      if (state.infoWindow) {
        state.infoWindow.close();
      }
      if (state.zoomListener && window.google?.maps?.event) {
        window.google.maps.event.removeListener(state.zoomListener);
      }
      instances.delete(viewId);
    }
    containers.delete(viewId);
  }

  window.lifeAssistantGoogleMaps = {
    createContainer,
    mount,
    updatePoints,
    focusPoint,
    locateUser,
    dispose,
  };
})();
