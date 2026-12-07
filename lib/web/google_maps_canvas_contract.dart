import 'package:flutter/widgets.dart';

@immutable
class MapFocusTarget {
  const MapFocusTarget({
    required this.pointId,
    required this.lat,
    required this.lng,
    required this.nonce,
  });

  final String pointId;
  final double lat;
  final double lng;
  final int nonce;
}

typedef GoogleMapsCanvasFactory = Widget Function({
  Key? key,
  required Map<String, dynamic> config,
  required List<Map<String, dynamic>> points,
  required String? selectedPointId,
  required MapFocusTarget? focusTarget,
  required int locateNonce,
  required ValueChanged<String> onSelectPoint,
  VoidCallback? onMapTap,
  required ValueChanged<String> onError,
});

typedef WebPointerShieldFactory = Widget Function({
  Key? key,
  required Widget child,
});
