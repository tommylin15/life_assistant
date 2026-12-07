import 'dart:convert';
import 'dart:js_interop';
import 'dart:ui_web' as ui_web;

import 'package:flutter/material.dart';

import 'google_maps_canvas_contract.dart';

@JS()
extension type _GoogleMapsBridge._(JSObject _) implements JSObject {
  external JSObject createContainer(JSNumber viewId);
  external JSObject createPointerShield();
  external void configurePointerShield(JSObject element);
  external void mount(
    JSNumber viewId,
    JSString configJson,
    JSString pointsJson,
    JSString? selectedPointId,
    JSFunction onSelectPoint,
    JSFunction onMapTap,
    JSFunction onError,
  );
  external void updatePoints(
    JSNumber viewId,
    JSString pointsJson,
    JSString? selectedPointId,
    JSBoolean shouldFitBounds,
  );
  external void focusPoint(
    JSNumber viewId,
    JSNumber lat,
    JSNumber lng,
    JSString pointId,
  );
  external void locateUser(
    JSNumber viewId,
    JSFunction onError,
  );
  external void dispose(JSNumber viewId);
}

@JS('lifeAssistantGoogleMaps')
external _GoogleMapsBridge get _bridge;

int _nextInstanceId = 1;
const _pointerShieldViewType = 'life-gmap-pointer-shield';
bool _pointerShieldRegistered = false;

void _ensurePointerShieldRegistered() {
  if (_pointerShieldRegistered) return;
  _pointerShieldRegistered = true;
  ui_web.platformViewRegistry.registerViewFactory(
    _pointerShieldViewType,
    (int _) => _bridge.createPointerShield(),
    isVisible: false,
  );
}

Widget buildGoogleMapsCanvas({
  Key? key,
  required Map<String, dynamic> config,
  required List<Map<String, dynamic>> points,
  required String? selectedPointId,
  required MapFocusTarget? focusTarget,
  required int locateNonce,
  required ValueChanged<String> onSelectPoint,
  VoidCallback? onMapTap,
  required ValueChanged<String> onError,
}) {
  return _WebGoogleMapsCanvas(
    key: key,
    config: config,
    points: points,
    selectedPointId: selectedPointId,
    focusTarget: focusTarget,
    locateNonce: locateNonce,
    onSelectPoint: onSelectPoint,
    onMapTap: onMapTap,
    onError: onError,
  );
}

Widget buildWebPointerShield({
  Key? key,
  required Widget child,
}) {
  _ensurePointerShieldRegistered();
  return Stack(
    key: key,
    alignment: Alignment.center,
    children: [
      const Positioned.fill(
        child: HtmlElementView(viewType: _pointerShieldViewType),
      ),
      child,
    ],
  );
}

class _WebGoogleMapsCanvas extends StatefulWidget {
  const _WebGoogleMapsCanvas({
    super.key,
    required this.config,
    required this.points,
    required this.selectedPointId,
    required this.focusTarget,
    required this.locateNonce,
    required this.onSelectPoint,
    this.onMapTap,
    required this.onError,
  });

  final Map<String, dynamic> config;
  final List<Map<String, dynamic>> points;
  final String? selectedPointId;
  final MapFocusTarget? focusTarget;
  final int locateNonce;
  final ValueChanged<String> onSelectPoint;
  final VoidCallback? onMapTap;
  final ValueChanged<String> onError;

  @override
  State<_WebGoogleMapsCanvas> createState() => _WebGoogleMapsCanvasState();
}

class _WebGoogleMapsCanvasState extends State<_WebGoogleMapsCanvas> {
  late final int _instanceId;
  late final String _viewType;
  late final JSFunction _onSelectJs;
  late final JSFunction _onMapTapJs;
  late final JSFunction _onErrorJs;
  late String _lastPointsJson;
  late String _lastConfigKey;
  bool _mountedToJs = false;

  @override
  void initState() {
    super.initState();
    _instanceId = _nextInstanceId++;
    _viewType = 'life-gmap-view-$_instanceId';
    _lastPointsJson = jsonEncode(widget.points);
    _lastConfigKey = widget.config['browser_api_key']?.toString() ?? '';

    _onSelectJs = ((JSString pointId) {
      if (mounted) widget.onSelectPoint(pointId.toDart);
    }).toJS;
    _onMapTapJs = (() {
      if (mounted) widget.onMapTap?.call();
    }).toJS;
    _onErrorJs = ((JSString message) {
      if (mounted) widget.onError(message.toDart);
    }).toJS;

    ui_web.platformViewRegistry.registerViewFactory(
      _viewType,
      (int _) => _bridge.createContainer(_instanceId.toJS),
    );

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _mountMap();
    });
  }

  void _mountMap() {
    try {
      _bridge.mount(
        _instanceId.toJS,
        jsonEncode(widget.config).toJS,
        _lastPointsJson.toJS,
        widget.selectedPointId?.toJS,
        _onSelectJs,
        _onMapTapJs,
        _onErrorJs,
      );
      _mountedToJs = true;
    } catch (err) {
      widget.onError('地圖橋接初始化失敗：$err');
    }
  }

  @override
  void didUpdateWidget(covariant _WebGoogleMapsCanvas oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!_mountedToJs) return;

    final nextConfigKey = widget.config['browser_api_key']?.toString() ?? '';
    final nextPointsJson = jsonEncode(widget.points);
    if (nextConfigKey != _lastConfigKey) {
      _lastConfigKey = nextConfigKey;
      _lastPointsJson = nextPointsJson;
      _mountMap();
      return;
    }

    final pointsChanged = nextPointsJson != _lastPointsJson;
    final selectionChanged = widget.selectedPointId != oldWidget.selectedPointId;
    if (pointsChanged || selectionChanged) {
      _lastPointsJson = nextPointsJson;
      try {
        _bridge.updatePoints(
          _instanceId.toJS,
          nextPointsJson.toJS,
          widget.selectedPointId?.toJS,
          pointsChanged.toJS,
        );
      } catch (err) {
        widget.onError('更新地圖標記失敗：$err');
      }
    }

    final focus = widget.focusTarget;
    if (focus != null && focus.nonce != oldWidget.focusTarget?.nonce) {
      try {
        _bridge.focusPoint(
          _instanceId.toJS,
          focus.lat.toJS,
          focus.lng.toJS,
          focus.pointId.toJS,
        );
      } catch (_) {}
    }

    if (widget.locateNonce != oldWidget.locateNonce) {
      try {
        _bridge.locateUser(_instanceId.toJS, _onErrorJs);
      } catch (_) {}
    }
  }

  @override
  void dispose() {
    try {
      _bridge.dispose(_instanceId.toJS);
    } catch (_) {}
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return HtmlElementView(
      key: ValueKey(_viewType),
      viewType: _viewType,
    );
  }
}
