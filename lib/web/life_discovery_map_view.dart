import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'activity_link.dart';
import 'browser_navigation.dart';
import 'curated_activity_card.dart';
import 'google_maps_canvas.dart';
import 'platform_api.dart';
import 'session_identity.dart';
import 'task_api.dart';

String _precisionLabel(String? precision, {bool multiVenue = false}) {
  final base = switch (precision) {
    'exact_address' => '精準門牌',
    'venue_poi' => '場館地標',
    'multi_venue_primary' => '多場地主會場',
    'district_centroid' => '行政區概略',
    _ => '待定位',
  };
  if (multiVenue && precision != 'multi_venue_primary') {
    return '$base（多場地）';
  }
  return base;
}

Color _pointAccentColor(Map<String, dynamic> point) {
  final layers = (point['layers'] as List? ?? const []).map((e) => e.toString()).toList();
  if (layers.length > 1) return const Color(0xFF7C3AED);
  if (point['has_priority'] == true) return const Color(0xFFD94E28);
  if (layers.contains('food_discounts')) return const Color(0xFFD97706);
  return const Color(0xFF0F766E);
}

const _mapQuickLabels = <String, String>{
  '': '全部時間',
  'latest_3d': '最近三日',
  'ongoing': '正在進行',
  'weekend': '本週末',
  'next_7': '7 天內',
  'next_30': '30 天內',
  'free': '免費',
  'opening_soon': '即將開報',
  'opening_today': '今天開報',
  'closing_soon': '即將截止',
  'limited': '限額優惠',
};

const _mapRegionLabels = <String, String>{
  '': '全台地區',
  'north': '北部',
  'central': '中部',
  'south': '南部',
  'east': '東部',
  'islands': '離島',
};

const _mapFeeLabels = <String, String>{
  '': '不限費用',
  'free': '免費',
  'conditional_free': '條件免費',
  'paid': '付費',
};

const _mapFoodCategoryLabels = <String, String>{
  '': '全部品類',
  '手搖飲': '手搖飲',
  '國民美食': '國民美食',
  '咖啡甜點': '咖啡甜點',
  '餐飲聚餐': '餐飲聚餐',
};

const _mapOfferTypeLabels = <String, String>{
  '': '全部優惠',
  'bogo': '買一送一／買N送N',
  'second_cup': '第二件優惠',
  'percent': '8折以下／票券',
};

const _taiwanCities = <String>[
  '臺北市',
  '新北市',
  '基隆市',
  '桃園市',
  '新竹市',
  '新竹縣',
  '苗栗縣',
  '臺中市',
  '彰化縣',
  '南投縣',
  '雲林縣',
  '嘉義市',
  '嘉義縣',
  '臺南市',
  '高雄市',
  '屏東縣',
  '宜蘭縣',
  '花蓮縣',
  '臺東縣',
  '澎湖縣',
  '金門縣',
  '連江縣',
];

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
    this.initialLayer = 'activities',
    this.initialLayers,
    this.activityParams = const {},
    this.foodParams = const {},
    this.onDataChanged,
  });

  final String initialLayer;
  final Set<String>? initialLayers;
  final Map<String, String> activityParams;
  final Map<String, String> foodParams;
  final VoidCallback? onDataChanged;

  @override
  ConsumerState<LifeDiscoveryMapView> createState() =>
      _LifeDiscoveryMapViewState();
}

class _LifeDiscoveryMapViewState extends ConsumerState<LifeDiscoveryMapView> {
  late Set<String> _layers;
  late TextEditingController _searchController;
  late String _keyword;
  late Map<String, String> _activityFilters;
  late Map<String, String> _foodFilters;
  bool _includeApproximate = true;
  String? _selectedPointId;
  int _selectedItemIndex = 0;
  MapFocusTarget? _focusTarget;
  int _focusNonce = 0;
  int _locateNonce = 0;
  String? _mapRuntimeError;
  Map<String, dynamic>? _cachedData;

  @override
  void initState() {
    super.initState();
    _syncFromWidget(initial: true);
  }

  void _syncFromWidget({required bool initial}) {
    final seedLayers = widget.initialLayers != null && widget.initialLayers!.isNotEmpty
        ? Set<String>.from(widget.initialLayers!)
        : <String>{widget.initialLayer};
    _layers = seedLayers;

    final seedKeyword = (widget.activityParams['keyword'] ??
            widget.foodParams['keyword'] ??
            '')
        .trim();
    _keyword = seedKeyword;
    if (initial) {
      _searchController = TextEditingController(text: seedKeyword);
    } else {
      _searchController.text = seedKeyword;
    }

    _activityFilters = <String, String>{
      for (final e in widget.activityParams.entries)
        if (e.key != 'keyword' && e.value.trim().isNotEmpty)
          e.key: e.value.trim(),
    };
    _foodFilters = <String, String>{
      for (final e in widget.foodParams.entries)
        if (e.key != 'keyword' && e.value.trim().isNotEmpty)
          e.key: e.value.trim(),
    };
    _selectedPointId = null;
    _selectedItemIndex = 0;
  }

