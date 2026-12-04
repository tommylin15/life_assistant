import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'activity_link.dart';
import 'browser_navigation.dart';
import 'curated_activity_card.dart';
import 'google_maps_canvas.dart';
import 'platform_api.dart';
import 'session_identity.dart';
import 'task_api.dart';

final mapConfigProvider = FutureProvider<Map<String, dynamic>>((ref) {
  if (ref.watch(sessionIdentityProvider) == null) {
    throw StateError('Authentication required');
  }
  return ref.read(platformApiProvider).get('/map/config');
});

final mapItemsProvider =
    FutureProvider.family<Map<String, dynamic>, String>((ref, query) {
  ref.watch(curatedMutationEpochProvider);
  if (ref.watch(sessionIdentityProvider) == null) {
    throw StateError('Authentication required');
  }
  return ref.read(platformApiProvider).get('/map/items?$query');
});

class LifeDiscoveryMapView extends ConsumerStatefulWidget {
  const LifeDiscoveryMapView({
    super.key,
    required this.initialLayer,
    this.activityParams = const {},
    this.foodParams = const {},
    this.onDataChanged,
  });

  final String initialLayer;
  final Map<String, String> activityParams;
  final Map<String, String> foodParams;
  final VoidCallback? onDataChanged;

  @override
  ConsumerState<LifeDiscoveryMapView> createState() =>
      _LifeDiscoveryMapViewState();
}

class _LifeDiscoveryMapViewState extends ConsumerState<LifeDiscoveryMapView> {
  late Set<String> _layers;
  bool _includeApproximate = true;
  String? _selectedPointId;
  MapFocusTarget? _focusTarget;
  int _focusNonce = 0;
  int _locateNonce = 0;
  String? _mapRuntimeError;
  final Set<String> _expandedActions = <String>{};

  @override
  void initState() {
    super.initState();
    _layers = <String>{widget.initialLayer};
  }

  String _buildQuery() {
    final orderedLayers = <String>[
      if (_layers.contains('activities')) 'activities',
      if (_layers.contains('food_discounts')) 'food_discounts',
    ];
    final params = <String, String>{
      'layers': orderedLayers.join(','),
      'include_approximate': _includeApproximate ? 'true' : 'false',
      'limit': '300',
    };

    void mergeAll(Map<String, String> source) {
      for (final entry in source.entries) {
        final v = entry.value.trim();
        if (v.isNotEmpty && !params.containsKey(entry.key)) {
          params[entry.key] = v;
        }
      }
    }

    if (orderedLayers.contains('activities')) {
      mergeAll(widget.activityParams);
    }
    if (orderedLayers.contains('food_discounts')) {
      mergeAll(widget.foodParams);
    }

    final sortedKeys = params.keys.toList()..sort();
    final ordered = <String, String>{
      for (final key in sortedKeys) key: params[key]!,
    };
    return Uri(queryParameters: ordered).query;
  }

  void _toggleLayer(String layer, bool selected) {
    setState(() {
      if (selected) {
        _layers.add(layer);
      } else if (_layers.length > 1) {
        _layers.remove(layer);
      }
      _selectedPointId = null;
    });
  }

  void _focusOnPoint(Map<String, dynamic> point) {
    final pid = point['point_id']?.toString();
    final lat = (point['lat'] as num?)?.toDouble();
    final lng = (point['lng'] as num?)?.toDouble();
    if (pid == null) return;
    setState(() {
      _selectedPointId = pid;
      if (lat != null && lng != null) {
        _focusNonce++;
        _focusTarget = MapFocusTarget(
          pointId: pid,
          lat: lat,
          lng: lng,
          nonce: _focusNonce,
        );
      }
    });
  }

