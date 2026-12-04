import 'dart:convert';
import 'dart:js_interop';
import 'dart:ui_web' as ui_web;

import 'package:flutter/material.dart';

import 'google_maps_canvas_contract.dart';

@JS('lifeAssistantGoogleMaps.createContainer')
external JSObject _gmCreateContainer(JSNumber viewId);

@JS('lifeAssistantGoogleMaps.mount')
external void _gmMount(
  JSNumber viewId,
  JSString configJson,
  JSString pointsJson,
  JSString? selectedPointId,
  JSFunction onSelectPoint,
  JSFunction onError,
);

@JS('lifeAssistantGoogleMaps.updatePoints')
external void _gmUpdatePoints(
  JSNumber viewId,
  JSString pointsJson,
  JSString? selectedPointId,
  JSBoolean shouldFitBounds,
);

@JS('lifeAssistantGoogleMaps.focusPoint')
external void _gmFocusPoint(
  JSNumber viewId,
  JSNumber lat,
  JSNumber lng,
  JSString pointId,
);

@JS('lifeAssistantGoogleMaps.locateUser')
external void _gmLocateUser(
  JSNumber viewId,
  JSFunction onError,
);

@JS('lifeAssistantGoogleMaps.dispose')
external void _gmDispose(JSNumber viewId);

int _nextInstanceId = 1;

Widget buildGoogleMapsCanvas({
  Key? key,
  required Map<String, dynamic> config,
  required List<Map<String, dynamic>> points,
  required String? selectedPointId,
  required MapFocusTarget? focusTarget,
  required int locateNonce,
  required ValueChanged<String> onSelectPoint,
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
    onError: onError,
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
    required this.onError,
  });

  final Map<String, dynamic> config;
  final List<Map<String, dynamic>> points;
  final String? selectedPointId;
  final MapFocusTarget? focusTarget;
  final int locateNonce;
  final ValueChanged<String> onSelectPoint;
  final ValueChanged<String> onError;

  @override
  State<_WebGoogleMapsCanvas> createState() => _WebGoogleMapsCanvasState();
}

class _WebGoogleMapsCanvasState extends State<_WebGoogleMapsCanvas> {
  late final int _instanceId;
  late final String _viewType;
  late final JSFunction _onSelectJs;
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
    _onErrorJs = ((JSString message) {
      if (mounted) widget.onError(message.toDart);
    }).toJS;

    ui_web.platformViewRegistry.registerViewFactory(
      _viewType,
      (int _) => _gmCreateContainer(_instanceId.toJS),
    );

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _mountMap();
    });
  }

  void _mountMap() {
    try {
      _gmMount(
        _instanceId.toJS,
        jsonEncode(widget.config).toJS,
        _lastPointsJson.toJS,
        widget.selectedPointId?.toJS,
        _onSelectJs,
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
        _gmUpdatePoints(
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
        _gmFocusPoint(
          _instanceId.toJS,
          focus.lat.toJS,
          focus.lng.toJS,
          focus.pointId.toJS,
        );
      } catch (_) {}
    }

    if (widget.locateNonce != oldWidget.locateNonce) {
      try {
        _gmLocateUser(_instanceId.toJS, _onErrorJs);
      } catch (_) {}
    }
  }

  @override
  void dispose() {
    try {
      _gmDispose(_instanceId.toJS);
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