  @override
  void didUpdateWidget(covariant LifeDiscoveryMapView oldWidget) {
    super.didUpdateWidget(oldWidget);
    final oldLayers = oldWidget.initialLayers ?? <String>{oldWidget.initialLayer};
    final nextLayers = widget.initialLayers ?? <String>{widget.initialLayer};
    if (!setEquals(oldLayers, nextLayers) ||
        !mapEquals(oldWidget.activityParams, widget.activityParams) ||
        !mapEquals(oldWidget.foodParams, widget.foodParams)) {
      _syncFromWidget(initial: false);
    }
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Set<String> _resolveActiveLayers(Set<String> availableLayers) {
    if (availableLayers.isEmpty) {
      return _layers.isEmpty ? const {'activities'} : _layers;
    }
    final valid = _layers.where(availableLayers.contains).toSet();
    if (valid.isNotEmpty) return valid;
    return <String>{availableLayers.first};
  }

  String _buildQuery(Set<String> activeLayers) {
    final orderedLayers = <String>[
      if (activeLayers.contains('activities')) 'activities',
      if (activeLayers.contains('food_discounts')) 'food_discounts',
    ];
    if (orderedLayers.isEmpty) orderedLayers.add('activities');

    final params = <String, String>{
      'layers': orderedLayers.join(','),
      'include_approximate': _includeApproximate ? 'true' : 'false',
      'limit': '300',
    };
    if (_keyword.isNotEmpty) {
      params['keyword'] = _keyword;
    }

    void mergeAll(Map<String, String> source) {
      for (final entry in source.entries) {
        final v = entry.value.trim();
        if (v.isNotEmpty && !params.containsKey(entry.key)) {
          params[entry.key] = v;
        }
      }
    }

    if (orderedLayers.contains('activities')) {
      mergeAll(_activityFilters);
    }
    if (orderedLayers.contains('food_discounts')) {
      mergeAll(_foodFilters);
    }

    final sortedKeys = params.keys.toList()..sort();
    final ordered = <String, String>{
      for (final key in sortedKeys) key: params[key]!,
    };
    return Uri(queryParameters: ordered).query;
  }

  int _activeFilterCount(Set<String> activeLayers) {
    final keys = <String>{};
    if (activeLayers.contains('activities')) {
      for (final e in _activityFilters.entries) {
        if (e.value.trim().isNotEmpty) keys.add(e.key);
      }
    }
    if (activeLayers.contains('food_discounts')) {
      for (final e in _foodFilters.entries) {
        if (e.value.trim().isNotEmpty) keys.add(e.key);
      }
    }
    var count = keys.length;
    if (!_includeApproximate) count++;
    return count;
  }

  void _toggleLayer(String layer, bool selected, Set<String> availableLayers) {
    setState(() {
      final active = _resolveActiveLayers(availableLayers);
      final next = Set<String>.from(active);
      if (selected) {
        next.add(layer);
      } else if (next.length > 1) {
        next.remove(layer);
      }
      _layers = next;
      _selectedPointId = null;
      _selectedItemIndex = 0;
    });
  }

  void _toggleQuickFilter(String quickKey) {
    setState(() {
      if (_activityFilters['quick'] == quickKey) {
        _activityFilters.remove('quick');
      } else {
        _activityFilters['quick'] = quickKey;
      }
      _selectedPointId = null;
      _selectedItemIndex = 0;
    });
  }

  void _applySearch() {
    FocusScope.of(context).unfocus();
    setState(() {
      _keyword = _searchController.text.trim();
      _selectedPointId = null;
      _selectedItemIndex = 0;
    });
  }

  void _clearAllFilters() {
    setState(() {
      _searchController.clear();
      _keyword = '';
      _activityFilters.clear();
      _foodFilters.clear();
      _includeApproximate = true;
      _selectedPointId = null;
      _selectedItemIndex = 0;
    });
  }

  void _focusOnPoint(Map<String, dynamic> point) {
    final pid = point['point_id']?.toString();
    final lat = (point['lat'] as num?)?.toDouble();
    final lng = (point['lng'] as num?)?.toDouble();
    if (pid == null) return;
    setState(() {
      _selectedPointId = pid;
      _selectedItemIndex = 0;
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

  Future<void> _showUnmappedDialog(
    BuildContext context,
    List<Map<String, dynamic>> unmapped,
  ) async {
    await showDialog<void>(
      context: context,
      builder: (dialogContext) => webPointerShieldBuilder(
        child: AlertDialog(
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
                            runSpacing: 6,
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
      ),
    );
  }

  Future<void> _openFilterSheet(
    BuildContext context,
    Set<String> availableLayers,
    List<Map<String, dynamic>> currentPoints,
  ) async {
    var draftLayers = Set<String>.from(_resolveActiveLayers(availableLayers));
    var draftApprox = _includeApproximate;
    var draftQuick = _activityFilters['quick'] ?? '';
    var draftRegion = _activityFilters['region'] ?? '';
    var draftCity = _activityFilters['city'] ?? _foodFilters['city'] ?? '';
    var draftFee = _activityFilters['fee_kind'] ?? '';
    var draftSavedOnly = _activityFilters['saved_only'] == 'true';
    var draftFoodCategory = _foodFilters['food_category'] ?? '';
    var draftOfferType = _foodFilters['offer_type'] ?? '';

    final cityChoices = <String>{
      ..._taiwanCities,
      for (final p in currentPoints)
        if ((p['city'] ?? '').toString().trim().isNotEmpty)
          p['city'].toString().trim(),
    }.toList();

    final applied = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (sheetCtx) => webPointerShieldBuilder(
        child: StatefulBuilder(
          builder: (sheetCtx, setSheetState) {
            final theme = Theme.of(sheetCtx);
            return DraggableScrollableSheet(
              expand: false,
              initialChildSize: 0.72,
              minChildSize: 0.45,
              maxChildSize: 0.92,
              builder: (_, scrollController) => Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
                    child: Row(
                      children: [
                        const Icon(Icons.tune),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            '地圖圖層與條件篩選',
                            style: theme.textTheme.titleMedium
                                ?.copyWith(fontWeight: FontWeight.w700),
                          ),
                        ),
                        TextButton(
                          onPressed: () => setSheetState(() {
                            draftLayers = availableLayers.isEmpty
                                ? <String>{'activities', 'food_discounts'}
                                : Set<String>.from(availableLayers);
                            draftApprox = true;
                            draftQuick = '';
                            draftRegion = '';
                            draftCity = '';
                            draftFee = '';
                            draftSavedOnly = false;
                            draftFoodCategory = '';
                            draftOfferType = '';
                          }),
                          child: const Text('重設'),
                        ),
                        IconButton(
                          tooltip: '關閉',
                          onPressed: () => Navigator.pop(sheetCtx, false),
                          icon: const Icon(Icons.close),
                        ),
                      ],
                    ),
                  ),
                  const Divider(height: 1),
                  Expanded(
                    child: ListView(
                      controller: scrollController,
                      padding: const EdgeInsets.all(16),
                      children: [
                        Text('顯示圖層', style: theme.textTheme.labelLarge),
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [
                            if (availableLayers.isEmpty ||
                                availableLayers.contains('activities'))
                              FilterChip(
                                avatar: const Icon(Icons.explore_outlined, size: 17),
                                label: const Text('台灣活動'),
                                selected: draftLayers.contains('activities'),
                                onSelected: (on) => setSheetState(() {
                                  if (on) {
                                    draftLayers.add('activities');
                                  } else if (draftLayers.length > 1) {
                                    draftLayers.remove('activities');
                                  }
                                }),
                              ),
                            if (availableLayers.isEmpty ||
                                availableLayers.contains('food_discounts'))
                              FilterChip(
                                avatar: const Icon(Icons.local_dining_outlined, size: 17),
                                label: const Text('雙北美食優惠'),
                                selected: draftLayers.contains('food_discounts'),
                                onSelected: (on) => setSheetState(() {
                                  if (on) {
                                    draftLayers.add('food_discounts');
                                  } else if (draftLayers.length > 1) {
                                    draftLayers.remove('food_discounts');
                                  }
                                }),
                              ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        SwitchListTile.adaptive(
                          contentPadding: EdgeInsets.zero,
                          title: const Text('顯示行政區概略位置'),
                          subtitle: const Text('包含僅標註縣市或行政區（尚未精準到門牌）的項目'),
                          value: draftApprox,
                          onChanged: (v) => setSheetState(() => draftApprox = v),
                        ),
                        const SizedBox(height: 12),
                        Text('縣市', style: theme.textTheme.labelLarge),
                        const SizedBox(height: 6),
                        DropdownButton<String>(
                          isExpanded: true,
                          value: cityChoices.contains(draftCity) ? draftCity : '',
                          items: [
                            const DropdownMenuItem(value: '', child: Text('全部縣市')),
                            for (final c in cityChoices)
                              DropdownMenuItem(value: c, child: Text(c)),
                          ],
                          onChanged: (v) =>
                              setSheetState(() => draftCity = v ?? ''),
                        ),
                        if (draftLayers.contains('activities')) ...[
                          const SizedBox(height: 14),
                          Text('活動時間與條件', style: theme.textTheme.labelLarge),
                          const SizedBox(height: 8),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              for (final entry in _mapQuickLabels.entries)
                                ChoiceChip(
                                  label: Text(entry.value),
                                  selected: draftQuick == entry.key,
                                  onSelected: (_) => setSheetState(
                                      () => draftQuick = entry.key),
                                ),
                            ],
                          ),
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              for (final entry in _mapRegionLabels.entries)
                                ChoiceChip(
                                  label: Text(entry.value),
                                  selected: draftRegion == entry.key,
                                  onSelected: (_) => setSheetState(
                                      () => draftRegion = entry.key),
                                ),
                            ],
                          ),
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              for (final entry in _mapFeeLabels.entries)
                                ChoiceChip(
                                  label: Text(entry.value),
                                  selected: draftFee == entry.key,
                                  onSelected: (_) =>
                                      setSheetState(() => draftFee = entry.key),
                                ),
                              FilterChip(
                                avatar: const Icon(Icons.bookmark_outline, size: 17),
                                label: const Text('只看已收藏活動'),
                                selected: draftSavedOnly,
                                onSelected: (v) =>
                                    setSheetState(() => draftSavedOnly = v),
                              ),
                            ],
                          ),
                        ],
                        if (draftLayers.contains('food_discounts')) ...[
                          const SizedBox(height: 14),
                          Text('美食優惠品類與類型', style: theme.textTheme.labelLarge),
                          const SizedBox(height: 8),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              for (final entry in _mapFoodCategoryLabels.entries)
                                ChoiceChip(
                                  label: Text(entry.value),
                                  selected: draftFoodCategory == entry.key,
                                  onSelected: (_) => setSheetState(
                                      () => draftFoodCategory = entry.key),
                                ),
                            ],
                          ),
                          const SizedBox(height: 8),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              for (final entry in _mapOfferTypeLabels.entries)
                                ChoiceChip(
                                  label: Text(entry.value),
                                  selected: draftOfferType == entry.key,
                                  onSelected: (_) => setSheetState(
                                      () => draftOfferType = entry.key),
                                ),
                            ],
                          ),
                        ],
                      ],
                    ),
                  ),
                  const Divider(height: 1),
                  Padding(
                    padding: const EdgeInsets.all(12),
                    child: SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        key: const ValueKey('map-filter-apply'),
                        onPressed: () => Navigator.pop(sheetCtx, true),
                        child: const Text('套用篩選'),
                      ),
                    ),
                  ),
                ],
              ),
            );
          },
        ),
      ),
    );

    if (applied == true && mounted) {
      setState(() {
        _layers = draftLayers;
        _includeApproximate = draftApprox;
        if (draftQuick.isNotEmpty) {
          _activityFilters['quick'] = draftQuick;
        } else {
          _activityFilters.remove('quick');
        }
        if (draftRegion.isNotEmpty) {
          _activityFilters['region'] = draftRegion;
        } else {
          _activityFilters.remove('region');
        }
        if (draftCity.isNotEmpty) {
          _activityFilters['city'] = draftCity;
          _foodFilters['city'] = draftCity;
        } else {
          _activityFilters.remove('city');
          _foodFilters.remove('city');
        }
        if (draftFee.isNotEmpty) {
          _activityFilters['fee_kind'] = draftFee;
        } else {
          _activityFilters.remove('fee_kind');
        }
        if (draftSavedOnly) {
          _activityFilters['saved_only'] = 'true';
        } else {
          _activityFilters.remove('saved_only');
        }
        if (draftFoodCategory.isNotEmpty) {
          _foodFilters['food_category'] = draftFoodCategory;
        } else {
          _foodFilters.remove('food_category');
        }
        if (draftOfferType.isNotEmpty) {
          _foodFilters['offer_type'] = draftOfferType;
        } else {
          _foodFilters.remove('offer_type');
        }
        _selectedPointId = null;
        _selectedItemIndex = 0;
      });
    }
  }

  Future<void> _openPointsListSheet(
    BuildContext context,
    List<Map<String, dynamic>> points,
  ) async {
    var localFilter = '';
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (sheetCtx) => webPointerShieldBuilder(
        child: StatefulBuilder(
          builder: (sheetCtx, setSheetState) {
            final needle = localFilter.trim().toLowerCase();
            final filtered = needle.isEmpty
                ? points
                : points.where((p) {
                    final venue = (p['venue_label'] ?? '').toString().toLowerCase();
                    final city = (p['city'] ?? '').toString().toLowerCase();
                    final dist = (p['district'] ?? '').toString().toLowerCase();
                    if (venue.contains(needle) ||
                        city.contains(needle) ||
                        dist.contains(needle)) {
                      return true;
                    }
                    final items = (p['items'] as List? ?? const [])
                        .whereType<Map<String, dynamic>>();
                    return items.any((item) =>
                        (item['title'] ?? '').toString().toLowerCase().contains(needle) ||
                        (item['merchant'] ?? '').toString().toLowerCase().contains(needle));
                  }).toList();

            return DraggableScrollableSheet(
              expand: false,
              initialChildSize: 0.68,
              minChildSize: 0.4,
              maxChildSize: 0.9,
              builder: (_, scrollController) => Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
                    child: Row(
                      children: [
                        const Icon(Icons.pin_drop_outlined),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            '已標記地點清單（${filtered.length} 處）',
                            style: Theme.of(sheetCtx)
                                .textTheme
                                .titleMedium
                                ?.copyWith(fontWeight: FontWeight.w700),
                          ),
                        ),
                        IconButton(
                          tooltip: '關閉',
                          onPressed: () => Navigator.pop(sheetCtx),
                          icon: const Icon(Icons.close),
                        ),
                      ],
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 10),
                    child: TextField(
                      decoration: const InputDecoration(
                        hintText: '在目前地點中快速搜尋場館、縣市或活動名稱',
                        prefixIcon: Icon(Icons.search),
                        isDense: true,
                        border: OutlineInputBorder(),
                      ),
                      onChanged: (v) => setSheetState(() => localFilter = v),
                    ),
                  ),
                  const Divider(height: 1),
                  Expanded(
                    child: filtered.isEmpty
                        ? const Center(child: Text('找不到符合的地點'))
                        : ListView.separated(
                            controller: scrollController,
                            itemCount: filtered.length,
                            separatorBuilder: (_, __) => const Divider(height: 1),
                            itemBuilder: (_, index) {
                              final p = filtered[index];
                              final selected =
                                  p['point_id']?.toString() == _selectedPointId;
                              final accent = _pointAccentColor(p);
                              final items = (p['items'] as List? ?? const [])
                                  .whereType<Map<String, dynamic>>()
                                  .toList();
                              final firstTitle = items.isNotEmpty
                                  ? (items.first['title'] ?? '').toString()
                                  : '';
                              return ListTile(
                                selected: selected,
                                leading: CircleAvatar(
                                  radius: 16,
                                  backgroundColor: accent.withValues(alpha: 0.16),
                                  child: Icon(
                                    p['is_approximate'] == true
                                        ? Icons.blur_circular
                                        : Icons.location_on,
                                    color: accent,
                                    size: 18,
                                  ),
                                ),
                                title: Text(
                                  '${p['venue_label'] ?? '地點'} (${p['count'] ?? 1})',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),
                                subtitle: Text(
                                  [
                                    if ((p['city'] ?? '').toString().isNotEmpty)
                                      '${p['city']} ${p['district'] ?? ''}'.trim(),
                                    _precisionLabel(p['geo_precision']?.toString()),
                                    if (firstTitle.isNotEmpty) firstTitle,
                                  ].join(' · '),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),
                                trailing: const Icon(Icons.chevron_right),
                                onTap: () {
                                  Navigator.pop(sheetCtx);
                                  _focusOnPoint(p);
                                },
                              );
                            },
                          ),
                  ),
                ],
              ),
            );
          },
        ),
      ),
    );
  }

  Future<void> _openLegendSheet(
    BuildContext context,
    Map summary,
    int pointsCount,
    int unmappedCount,
  ) async {
    final mappedItems = summary['mapped_items_count'] ?? 0;
    final exactItems = summary['exact_items_count'] ?? 0;
    final approxItems = summary['approximate_items_count'] ?? 0;
    await showModalBottomSheet<void>(
      context: context,
      useSafeArea: true,
      builder: (sheetCtx) => webPointerShieldBuilder(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.info_outline),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      '地圖標記與定位說明',
                      style: Theme.of(sheetCtx)
                          .textTheme
                          .titleMedium
                          ?.copyWith(fontWeight: FontWeight.w700),
                    ),
                  ),
                  IconButton(
                    tooltip: '關閉',
                    onPressed: () => Navigator.pop(sheetCtx),
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                '目前共 $pointsCount 個地點座標 · $mappedItems 筆（精準門牌／地標 $exactItems 筆、行政區概略 $approxItems 筆、線上或無固定地點 $unmappedCount 筆）',
                style: Theme.of(sheetCtx).textTheme.bodySmall,
              ),
              const SizedBox(height: 14),
              const Wrap(
                spacing: 16,
                runSpacing: 10,
                children: [
                  _LegendDot(Color(0xFFD94E28), '限時／焦點活動'),
                  _LegendDot(Color(0xFF0F766E), '一般活動'),
                  _LegendDot(Color(0xFFD97706), '雙北美食優惠'),
                  _LegendDot(Color(0xFF7C3AED), '同地點含活動與美食'),
                  _LegendDot(Color(0xFF64748B), '虛線圓圈：行政區概略位置'),
                ],
              ),
              const SizedBox(height: 12),
              Text(
                '提示：點選地圖空白處可快速收合下方懸空卡片；同一場館若有多場活動，可直接在懸空卡片左右切換。',
                style: Theme.of(sheetCtx).textTheme.bodySmall,
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _openFullVenueSheet(
    BuildContext context,
    Map<String, dynamic> point,
    String currentQuery,
  ) async {
    final items = (point['items'] as List? ?? const [])
        .whereType<Map<String, dynamic>>()
        .toList();
    final expandedLocal = <String>{
      if (items.isNotEmpty)
        (items[_selectedItemIndex.clamp(0, items.length - 1)]['id']?.toString() ?? '0'),
    };
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (sheetCtx) => webPointerShieldBuilder(
        child: StatefulBuilder(
          builder: (sheetCtx, setSheetState) => DraggableScrollableSheet(
            expand: false,
            initialChildSize: 0.72,
            minChildSize: 0.45,
            maxChildSize: 0.94,
            builder: (_, scrollController) => Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
                  child: Row(
                    children: [
                      Icon(
                        point['is_approximate'] == true
                            ? Icons.blur_circular
                            : Icons.place,
                        color: _pointAccentColor(point),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              point['venue_label']?.toString() ?? '地點詳情',
                              style: Theme.of(sheetCtx)
                                  .textTheme
                                  .titleMedium
                                  ?.copyWith(fontWeight: FontWeight.w700),
                            ),
                            Text(
                              '${_precisionLabel(point['geo_precision']?.toString())} · 共 ${items.length} 筆',
                              style: Theme.of(sheetCtx).textTheme.bodySmall,
                            ),
                          ],
                        ),
                      ),
                      IconButton(
                        tooltip: '關閉',
                        onPressed: () => Navigator.pop(sheetCtx),
                        icon: const Icon(Icons.close),
                      ),
                    ],
                  ),
                ),
                const Divider(height: 1),
                Expanded(
                  child: ListView.separated(
                    controller: scrollController,
                    padding: const EdgeInsets.all(16),
                    itemCount: items.length,
                    separatorBuilder: (_, __) => const Divider(height: 24),
                    itemBuilder: (_, index) {
                      final item = items[index];
                      if (item['layer'] == 'food_discounts') {
                        return _MapFoodItemCard(item: item);
                      }
                      final itemId = item['id']?.toString() ?? '$index';
                      return _MapActivityItemCard(
                        item: item,
                        expanded: expandedLocal.contains(itemId),
                        onToggleExpanded: () => setSheetState(() {
                          if (!expandedLocal.add(itemId)) {
                            expandedLocal.remove(itemId);
                          }
                        }),
                        onChanged: () {
                          ref.invalidate(mapItemsProvider(currentQuery));
                          widget.onDataChanged?.call();
                        },
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildTopOverlay(
    BuildContext context, {
    required Set<String> availableLayers,
    required Set<String> activeLayers,
    required List<Map<String, dynamic>> points,
    required List<Map<String, dynamic>> unmapped,
    required bool isDesktop,
    required bool isRefreshing,
  }) {
    final theme = Theme.of(context);
    final filterCount = _activeFilterCount(activeLayers);
    final showActivitiesChip = availableLayers.isEmpty ||
        availableLayers.contains('activities') ||
        activeLayers.contains('activities');
    final showFoodChip = availableLayers.isEmpty ||
        availableLayers.contains('food_discounts') ||
        activeLayers.contains('food_discounts');
    final chipBg = theme.colorScheme.surface.withValues(alpha: 0.96);

    return ConstrainedBox(
      constraints: BoxConstraints(
        maxWidth: isDesktop ? 460 : double.infinity,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          webPointerShieldBuilder(
            child: Material(
              elevation: 4,
              shadowColor: Colors.black26,
              color: chipBg,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(24),
                side: BorderSide(
                  color: theme.colorScheme.outlineVariant.withValues(alpha: 0.8),
                ),
              ),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
                child: Row(
                  children: [
                    Icon(
                      Icons.search,
                      size: 20,
                      color: theme.colorScheme.primary,
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        key: const ValueKey('map-search-field'),
                        controller: _searchController,
                        textInputAction: TextInputAction.search,
                        decoration: const InputDecoration(
                          hintText: '搜尋活動、美食店家、地點...',
                          border: InputBorder.none,
                          enabledBorder: InputBorder.none,
                          focusedBorder: InputBorder.none,
                          filled: false,
                          isDense: true,
                          contentPadding: EdgeInsets.symmetric(vertical: 10),
                        ),
                        onSubmitted: (_) => _applySearch(),
                      ),
                    ),
                    ValueListenableBuilder<TextEditingValue>(
                      valueListenable: _searchController,
                      builder: (_, value, __) {
                        if (value.text.isEmpty && _keyword.isEmpty) {
                          return const SizedBox.shrink();
                        }
                        return IconButton(
                          key: const ValueKey('map-search-clear'),
                          tooltip: '清除搜尋',
                          visualDensity: VisualDensity.compact,
                          onPressed: () {
                            _searchController.clear();
                            if (_keyword.isNotEmpty) {
                              setState(() {
                                _keyword = '';
                                _selectedPointId = null;
                                _selectedItemIndex = 0;
                              });
                            }
                          },
                          icon: const Icon(Icons.close, size: 18),
                        );
                      },
                    ),
                    IconButton(
                      key: const ValueKey('map-filter-sheet-button'),
                      tooltip: '篩選與圖層',
                      visualDensity: VisualDensity.compact,
                      onPressed: () =>
                          _openFilterSheet(context, availableLayers, points),
                      icon: Badge.count(
                        count: filterCount,
                        isLabelVisible: filterCount > 0,
                        child: const Icon(Icons.tune, size: 20),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
          const SizedBox(height: 6),
          webPointerShieldBuilder(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  if (showActivitiesChip)
                    Padding(
                      padding: const EdgeInsets.only(right: 6),
                      child: FilterChip(
                        key: const ValueKey('map-layer-activities'),
                        materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        visualDensity: VisualDensity.compact,
                        backgroundColor: chipBg,
                        avatar: const Icon(Icons.explore_outlined, size: 16),
                        label: const Text('台灣活動'),
                        selected: activeLayers.contains('activities'),
                        onSelected: (on) =>
                            _toggleLayer('activities', on, availableLayers),
                      ),
                    ),
                  if (showFoodChip)
                    Padding(
                      padding: const EdgeInsets.only(right: 6),
                      child: FilterChip(
                        key: const ValueKey('map-layer-food_discounts'),
                        materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        visualDensity: VisualDensity.compact,
                        backgroundColor: chipBg,
                        avatar: const Icon(Icons.local_dining_outlined, size: 16),
                        label: const Text('雙北美食優惠'),
                        selected: activeLayers.contains('food_discounts'),
                        onSelected: (on) =>
                            _toggleLayer('food_discounts', on, availableLayers),
                      ),
                    ),
                  if (activeLayers.contains('activities')) ...[
                    Padding(
                      padding: const EdgeInsets.only(right: 6),
                      child: FilterChip(
                        materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        visualDensity: VisualDensity.compact,
                        backgroundColor: chipBg,
                        label: const Text('本週末'),
                        selected: _activityFilters['quick'] == 'weekend',
                        onSelected: (_) => _toggleQuickFilter('weekend'),
                      ),
                    ),
                    Padding(
                      padding: const EdgeInsets.only(right: 6),
                      child: FilterChip(
                        materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        visualDensity: VisualDensity.compact,
                        backgroundColor: chipBg,
                        label: const Text('免費'),
                        selected: _activityFilters['quick'] == 'free',
                        onSelected: (_) => _toggleQuickFilter('free'),
                      ),
                    ),
                  ],
                  Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: FilterChip(
                      key: const ValueKey('map-toggle-approximate'),
                      materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      visualDensity: VisualDensity.compact,
                      backgroundColor: chipBg,
                      label: const Text('含概略點'),
                      selected: _includeApproximate,
                      onSelected: (on) => setState(() {
                        _includeApproximate = on;
                        _selectedPointId = null;
                        _selectedItemIndex = 0;
                      }),
                    ),
                  ),
                  if (unmapped.isNotEmpty)
                    ActionChip(
                      key: const ValueKey('map-unmapped-button'),
                      materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      visualDensity: VisualDensity.compact,
                      backgroundColor: chipBg,
                      avatar: const Icon(Icons.language, size: 16),
                      label: Text('線上 (${unmapped.length})'),
                      onPressed: () => _showUnmappedDialog(context, unmapped),
                    ),
                ],
              ),
            ),
          ),
          if (isRefreshing) ...[
            const SizedBox(height: 6),
            Align(
              alignment: Alignment.centerLeft,
              child: Material(
                elevation: 2,
                color: chipBg,
                borderRadius: BorderRadius.circular(16),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const SizedBox(
                        width: 12,
                        height: 12,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                      const SizedBox(width: 6),
                      Text('更新地點中…', style: theme.textTheme.labelSmall),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildFloatingToolRail(
    BuildContext context, {
    required bool canRenderMap,
    required List<Map<String, dynamic>> points,
    required Map summary,
    required int unmappedCount,
  }) {
    final theme = Theme.of(context);
    Widget roundButton({
      required Key key,
      required IconData icon,
      required String tooltip,
      required VoidCallback onPressed,
    }) {
      return Material(
        elevation: 3,
        shadowColor: Colors.black26,
        shape: CircleBorder(
          side: BorderSide(
            color: theme.colorScheme.outlineVariant.withValues(alpha: 0.7),
          ),
        ),
        color: theme.colorScheme.surface.withValues(alpha: 0.96),
        child: IconButton(
          key: key,
          tooltip: tooltip,
          constraints: const BoxConstraints.tightFor(width: 42, height: 42),
          padding: EdgeInsets.zero,
          icon: Icon(icon, size: 20, color: theme.colorScheme.onSurface),
          onPressed: onPressed,
        ),
      );
    }

    return webPointerShieldBuilder(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (canRenderMap) ...[
            roundButton(
              key: const ValueKey('map-locate-me'),
              icon: Icons.my_location,
              tooltip: '定位我附近',
              onPressed: () => setState(() => _locateNonce++),
            ),
            const SizedBox(height: 8),
          ],
          roundButton(
            key: const ValueKey('map-points-list-button'),
            icon: Icons.format_list_bulleted,
            tooltip: '地點清單 (${points.length})',
            onPressed: () => _openPointsListSheet(context, points),
          ),
          const SizedBox(height: 8),
          roundButton(
            key: const ValueKey('map-legend-button'),
            icon: Icons.info_outline,
            tooltip: '圖例與統計',
            onPressed: () => _openLegendSheet(
              context,
              summary,
              points.length,
              unmappedCount,
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final configState = ref.watch(mapConfigProvider);
    final theme = Theme.of(context);

    return configState.when(
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (err, _) => Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.error_outline),
                  const SizedBox(width: 10),
                  Flexible(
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
        ),
      ),
      data: (config) {
        final availableLayers = (config['available_layers'] as List? ?? const [])
            .map((e) => e.toString())
            .toSet();
        final activeLayers = _resolveActiveLayers(availableLayers);
        final query = _buildQuery(activeLayers);
        final itemsState = ref.watch(mapItemsProvider(query));
        final fetchedData = itemsState.asData?.value;
        if (fetchedData != null && !identical(_cachedData, fetchedData)) {
          _cachedData = fetchedData;
        }
        final data = fetchedData ?? _cachedData;

        if (data == null && itemsState.isLoading) {
          return const Center(child: CircularProgressIndicator());
        }
        if (data == null && itemsState.hasError) {
          final err = itemsState.error;
          return Center(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const Icon(Icons.error_outline),
                      const SizedBox(width: 10),
                      Flexible(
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
            ),
          );
        }

        final safeData = data ?? const <String, dynamic>{};
        final points = (safeData['points'] as List? ?? const [])
            .whereType<Map<String, dynamic>>()
            .toList();
        final unmapped = (safeData['unmapped'] as List? ?? const [])
            .whereType<Map<String, dynamic>>()
            .toList();
        final summary = safeData['summary'] as Map? ?? const {};

        final mapConfigured = config['configured'] == true;
        final canRenderMap = mapConfigured && _mapRuntimeError == null;

        Map<String, dynamic>? selectedPoint;
        if (_selectedPointId != null) {
          for (final p in points) {
            if (p['point_id']?.toString() == _selectedPointId) {
              selectedPoint = p;
              break;
            }
          }
        }
        // In non-map fallback list mode, keep the first point expanded by default.
        if (!canRenderMap && selectedPoint == null && points.isNotEmpty) {
          selectedPoint = points.first;
        }
        final activePoint = selectedPoint;
        final activePointId = activePoint?['point_id']?.toString();
        final mappedItems = summary['mapped_items_count'] ?? 0;
        final approxItems = summary['approximate_items_count'] ?? 0;

        if (!canRenderMap) {
          return ListView(
            padding: const EdgeInsets.all(12),
            children: [
              _buildTopOverlay(
                context,
                availableLayers: availableLayers,
                activeLayers: activeLayers,
                points: points,
                unmapped: unmapped,
                isDesktop: false,
                isRefreshing: itemsState.isLoading,
              ),
              const SizedBox(height: 8),
              Card(
                key: const ValueKey('map-fallback-banner'),
                color: theme.colorScheme.secondaryContainer.withValues(alpha: 0.45),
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
              const SizedBox(height: 8),
              _FallbackPointSelector(
                points: points,
                selectedPointId: activePointId,
                onSelect: _focusOnPoint,
              ),
              if (activePoint != null) ...[
                const SizedBox(height: 10),
                _FloatingPointCard(
                  point: activePoint,
                  selectedItemIndex: _selectedItemIndex,
                  onSelectItemIndex: (idx) =>
                      setState(() => _selectedItemIndex = idx),
                  onClose: () => setState(() {
                    _selectedPointId = null;
                    _selectedItemIndex = 0;
                  }),
                  onExpandFull: () =>
                      _openFullVenueSheet(context, activePoint, query),
                  scrollableBody: false,
                ),
              ],
            ],
          );
        }

        return LayoutBuilder(
          builder: (context, constraints) {
            final isDesktop = constraints.maxWidth >= 760;
            final cardMaxHeight =
                (constraints.maxHeight * (isDesktop ? 0.56 : 0.45))
                    .clamp(190.0, 380.0);

            return Stack(
              fit: StackFit.expand,
              children: [
                Positioned.fill(
                  child: googleMapsCanvasBuilder(
                    config: config,
                    points: points,
                    selectedPointId: activePointId,
                    focusTarget: _focusTarget,
                    locateNonce: _locateNonce,
                    onSelectPoint: (pid) => setState(() {
                      _selectedPointId = pid;
                      _selectedItemIndex = 0;
                    }),
                    onMapTap: () {
                      if (_selectedPointId != null) {
                        setState(() {
                          _selectedPointId = null;
                          _selectedItemIndex = 0;
                        });
                      }
                    },
                    onError: (msg) {
                      if (mounted) {
                        setState(() => _mapRuntimeError = msg);
                      }
                    },
                  ),
                ),
                Positioned(
                  top: 10,
                  left: 10,
                  right: isDesktop ? null : 10,
                  child: _buildTopOverlay(
                    context,
                    availableLayers: availableLayers,
                    activeLayers: activeLayers,
                    points: points,
                    unmapped: unmapped,
                    isDesktop: isDesktop,
                    isRefreshing: itemsState.isLoading,
                  ),
                ),
                Positioned(
                  top: isDesktop ? 12 : 108,
                  right: 10,
                  child: _buildFloatingToolRail(
                    context,
                    canRenderMap: canRenderMap,
                    points: points,
                    summary: summary,
                    unmappedCount: unmapped.length,
                  ),
                ),
                if (activePoint == null)
                  Positioned(
                    left: 12,
                    right: 12,
                    bottom: 12,
                    child: Center(
                      child: webPointerShieldBuilder(
                        child: Material(
                          key: const ValueKey('map-summary-pill'),
                          elevation: 4,
                          shadowColor: Colors.black26,
                          color: theme.colorScheme.surface.withValues(alpha: 0.96),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(24),
                            side: BorderSide(
                              color: theme.colorScheme.outlineVariant
                                  .withValues(alpha: 0.8),
                            ),
                          ),
                          child: points.isEmpty
                              ? Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 14,
                                    vertical: 8,
                                  ),
                                  child: Row(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      const Icon(Icons.location_off_outlined, size: 17),
                                      const SizedBox(width: 6),
                                      Text(
                                        '目前無符合地點',
                                        style: theme.textTheme.labelMedium,
                                      ),
                                      if (_keyword.isNotEmpty ||
                                          _activeFilterCount(activeLayers) > 0) ...[
                                        const SizedBox(width: 8),
                                        TextButton(
                                          style: TextButton.styleFrom(
                                            visualDensity: VisualDensity.compact,
                                            padding: const EdgeInsets.symmetric(
                                              horizontal: 8,
                                            ),
                                            minimumSize: Size.zero,
                                          ),
                                          onPressed: _clearAllFilters,
                                          child: const Text('重設篩選'),
                                        ),
                                      ],
                                    ],
                                  ),
                                )
                              : InkWell(
                                  borderRadius: BorderRadius.circular(24),
                                  onTap: () =>
                                      _openPointsListSheet(context, points),
                                  child: Padding(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 14,
                                      vertical: 9,
                                    ),
                                    child: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        Icon(
                                          Icons.place_outlined,
                                          size: 17,
                                          color: theme.colorScheme.primary,
                                        ),
                                        const SizedBox(width: 6),
                                        Flexible(
                                          child: Text(
                                            '已標記 ${points.length} 處 · $mappedItems 筆'
                                            '${approxItems is int && approxItems > 0 ? '（含概略 $approxItems）' : ''}'
                                            ' · 點標記看詳情',
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: theme.textTheme.labelMedium
                                                ?.copyWith(
                                              fontWeight: FontWeight.w600,
                                            ),
                                          ),
                                        ),
                                        const SizedBox(width: 4),
                                        const Icon(Icons.keyboard_arrow_up, size: 18),
                                      ],
                                    ),
                                  ),
                                ),
                        ),
                      ),
                    ),
                  )
                else
                  Positioned(
                    left: isDesktop ? 14 : 10,
                    right: isDesktop ? null : 10,
                    bottom: 10,
                    child: ConstrainedBox(
                      constraints: BoxConstraints(
                        maxWidth: isDesktop ? 420 : double.infinity,
                        maxHeight: cardMaxHeight,
                      ),
                      child: webPointerShieldBuilder(
                        child: _FloatingPointCard(
                          point: activePoint,
                          selectedItemIndex: _selectedItemIndex,
                          onSelectItemIndex: (idx) =>
                              setState(() => _selectedItemIndex = idx),
                          onClose: () => setState(() {
                            _selectedPointId = null;
                            _selectedItemIndex = 0;
                          }),
                          onExpandFull: () =>
                              _openFullVenueSheet(context, activePoint, query),
                        ),
                      ),
                    ),
                  ),
              ],
            );
          },
        );
      },
    );
  }
}

class _FloatingPointCard extends ConsumerWidget {
  const _FloatingPointCard({
    required this.point,
    required this.selectedItemIndex,
    required this.onSelectItemIndex,
    required this.onClose,
    required this.onExpandFull,
    this.scrollableBody = true,
  });

  final Map<String, dynamic> point;
  final int selectedItemIndex;
  final ValueChanged<int> onSelectItemIndex;
  final VoidCallback onClose;
  final VoidCallback onExpandFull;
  final bool scrollableBody;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final items = (point['items'] as List? ?? const [])
        .whereType<Map<String, dynamic>>()
        .toList();
    if (items.isEmpty) return const SizedBox.shrink();

    final safeIdx = selectedItemIndex.clamp(0, items.length - 1);
    final activeItem = items[safeIdx];
    final isFood = activeItem['layer'] == 'food_discounts';
    final accent = _pointAccentColor(point);
    final bodyContent = isFood
        ? _FloatingFoodBody(item: activeItem)
        : _FloatingActivityBody(item: activeItem);

    return Material(
      key: const ValueKey('map-point-detail-panel'),
      elevation: 8,
      shadowColor: Colors.black38,
      color: theme.colorScheme.surface,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: BorderSide(
          color: theme.colorScheme.outlineVariant.withValues(alpha: 0.9),
        ),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            padding: const EdgeInsets.fromLTRB(12, 8, 4, 8),
            color: accent.withValues(alpha: 0.10),
            child: Row(
              children: [
                Icon(
                  point['is_approximate'] == true
                      ? Icons.blur_circular
                      : Icons.place,
                  color: accent,
                  size: 19,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        point['venue_label']?.toString() ?? '地點詳情',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      Text(
                        '${_precisionLabel(point['geo_precision']?.toString())} · 共 ${items.length} 筆',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.labelSmall,
                      ),
                    ],
                  ),
                ),
                IconButton(
                  key: const ValueKey('map-expand-detail-sheet'),
                  tooltip: '展開完整詳情',
                  visualDensity: VisualDensity.compact,
                  onPressed: onExpandFull,
                  icon: const Icon(Icons.open_in_full, size: 18),
                ),
                IconButton(
                  key: const ValueKey('map-close-floating-card'),
                  tooltip: '收合',
                  visualDensity: VisualDensity.compact,
                  onPressed: onClose,
                  icon: const Icon(Icons.close, size: 20),
                ),
              ],
            ),
          ),
          if (items.length > 1)
            Container(
              height: 36,
              padding: const EdgeInsets.symmetric(horizontal: 6),
              decoration: BoxDecoration(
                border: Border(
                  bottom: BorderSide(
                    color: theme.colorScheme.outlineVariant.withValues(alpha: 0.5),
                  ),
                ),
              ),
              child: Row(
                children: [
                  IconButton(
                    key: const ValueKey('map-item-prev'),
                    tooltip: '上一筆',
                    visualDensity: VisualDensity.compact,
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints.tightFor(width: 30, height: 30),
                    icon: const Icon(Icons.chevron_left, size: 20),
                    onPressed: safeIdx > 0
                        ? () => onSelectItemIndex(safeIdx - 1)
                        : () => onSelectItemIndex(items.length - 1),
                  ),
                  Text(
                    '${safeIdx + 1} / ${items.length}',
                    style: theme.textTheme.labelMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  IconButton(
                    key: const ValueKey('map-item-next'),
                    tooltip: '下一筆',
                    visualDensity: VisualDensity.compact,
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints.tightFor(width: 30, height: 30),
                    icon: const Icon(Icons.chevron_right, size: 20),
                    onPressed: safeIdx + 1 < items.length
                        ? () => onSelectItemIndex(safeIdx + 1)
                        : () => onSelectItemIndex(0),
                  ),
                  const SizedBox(width: 6),
                  if (items.length <= 6)
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        for (var idx = 0; idx < items.length; idx++)
                          InkWell(
                            borderRadius: BorderRadius.circular(8),
                            onTap: () => onSelectItemIndex(idx),
                            child: Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 3,
                                vertical: 6,
                              ),
                              child: AnimatedContainer(
                                duration: const Duration(milliseconds: 160),
                                width: idx == safeIdx ? 16 : 6,
                                height: 6,
                                decoration: BoxDecoration(
                                  color: idx == safeIdx
                                      ? accent
                                      : theme.colorScheme.outlineVariant,
                                  borderRadius: BorderRadius.circular(4),
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  const Spacer(),
                  TextButton(
                    style: TextButton.styleFrom(
                      visualDensity: VisualDensity.compact,
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 8,
                        vertical: 4,
                      ),
                      minimumSize: Size.zero,
                    ),
                    onPressed: onExpandFull,
                    child: Text('全部 ${items.length} 筆'),
                  ),
                ],
              ),
            ),
          if (scrollableBody)
            Flexible(
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
                child: bodyContent,
              ),
            )
          else
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
              child: bodyContent,
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(10, 0, 10, 10),
            child: isFood
                ? _FloatingFoodActions(item: activeItem)
                : _FloatingActivityActions(
                    item: activeItem,
                    onOpenFull: onExpandFull,
                  ),
          ),
        ],
      ),
    );
  }
}