  static String _precisionLabel(String? precision, {bool multiVenue = false}) {
    final base = switch (precision) {
      'exact_address' => '精準門牌',
      'venue_poi' => '場館地標',
      'multi_venue_primary' => '多場地主會場',
      'district_centroid' => '行政區概略位置',
      _ => '待定位',
    };
    if (multiVenue && precision != 'multi_venue_primary') {
      return '$base（多場地活動）';
    }
    return base;
  }

  Future<void> _showUnmappedDialog(
    BuildContext context,
    List<Map<String, dynamic>> unmapped,
  ) async {
    await showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('線上／無固定地點（${unmapped.length} 筆）'),
        content: SizedBox(
          width: 520,
          height: 420,
          child: unmapped.isEmpty
              ? const Center(child: Text('目前沒有線上或無固定地點項目'))
              : ListView.separated(
                  itemCount: unmapped.length,
                  separatorBuilder: (_, __) => const Divider(height: 16),
                  itemBuilder: (_, index) {
                    final item = unmapped[index];
                    final isFood = item['layer'] == 'food_discounts';
                    final title = item['title']?.toString() ?? '未命名';
                    final officialUrl =
                        validActivityUrl(item['official_url']?.toString()) ??
                            validActivityUrl(item['source_url']?.toString());
                    final regUrl =
                        validActivityUrl(item['registration_url']?.toString());
                    final subtitleParts = <String>[
                      if ((item['city'] ?? '').toString().isNotEmpty)
                        item['city'].toString(),
                      if (isFood &&
                          (item['offer_summary'] ?? '').toString().isNotEmpty)
                        item['offer_summary'].toString(),
                      if (!isFood &&
                          activityDisplayDate(item['start_at_tpe']) != null)
                        '活動：${activityDisplayDate(item['start_at_tpe'])}',
                      if ((item['venue'] ?? '').toString().isNotEmpty)
                        item['venue'].toString(),
                    ];
                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          title,
                          style: Theme.of(dialogContext)
                              .textTheme
                              .titleSmall
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                        if (subtitleParts.isNotEmpty) ...[
                          const SizedBox(height: 4),
                          Text(
                            subtitleParts.join(' · '),
                            style: Theme.of(dialogContext).textTheme.bodySmall,
                          ),
                        ],
                        const SizedBox(height: 6),
                        Wrap(
                          spacing: 8,
                          children: [
                            if (officialUrl != null)
                              OutlinedButton.icon(
                                icon: const Icon(Icons.open_in_new, size: 16),
                                label: Text(isFood ? '查看來源公告' : '活動官網'),
                                onPressed: () => ref
                                    .read(browserNavigationProvider)
                                    .openExternal(officialUrl.toString()),
                              ),
                            if (regUrl != null && regUrl != officialUrl)
                              FilledButton.tonalIcon(
                                icon: const Icon(Icons.edit_calendar, size: 16),
                                label: const Text('前往報名'),
                                onPressed: () => ref
                                    .read(browserNavigationProvider)
                                    .openExternal(regUrl.toString()),
                              ),
                          ],
                        ),
                      ],
                    );
                  },
                ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('關閉'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final configState = ref.watch(mapConfigProvider);
    final query = _buildQuery();
    final itemsState = ref.watch(mapItemsProvider(query));
    final theme = Theme.of(context);

    return configState.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(32),
        child: Center(child: CircularProgressIndicator()),
      ),
      error: (err, _) => Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(
            children: [
              const Icon(Icons.error_outline),
              const SizedBox(width: 10),
              Expanded(
                child: Text(err.toString().contains('API 403')
                    ? '此帳號尚未開放地圖功能。'
                    : '地圖設定讀取失敗，請稍後重試。'),
              ),
              TextButton(
                onPressed: () => ref.invalidate(mapConfigProvider),
                child: const Text('重試'),
              ),
            ],
          ),
        ),
      ),
      data: (config) {
        final availableLayers = (config['available_layers'] as List? ?? const [])
            .map((e) => e.toString())
            .toSet();
        final mapConfigured = config['configured'] == true;

        return itemsState.when(
          loading: () => const Padding(
            padding: EdgeInsets.all(32),
            child: Center(child: CircularProgressIndicator()),
          ),
          error: (err, _) => Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Row(
                children: [
                  const Icon(Icons.error_outline),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(err.toString().contains('API 403')
                        ? '目前權限無法檢視所選地圖圖層。'
                        : '地圖資料載入失敗，請檢查連線後重試。'),
                  ),
                  TextButton(
                    onPressed: () => ref.invalidate(mapItemsProvider(query)),
                    child: const Text('重試'),
                  ),
                ],
              ),
            ),
          ),
          data: (data) {
            final points = (data['points'] as List? ?? const [])
                .whereType<Map<String, dynamic>>()
                .toList();
            final unmapped = (data['unmapped'] as List? ?? const [])
                .whereType<Map<String, dynamic>>()
                .toList();
            final summary = data['summary'] as Map? ?? const {};

            Map<String, dynamic>? selectedPoint;
            if (_selectedPointId != null) {
              for (final p in points) {
                if (p['point_id']?.toString() == _selectedPointId) {
                  selectedPoint = p;
                  break;
                }
              }
            }
            selectedPoint ??= points.isNotEmpty ? points.first : null;
            final activePointId = selectedPoint?['point_id']?.toString();

            final mappedItems = summary['mapped_items_count'] ?? 0;
            final approxItems = summary['approximate_items_count'] ?? 0;
            final canRenderMap = mapConfigured && _mapRuntimeError == null;

            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          crossAxisAlignment: WrapCrossAlignment.center,
                          children: [
                            if (availableLayers.contains('activities') ||
                                _layers.contains('activities'))
                              FilterChip(
                                key: const ValueKey('map-layer-activities'),
                                avatar: const Icon(Icons.explore_outlined, size: 17),
                                label: const Text('台灣活動'),
                                selected: _layers.contains('activities'),
                                onSelected: (on) => _toggleLayer('activities', on),
                              ),
                            if (availableLayers.contains('food_discounts') ||
                                _layers.contains('food_discounts'))
                              FilterChip(
                                key: const ValueKey('map-layer-food_discounts'),
                                avatar: const Icon(Icons.local_dining_outlined, size: 17),
                                label: const Text('雙北美食優惠'),
                                selected: _layers.contains('food_discounts'),
                                onSelected: (on) =>
                                    _toggleLayer('food_discounts', on),
                              ),
                            FilterChip(
                              key: const ValueKey('map-toggle-approximate'),
                              label: const Text('顯示行政區概略點'),
                              selected: _includeApproximate,
                              onSelected: (on) => setState(() {
                                _includeApproximate = on;
                                _selectedPointId = null;
                              }),
                            ),
                            if (canRenderMap)
                              OutlinedButton.icon(
                                key: const ValueKey('map-locate-me'),
                                onPressed: () =>
                                    setState(() => _locateNonce++),
                                icon: const Icon(Icons.my_location, size: 17),
                                label: const Text('定位我附近'),
                              ),
                            if (unmapped.isNotEmpty)
                              OutlinedButton.icon(
                                key: const ValueKey('map-unmapped-button'),
                                onPressed: () =>
                                    _showUnmappedDialog(context, unmapped),
                                icon: const Icon(Icons.language, size: 17),
                                label: Text('線上／無固定地點 (${unmapped.length})'),
                              ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 12,
                          runSpacing: 6,
                          crossAxisAlignment: WrapCrossAlignment.center,
                          children: [
                            Text(
                              '已標記 ${points.length} 處 · 共 $mappedItems 筆'
                              '${approxItems is int && approxItems > 0 ? '（含行政區概略 $approxItems 筆）' : ''}',
                              style: theme.textTheme.bodySmall?.copyWith(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            const _LegendDot(Color(0xFFD94E28), '限時／焦點活動'),
                            const _LegendDot(Color(0xFF0F766E), '一般活動'),
                            const _LegendDot(Color(0xFFD97706), '美食優惠'),
                            const _LegendDot(Color(0xFF7C3AED), '同地點多圖層'),
                            const _LegendDot(Color(0xFF64748B), '虛線圓：行政區概略'),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
                if (!canRenderMap) ...[
                  const SizedBox(height: 8),
                  Card(
                    key: const ValueKey('map-fallback-banner'),
                    color: theme.colorScheme.secondaryContainer
                        .withValues(alpha: 0.45),
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: Row(
                        children: [
                          const Icon(Icons.info_outline, size: 20),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              _mapRuntimeError ??
                                  'Google Maps API Key 尚未設定於後端環境，以下先以地點清單顯示，點選即可檢視活動與開啟 Google 地圖導航。',
                              style: theme.textTheme.bodySmall,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
                const SizedBox(height: 12),
                LayoutBuilder(
                  builder: (context, constraints) {
                    final desktop = constraints.maxWidth >= 920;
                    final mapPane = canRenderMap
                        ? SizedBox(
                            height: desktop ? 580 : 380,
                            child: ClipRRect(
                              borderRadius: BorderRadius.circular(12),
                              child: googleMapsCanvasBuilder(
                                config: config,
                                points: points,
                                selectedPointId: activePointId,
                                focusTarget: _focusTarget,
                                locateNonce: _locateNonce,
                                onSelectPoint: (pid) =>
                                    setState(() => _selectedPointId = pid),
                                onError: (msg) {
                                  if (mounted) {
                                    setState(() => _mapRuntimeError = msg);
                                  }
                                },
                              ),
                            ),
                          )
                        : _FallbackPointSelector(
                            points: points,
                            selectedPointId: activePointId,
                            onSelect: _focusOnPoint,
                          );

                    final detailPane = _PointDetailPanel(
                      point: selectedPoint,
                      canFocusMap: canRenderMap,
                      boundedHeight: desktop,
                      expandedActions: _expandedActions,
                      onFocusPoint: _focusOnPoint,
                      onToggleActions: (id) => setState(() {
                        if (!_expandedActions.add(id)) {
                          _expandedActions.remove(id);
                        }
                      }),
                      onDataChanged: () {
                        ref.invalidate(mapItemsProvider(query));
                        widget.onDataChanged?.call();
                      },
                    );

                    if (desktop) {
                      return Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(flex: 3, child: mapPane),
                          const SizedBox(width: 12),
                          Expanded(
                            flex: 2,
                            child: SizedBox(height: 580, child: detailPane),
                          ),
                        ],
                      );
                    }
                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        mapPane,
                        const SizedBox(height: 12),
                        detailPane,
                      ],
                    );
                  },
                ),
                if (points.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  Card(
                    child: ExpansionTile(
                      title: Text('依地點快速跳轉（${points.length} 處）'),
                      leading: const Icon(Icons.pin_drop_outlined),
                      children: [
                        Padding(
                          padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
                          child: Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              for (final p in points.take(60))
                                ActionChip(
                                  avatar: Icon(
                                    p['is_approximate'] == true
                                        ? Icons.blur_circular
                                        : Icons.location_on_outlined,
                                    size: 16,
                                  ),
                                  label: Text(
                                    '${p['venue_label'] ?? '地點'} (${p['count'] ?? 1})',
                                  ),
                                  onPressed: () => _focusOnPoint(p),
                                ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ],
            );
          },
        );
      },
    );
  }
}

class _LegendDot extends StatelessWidget {
  const _LegendDot(this.color, this.label);

  final Color color;
  final String label;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 10,
          height: 10,
          decoration: BoxDecoration(color: color, shape: BoxShape.circle),
        ),
        const SizedBox(width: 4),
        Text(label, style: Theme.of(context).textTheme.labelSmall),
      ],
    );
  }
}

