import 'package:flutter/material.dart';

import 'google_maps_canvas_contract.dart';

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
  return _StubGoogleMapsCanvas(
    key: key,
    points: points,
    selectedPointId: selectedPointId,
    onSelectPoint: onSelectPoint,
    onMapTap: onMapTap,
  );
}

Widget buildWebPointerShield({
  Key? key,
  required Widget child,
}) {
  return key == null ? child : KeyedSubtree(key: key, child: child);
}

class _StubGoogleMapsCanvas extends StatelessWidget {
  const _StubGoogleMapsCanvas({
    super.key,
    required this.points,
    required this.selectedPointId,
    required this.onSelectPoint,
    this.onMapTap,
  });

  final List<Map<String, dynamic>> points;
  final String? selectedPointId;
  final ValueChanged<String> onSelectPoint;
  final VoidCallback? onMapTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      key: const ValueKey('map-stub-canvas'),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest.withValues(alpha: 0.45),
        border: Border.all(color: theme.colorScheme.outlineVariant),
      ),
      child: Stack(
        fit: StackFit.expand,
        children: [
          Positioned.fill(
            child: GestureDetector(
              key: const ValueKey('map-stub-bg'),
              behavior: HitTestBehavior.opaque,
              onTap: onMapTap,
              child: const SizedBox.expand(),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 108, 56, 72),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                IgnorePointer(
                  child: Row(
                    children: [
                      const Icon(Icons.map_outlined, size: 18),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          'Google Maps 畫布（${points.length} 個標記點）',
                          style: theme.textTheme.titleSmall,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 8),
                Expanded(
                  child: points.isEmpty
                      ? const IgnorePointer(
                          child: Center(child: Text('目前篩選條件無符合的地理座標')),
                        )
                      : SingleChildScrollView(
                          child: Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              for (final p in points)
                                ChoiceChip(
                                  key: ValueKey('map-stub-point-${p['point_id']}'),
                                  label: Text(
                                    '${p['venue_label'] ?? '地點'} (${p['count'] ?? 1})',
                                  ),
                                  selected: p['point_id'] == selectedPointId,
                                  onSelected: (_) {
                                    final pid = p['point_id']?.toString();
                                    if (pid != null) onSelectPoint(pid);
                                  },
                                ),
                            ],
                          ),
                        ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