class _FloatingActivityBody extends StatelessWidget {
  const _FloatingActivityBody({required this.item});

  final Map<String, dynamic> item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final title = item['title']?.toString() ?? '未命名活動';
    final start = activityDisplayDate(item['start_at_tpe'] ?? item['starts_on']);
    final end = activityDisplayDate(item['end_at_tpe'] ?? item['ends_on']);
    final openAt = activityDisplayDate(item['registration_open_at_tpe']);
    final deadline = activityDisplayDate(item['registration_deadline_at_tpe']);
    final venue = item['venue']?.toString() ?? '';
    final feeLabel = switch (item['fee_kind']) {
      'free' => '免費',
      'paid' => '付費',
      'conditional_free' => '條件免費',
      _ => '費用待確認',
    };
    final verification = item['verification_status']?.toString() ?? 'unknown';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          title,
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 6),
        Wrap(
          spacing: 6,
          runSpacing: 4,
          children: [
            if (item['has_priority'] == true)
              _CompactTag(
                '焦點／限額',
                bg: theme.colorScheme.errorContainer.withValues(alpha: 0.7),
              ),
            _CompactTag(feeLabel),
            _CompactTag(
              verification == 'verified'
                  ? '主辦已核實'
                  : verification == 'pending_review'
                      ? '資訊待核'
                      : '狀態未知',
            ),
            if (item['is_multi_venue'] == true) const _CompactTag('多場地主會場'),
          ],
        ),
        const SizedBox(height: 6),
        if (start != null)
          Text(
            '活動：$start${end != null && end != start ? ' ～ $end' : ''}',
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.bodySmall,
          ),
        if (openAt != null || deadline != null)
          Text(
            [
              if (openAt != null) '開報：$openAt',
              if (deadline != null) '截止：$deadline',
            ].join(' ｜ '),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.bodySmall,
          ),
        if (venue.isNotEmpty)
          Text(
            venue,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
      ],
    );
  }
}