class _FallbackPointSelector extends StatelessWidget {
  const _FallbackPointSelector({
    required this.points,
    required this.selectedPointId,
    required this.onSelect,
  });

  final List<Map<String, dynamic>> points;
  final String? selectedPointId;
  final ValueChanged<Map<String, dynamic>> onSelect;

  @override
  Widget build(BuildContext context) {
    if (points.isEmpty) {
      return const Card(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Center(child: Text('目前篩選條件無可定位地點')),
        ),
      );
    }
    return Card(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 540),
        child: ListView.separated(
          shrinkWrap: true,
          padding: const EdgeInsets.all(8),
          itemCount: points.length,
          separatorBuilder: (_, __) => const Divider(height: 1),
          itemBuilder: (context, index) {
            final p = points[index];
            final selected = p['point_id']?.toString() == selectedPointId;
            return ListTile(
              selected: selected,
              leading: Icon(
                p['is_approximate'] == true
                    ? Icons.blur_circular
                    : Icons.location_on_outlined,
              ),
              title: Text(p['venue_label']?.toString() ?? '地點'),
              subtitle: Text(
                '${p['city'] ?? ''} ${p['district'] ?? ''} · 共 ${p['count'] ?? 1} 筆',
              ),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => onSelect(p),
            );
          },
        ),
      ),
    );
  }
}

