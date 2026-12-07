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
      const size = isSelected ? 42 : 30;
      const r = isSelected ? 14 : 12;
      const stroke = isSelected ? '#1E293B' : color;
      const sw = isSelected ? 3 : 2;
      const halo = isSelected
        ? `<circle cx="${size / 2}" cy="${size / 2}" r="18" fill="none" stroke="#1E293B" stroke-opacity="0.22" stroke-width="3"/>`
        : '';
      const svg =
        `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">` +
        halo +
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

    const w = isSelected ? 42 : 34;
    const h = isSelected ? 52 : 42;
    const ring = isSelected ? '#111827' : '#FFFFFF';
    const rw = isSelected ? 2.6 : 1.8;
    const halo = isSelected
      ? '<circle cx="18" cy="17" r="15.5" fill="none" stroke="#111827" stroke-opacity="0.22" stroke-width="3"/>'
      : '';
    const svg =
      `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 36 44">` +
      halo +
      `<path d="M18 3C10.3 3 4 9.3 4 17c0 9.8 14 24 14 24s14-14.2 14-24C32 9.3 25.7 3 18 3z" fill="${color}" stroke="${ring}" stroke-width="${rw}"/>` +
      (labelText
        ? `<text x="18" y="18" dominant-baseline="middle" text-anchor="middle" fill="#FFFFFF" font-family="sans-serif" font-size="${labelText.length >= 3 ? 9 : 11}" font-weight="700">${escapeHtml(labelText)}</text>`
        : '<circle cx="18" cy="16.5" r="4.5" fill="#FFFFFF"/>') +
      '</svg>';
    return {
      url: 'data:image/svg+xml;charset=UTF-8,' + encodeURIComponent(svg),
      scaledSize: new gmaps.Size(w, h),
      anchor: new gmaps.Point(w / 2, h - (isSelected ? 4 : 3)),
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

  function clearMarkers(state) {
    for (const marker of state.markers) {
      marker.setMap(null);
    }
    state.markers = [];
  }

  function panPointAboveFloatingCard(state, lat, lng, minZoom) {
    const gmaps = window.google?.maps;
    if (!gmaps || !state.map) return;
    const targetLat = Number(lat);
    const targetLng = Number(lng);
    if (!Number.isFinite(targetLat) || !Number.isFinite(targetLng)) return;

    if (minZoom && (state.map.getZoom() ?? 8) < minZoom) {
      state.map.setZoom(minZoom);
    }

    const el = containers.get(state.viewId);
    const height = el?.clientHeight || 0;
    const width = el?.clientWidth || 0;
    const proj = state.map.getProjection();
    const zoom = state.map.getZoom() ?? 8;

    // On mobile/compact screens, offset camera slightly south so the selected pin
    // rests above the bottom floating card rather than behind it.
    if (proj && height > 0 && (height < 760 || width < 700)) {
      const offsetY = Math.round(height * 0.14);
      const scale = Math.pow(2, zoom);
      const worldPt = proj.fromLatLngToPoint(new gmaps.LatLng(targetLat, targetLng));
      if (worldPt && Number.isFinite(scale) && scale > 0) {
        const shifted = proj.fromPointToLatLng(
          new gmaps.Point(worldPt.x, worldPt.y + offsetY / scale)
        );
        if (shifted) {
          state.map.panTo(shifted);
          return;
        }
      }
    }
    state.map.panTo({ lat: targetLat, lng: targetLng });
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
          panPointAboveFloatingCard(state, point.lat, point.lng);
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
          panPointAboveFloatingCard(state, point.lat, point.lng);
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
    state.map.fitBounds(bounds, { top: 108, right: 56, bottom: 92, left: 24 });
    gmaps.event.addListenerOnce(state.map, 'idle', () => {
      if ((state.map.getZoom() ?? 8) > 15) {
        state.map.setZoom(15);
      }
    });
  }

  function teardownState(state) {
    if (!state) return;
    state.disposed = true;
    clearMarkers(state);
    if (state.userMarker) {
      state.userMarker.setMap(null);
    }
    if (state.zoomListener && window.google?.maps?.event) {
      window.google.maps.event.removeListener(state.zoomListener);
    }
    if (state.mapClickListener && window.google?.maps?.event) {
      window.google.maps.event.removeListener(state.mapClickListener);
    }
  }

  async function initMapForView(viewId, el, state) {
    try {
      await loadGoogleMaps(state.config.browser_api_key);
      if (state.disposed) return;

      const gmaps = window.google.maps;
      const viewportWidth = el.clientWidth || window.innerWidth || 0;
      const isCompact = viewportWidth > 0 && viewportWidth < 700;
      const mapOptions = {
        center: state.defaultCenter,
        zoom: state.defaultZoom,
        mapTypeControl: false,
        streetViewControl: false,
        fullscreenControl: false,
        clickableIcons: false,
        gestureHandling: 'greedy',
        zoomControl: !isCompact,
        ...(isCompact
          ? {}
          : {
              zoomControlOptions: {
                position: gmaps.ControlPosition.RIGHT_CENTER,
              },
            }),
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
      state.mapClickListener = state.map.addListener('click', () => {
        if (state.disposed) return;
        if (state.selectedPointId !== null) {
          state.selectedPointId = null;
          renderMarkers(state);
        }
        if (typeof state.onMapTap === 'function') {
          state.onMapTap();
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

  function configurePointerShield(el) {
    if (!el) return;
    el.style.width = '100%';
    el.style.height = '100%';
    // Only prevent default on mousedown to stop input blur/pass-through while
    // letting events bubble up to Flutter's <flt-glass-pane>.
    el.addEventListener('mousedown', (event) => {
      event.preventDefault();
    });
  }

  function createPointerShield() {
    const el = document.createElement('div');
    configurePointerShield(el);
    return el;
  }

  function createContainer(viewId) {
    const el = document.createElement('div');
    el.id = `life-gmap-${viewId}`;
    el.style.width = '100%';
    el.style.height = '100%';
    el.style.position = 'relative';
    el.style.overflow = 'hidden';
    containers.set(viewId, el);

    const pending = instances.get(viewId);
    if (pending && !pending.map && !pending.initStarted) {
      pending.initStarted = true;
      window.requestAnimationFrame(() => initMapForView(viewId, el, pending));
    }
    return el;
  }

  function mount(viewId, configJson, pointsJson, selectedPointId, onSelectPoint, onMapTap, onError) {
    const config = safeJsonParse(configJson, {});
    const points = safeJsonParse(pointsJson, []);
    const defaultCenter = config.default_center || { lat: 23.75, lng: 120.95 };
    const defaultZoom = Number(config.default_zoom || 8);

    const existing = instances.get(viewId);
    if (existing) {
      teardownState(existing);
    }

    const state = {
      viewId,
      config,
      points: Array.isArray(points) ? points : [],
      selectedPointId: selectedPointId || null,
      defaultCenter,
      defaultZoom,
      onSelectPoint,
      onMapTap,
      onError,
      map: null,
      markers: [],
      userMarker: null,
      zoomListener: null,
      mapClickListener: null,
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

    panPointAboveFloatingCard(state, lat, lng, 14);
    renderMarkers(state);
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
      teardownState(state);
      instances.delete(viewId);
    }
    containers.delete(viewId);
  }

  window.lifeAssistantGoogleMaps = {
    createContainer,
    configurePointerShield,
    createPointerShield,
    mount,
    updatePoints,
    focusPoint,
    locateUser,
    dispose,
  };
})();