class _FloatingActivityActions extends ConsumerWidget {
  const _FloatingActivityActions({
    required this.item,
    required this.onOpenFull,
  });

  final Map<String, dynamic> item;
  final VoidCallback onOpenFull;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final officialUrl =
        validActivityUrl(item['official_url']?.toString()) ??
            validActivityUrl(item['source_url']?.toString());
    final regUrl = validActivityUrl(item['registration_url']?.toString());
    final mapsUrl = validActivityUrl(item['google_maps_url']?.toString());
    final groupItems = (item['group_items'] as List? ?? const [])
        .whereType<Map<String, dynamic>>()
        .toList();

    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(
        children: [
          if (officialUrl != null)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: FilledButton.tonalIcon(
                icon: const Icon(Icons.open_in_new, size: 16),
                label: const Text('活動官網'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(officialUrl.toString()),
              ),
            ),
          if (regUrl != null && regUrl != officialUrl)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: FilledButton.icon(
                icon: const Icon(Icons.edit_calendar, size: 16),
                label: const Text('前往報名'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(regUrl.toString()),
              ),
            ),
          if (mapsUrl != null)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: OutlinedButton.icon(
                icon: const Icon(Icons.directions_outlined, size: 16),
                label: const Text('Google 導航'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(mapsUrl.toString()),
              ),
            ),
          if (groupItems.isNotEmpty)
            TextButton.icon(
              icon: const Icon(Icons.bookmark_add_outlined, size: 16),
              label: const Text('收藏／待辦'),
              onPressed: onOpenFull,
            ),
        ],
      ),
    );
  }
}