class _PointDetailPanel extends ConsumerWidget {
  const _PointDetailPanel({
    required this.point,
    required this.canFocusMap,
    required this.boundedHeight,
    required this.expandedActions,
    required this.onFocusPoint,
    required this.onToggleActions,
    required this.onDataChanged,
  });

  final Map<String, dynamic>? point;
  final bool canFocusMap;
  final bool boundedHeight;
  final Set<String> expandedActions;
  final ValueChanged<Map<String, dynamic>> onFocusPoint;
  final ValueChanged<String> onToggleActions;
  final VoidCallback onDataChanged;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    if (point == null) {
      return const Card(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Center(child: Text('目前篩選條件沒有可顯示的地點')),
        ),
      );
    }

    final p = point!;
    final items = (p['items'] as List? ?? const [])
        .whereType<Map<String, dynamic>>()
        .toList();
    final isApprox = p['is_approximate'] == true;

    final itemsList = ListView.separated(
      shrinkWrap: !boundedHeight,
      padding: const EdgeInsets.all(12),
      itemCount: items.length,
      separatorBuilder: (_, __) => const Divider(height: 20),
      itemBuilder: (context, index) {
        final item = items[index];
        if (item['layer'] == 'food_discounts') {
          return _MapFoodItemCard(item: item);
        }
        final itemId = item['id']?.toString() ?? '$index';
        return _MapActivityItemCard(
          item: item,
          expanded: expandedActions.contains(itemId),
          onToggleExpanded: () => onToggleActions(itemId),
          onChanged: onDataChanged,
        );
      },
    );

    return Card(
      key: const ValueKey('map-point-detail-panel'),
      child: Column(
        mainAxisSize: boundedHeight ? MainAxisSize.max : MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: theme.colorScheme.surfaceContainerHighest
                  .withValues(alpha: 0.45),
              borderRadius:
                  const BorderRadius.vertical(top: Radius.circular(12)),
            ),
            child: Row(
              children: [
                Icon(
                  isApprox ? Icons.blur_circular : Icons.place,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        p['venue_label']?.toString() ?? '地點詳情',
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      Text(
                        '${_LifeDiscoveryMapViewState._precisionLabel(p['geo_precision']?.toString())} · 此地點共 ${items.length} 筆',
                        style: theme.textTheme.bodySmall,
                      ),
                    ],
                  ),
                ),
                if (canFocusMap)
                  IconButton(
                    tooltip: '在地圖置中聚焦',
                    icon: const Icon(Icons.center_focus_strong),
                    onPressed: () => onFocusPoint(p),
                  ),
              ],
            ),
          ),
          if (boundedHeight)
            Expanded(child: itemsList)
          else
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 500),
              child: itemsList,
            ),
        ],
      ),
    );
  }
}