class _FloatingFoodBody extends StatelessWidget {
  const _FloatingFoodBody({required this.item});

  final Map<String, dynamic> item;

  @override
  Widget build(BuildContext context) {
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

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          merchant,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 5),
        Wrap(
          spacing: 6,
          runSpacing: 4,
          children: [
            _CompactTag(
              '美食優惠',
              bg: theme.colorScheme.tertiaryContainer.withValues(alpha: 0.65),
            ),
            if (category.isNotEmpty) _CompactTag(category),
            if (offerType.isNotEmpty) _CompactTag(offerType),
            if (discount.isNotEmpty) _CompactTag('折幅：$discount'),
          ],
        ),
        if (summary.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(
            summary,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
          ),
        ],
        const SizedBox(height: 4),
        Text(
          [
            if (district.isNotEmpty || address.isNotEmpty)
              '$district${address.isEmpty ? '' : ' · $address'}'.trim(),
            if (period.isNotEmpty) period,
            if (endsOn.isNotEmpty) '至 $endsOn',
          ].join(' ｜ '),
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.bodySmall,
        ),
      ],
    );
  }
}

class _FloatingFoodActions extends ConsumerWidget {
  const _FloatingFoodActions({required this.item});

  final Map<String, dynamic> item;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final merchant = item['merchant']?.toString() ?? '美食店家';
    final summary = item['offer_summary']?.toString() ?? '';
    final district = item['district']?.toString() ?? '';
    final period = item['period_text']?.toString() ?? '';
    final endsOn = item['offer_ends_on']?.toString() ?? '';
    final sourceUrl = validActivityUrl(item['source_url']?.toString());
    final mapsUrl = validActivityUrl(item['google_maps_url']?.toString());

    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(
        children: [
          if (sourceUrl != null)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: FilledButton.tonalIcon(
                icon: const Icon(Icons.open_in_new, size: 16),
                label: const Text('查看來源公告'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(sourceUrl.toString()),
              ),
            ),
          if (mapsUrl != null)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: OutlinedButton.icon(
                icon: const Icon(Icons.directions_outlined, size: 16),
                label: const Text('Google 導航'),
                onPressed: () => ref
                    .read(browserNavigationProvider)
                    .openExternal(mapsUrl.toString()),
              ),
            ),
          TextButton.icon(
            icon: const Icon(Icons.add_task, size: 16),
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
    );
  }
}

class _CompactTag extends StatelessWidget {
  const _CompactTag(this.label, {this.bg});

  final String label;
  final Color? bg;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: bg ?? theme.colorScheme.surfaceContainerHighest.withValues(alpha: 0.7),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Text(label, style: theme.textTheme.labelSmall),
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
        const SizedBox(width: 6),
        Text(label, style: Theme.of(context).textTheme.bodySmall),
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
        constraints: const BoxConstraints(maxHeight: 420),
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
                icon: Icon(
                  expanded ? Icons.expand_less : Icons.bookmark_add_outlined,
                  size: 17,
                ),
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