class _MapActivityItemCard extends ConsumerWidget {
  const _MapActivityItemCard({
    required this.item,
    required this.expanded,
    required this.onToggleExpanded,
    required this.onChanged,
  });

  final Map<String, dynamic> item;
  final bool expanded;
  final VoidCallback onToggleExpanded;
  final VoidCallback onChanged;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final title = item['title']?.toString() ?? '未命名活動';
    final start = activityDisplayDate(item['start_at_tpe'] ?? item['starts_on']);
    final end = activityDisplayDate(item['end_at_tpe'] ?? item['ends_on']);
    final openAt = activityDisplayDate(item['registration_open_at_tpe']);
    final deadline = activityDisplayDate(item['registration_deadline_at_tpe']);
    final venue = item['venue']?.toString() ?? '';
    final organizer = item['organizer']?.toString() ?? '';
    final officialUrl =
        validActivityUrl(item['official_url']?.toString()) ??
            validActivityUrl(item['source_url']?.toString());
    final regUrl = validActivityUrl(item['registration_url']?.toString());
    final mapsUrl = validActivityUrl(item['google_maps_url']?.toString());
    final feeLabel = switch (item['fee_kind']) {
      'free' => '免費',
      'paid' => '付費',
      'conditional_free' => '條件免費',
      _ => '費用待確認',
    };
    final verification = item['verification_status']?.toString() ?? 'unknown';
    final groupItems = (item['group_items'] as List? ?? const [])
        .whereType<Map<String, dynamic>>()
        .toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 6),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            if (item['has_priority'] == true)
              Chip(
                label: const Text('焦點／限額'),
                visualDensity: VisualDensity.compact,
                backgroundColor:
                    theme.colorScheme.errorContainer.withValues(alpha: 0.7),
              ),
            Chip(label: Text(feeLabel), visualDensity: VisualDensity.compact),
            Chip(
              label: Text(
                verification == 'verified'
                    ? '主辦已核實'
                    : verification == 'pending_review'
                        ? '資訊待核'
                        : '狀態未知',
              ),
              visualDensity: VisualDensity.compact,
            ),
            if (item['is_multi_venue'] == true)
              const Chip(
                label: Text('多場地主會場'),
                visualDensity: VisualDensity.compact,
              ),
          ],
        ),
        const SizedBox(height: 6),
        if (start != null)
          Text(
            '活動時間：$start${end != null && end != start ? ' ～ $end' : ''}',
            style: theme.textTheme.bodySmall,
          ),
        if (openAt != null)
          Text('開報時間：$openAt', style: theme.textTheme.bodySmall),
        if (deadline != null)
          Text('報名截止：$deadline', style: theme.textTheme.bodySmall),
        if (venue.isNotEmpty)
          Text('地點：$venue', style: theme.textTheme.bodySmall),
        if (organizer.isNotEmpty)
          Text('主辦：$organizer', style: theme.textTheme.bodySmall),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            if (officialUrl != null)
              FilledButton.tonalIcon(
                icon: const Icon(Icons.open_in_new, size: 17),
                label: const Text('活動官網'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(officialUrl.toString()),
              ),
            if (regUrl != null && regUrl != officialUrl)
              FilledButton.icon(
                icon: const Icon(Icons.edit_calendar, size: 17),
                label: const Text('前往報名'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(regUrl.toString()),
              ),
            if (mapsUrl != null)
              OutlinedButton.icon(
                icon: const Icon(Icons.directions_outlined, size: 17),
                label: const Text('Google 導航'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(mapsUrl.toString()),
              ),
            if (groupItems.isNotEmpty)
              TextButton.icon(
                icon: Icon(expanded ? Icons.expand_less : Icons.bookmark_add_outlined,
                    size: 17),
                label: Text(expanded ? '收合操作' : '收藏／待辦／日曆'),
                onPressed: onToggleExpanded,
              ),
          ],
        ),
        if (expanded && groupItems.isNotEmpty) ...[
          const SizedBox(height: 8),
          CuratedActivityCard(
            items: groupItems,
            entry: 'explore',
            onChanged: onChanged,
          ),
        ],
      ],
    );
  }
}

class _MapFoodItemCard extends ConsumerWidget {
  const _MapFoodItemCard({required this.item});

  final Map<String, dynamic> item;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final merchant = item['merchant']?.toString() ?? '美食店家';
    final summary = item['offer_summary']?.toString() ?? '';
    final category = item['category']?.toString() ?? '';
    final offerType = item['offer_type']?.toString() ?? '';
    final discount = item['nominal_discount']?.toString() ?? '';
    final district = item['district']?.toString() ?? '';
    final address = item['address']?.toString() ?? '';
    final period = item['period_text']?.toString() ?? '';
    final endsOn = item['offer_ends_on']?.toString() ?? '';
    final disclosure = item['disclosure']?.toString() ??
        '公開來源宣稱，未逐項核實，不保證到店可使用';
    final sourceUrl = validActivityUrl(item['source_url']?.toString());
    final mapsUrl = validActivityUrl(item['google_maps_url']?.toString());

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          merchant,
          style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            Chip(
              label: const Text('美食優惠'),
              visualDensity: VisualDensity.compact,
              backgroundColor:
                  theme.colorScheme.tertiaryContainer.withValues(alpha: 0.6),
            ),
            if (category.isNotEmpty)
              Chip(label: Text(category), visualDensity: VisualDensity.compact),
            if (offerType.isNotEmpty)
              Chip(label: Text(offerType), visualDensity: VisualDensity.compact),
            if (discount.isNotEmpty)
              Chip(
                label: Text('折幅：$discount'),
                visualDensity: VisualDensity.compact,
              ),
          ],
        ),
        if (summary.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(
            summary,
            style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
          ),
        ],
        const SizedBox(height: 4),
        Text(
          '門市／地區：$district${address.isEmpty ? '' : ' · $address'}',
          style: theme.textTheme.bodySmall,
        ),
        if (period.isNotEmpty || endsOn.isNotEmpty)
          Text(
            [
              if (period.isNotEmpty) '期間：$period',
              if (endsOn.isNotEmpty) '截止日：$endsOn',
            ].join(' ｜ '),
            style: theme.textTheme.bodySmall,
          ),
        const SizedBox(height: 4),
        Text(disclosure, style: theme.textTheme.labelSmall),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            if (sourceUrl != null)
              FilledButton.tonalIcon(
                icon: const Icon(Icons.open_in_new, size: 17),
                label: const Text('查看來源公告'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(sourceUrl.toString()),
              ),
            if (mapsUrl != null)
              OutlinedButton.icon(
                icon: const Icon(Icons.directions_outlined, size: 17),
                label: const Text('Google 導航'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(mapsUrl.toString()),
              ),
            TextButton.icon(
              icon: const Icon(Icons.add_task, size: 17),
              label: const Text('加入待辦提醒'),
              onPressed: () async {
                try {
                  final noteLines = <String>[
                    summary,
                    '地區：$district',
                    if (period.isNotEmpty) '期間：$period',
                    if (sourceUrl != null) '活動網址：$sourceUrl',
                  ];
                  await ref.read(taskApiProvider).createTask({
                    'title': '[美食優惠] $merchant - $summary',
                    'notes': noteLines.join('\n'),
                    if (endsOn.length >= 10)
                      'due_at': '${endsOn.substring(0, 10)}T23:59:00+08:00',
                  });
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('已加入待辦清單')),
                    );
                  }
                } catch (_) {
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('加入待辦失敗，請稍後再試')),
                    );
                  }
                }
              },
            ),
          ],
        ),
      ],
    );
  }
}
