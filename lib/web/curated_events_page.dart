import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'curated_activity_card.dart';
import 'discovery_map_page.dart';
import 'platform_api.dart';
import 'session_identity.dart';
import 'visual_system.dart';

final curatedListProvider = FutureProvider.family<Map<String, dynamic>, String>((ref, query) {
  ref.watch(curatedMutationEpochProvider);
  if (ref.watch(sessionIdentityProvider) == null) {
    throw StateError('Authentication required');
  }
  return ref.read(platformApiProvider).get('/free-events/curated?$query');
});

final curatedOptionsProvider = FutureProvider<Map<String, dynamic>>((ref) {
  if (ref.watch(sessionIdentityProvider) == null) {
    throw StateError('Authentication required');
  }
  return ref.read(platformApiProvider).get('/free-events/curated/filters');
});

class CuratedEventsPage extends ConsumerStatefulWidget {
  const CuratedEventsPage({
    super.key,
    this.entry = 'explore',
  });

  final String entry;

  @override
  ConsumerState<CuratedEventsPage> createState() => _CuratedEventsPageState();
}

class _CuratedEventsPageState extends ConsumerState<CuratedEventsPage> {
  final search = TextEditingController();
  String keyword = '';
  String quick = '';
  String region = '';
  String city = '';
  String category = '';
  String district = '';
  String fee = '';
  String verification = '';
  DateTime? from;
  bool savedOnly = false;
  List<int> offsets = [0];
  String? snapshot;

  @override
  void didUpdateWidget(covariant CuratedEventsPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.entry != widget.entry) {
      // Keep saved filters reset when a legacy route changes.
      quick = '';
      savedOnly = false;
      offsets = [0];
      snapshot = null;
    }
  }

  // Keep the discovery shortcuts in priority order.
  static const explorationChips = {
    'latest_3d': '最近三日收錄',
    'ongoing': '正在進行',
    'weekend': '本週末',
  };

  // Secondary shortcuts live in the "更多" menu without changing API keys.
  static const explorationMoreChips = {
    'next_7': '7 天內開始',
    'next_30': '30 天內開始',
    'free': '免費活動',
    'opening_soon': '即將開報',
    'opening_today': '今天開報',
    'closing_soon': '3 天內截止',
    'limited': '限額優惠',
    'unknown_time': '時間待公布',
  };

  static const regions = {
    '': '全台',
    'north': '北部',
    'central': '中部',
    'south': '南部',
    'east': '東部',
    'islands': '離島',
  };

  static const _verificationLabels = {
    '': '不限核證狀態',
    'pending_review': '可報名資訊待核',
    'verified': '主辦資料已核實',
    'unknown': '核證狀態未知',
  };

  static const _feeLabels = {
    '': '不限費用',
    'free': '免費',
    'paid': '付費',
    'conditional_free': '條件免費',
    'unknown': '費用未知',
  };

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  void filter(VoidCallback change) => setState(() {
    change();
    offsets = [0];
    snapshot = null;
  });

  int get _advancedFilterCount {
    var count = 0;
    if (region.isNotEmpty) count++;
    if (city.isNotEmpty) count++;
    if (category.isNotEmpty) count++;
    if (district.isNotEmpty) count++;
    if (fee.isNotEmpty) count++;
    if (verification.isNotEmpty) count++;
    if (from != null) count++;
    return count;
  }

  String _query(int offset) {
    final params = <String, String>{
      'entry': 'explore',
      'limit': offset == 0 ? '5' : '10',
      'offset': '$offset',
    };
    if (keyword.isNotEmpty) params['keyword'] = keyword;
    if (quick.isNotEmpty) params['quick'] = quick;
    if (region.isNotEmpty) params['region'] = region;
    if (city.isNotEmpty) params['city'] = city;
    if (category.isNotEmpty) params['category'] = category;
    if (district.isNotEmpty) params['district'] = district;
    if (fee.isNotEmpty) params['fee_kind'] = fee;
    if (verification.isNotEmpty) params['verification_status'] = verification;
    if (savedOnly) params['saved_only'] = 'true';
    if (offset != 0 && snapshot != null) params['as_of'] = snapshot!;
    if (from != null) {
      final d = from!;
      params['starts_from'] =
          '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
    }
    return Uri(queryParameters: params).query;
  }

  Map<String, String> _mapActivityParams({String? overrideKeyword}) {
    final params = <String, String>{};
    final effectiveKeyword = (overrideKeyword ?? keyword).trim();
    if (effectiveKeyword.isNotEmpty) params['keyword'] = effectiveKeyword;
    if (quick.isNotEmpty) params['quick'] = quick;
    if (region.isNotEmpty) params['region'] = region;
    if (city.isNotEmpty) params['city'] = city;
    if (category.isNotEmpty) params['category'] = category;
    if (district.isNotEmpty) params['district'] = district;
    if (fee.isNotEmpty) params['fee_kind'] = fee;
    if (verification.isNotEmpty) params['verification_status'] = verification;
    if (savedOnly) params['saved_only'] = 'true';
    if (from != null) {
      final d = from!;
      params['starts_from'] =
          '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
    }
    return params;
  }

  void _openMap(BuildContext context, {String? overrideKeyword}) {
    final params = _mapActivityParams(overrideKeyword: overrideKeyword);
    final router = GoRouter.maybeOf(context);
    if (router != null) {
      final uri = Uri(
        path: '/more/map',
        queryParameters: <String, String>{'layer': 'activities', ...params},
      );
      router.push(uri.toString());
      return;
    }
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => DiscoveryMapPage(
          initialLayers: const {'activities'},
          initialActivityParams: params,
        ),
      ),
    );
  }

  void _refreshPages() {
    final keys = offsets.map(_query).toList();
    setState(() {
      offsets = [0];
      snapshot = null;
    });
    for (final key in keys) {
      ref.invalidate(curatedListProvider(key));
    }
  }

  void _clearAllFilters() => filter(() {
    keyword = '';
    search.clear();
    quick = '';
    region = '';
    city = '';
    district = '';
    category = '';
    fee = '';
    verification = '';
    from = null;
    savedOnly = false;
  });

  Future<void> _openFilterSheet(
    BuildContext context,
    Map<String, dynamic> options,
  ) async {
    var draftRegion = region;
    var draftCity = city;
    var draftCategory = category;
    var draftDistrict = district;
    var draftVerification = verification;
    var draftFee = fee;
    DateTime? draftFrom = from;
    var resetNonce = 0;
    final cityList = (options['cities'] as List? ?? const [])
        .whereType<String>()
        .where((e) => e.isNotEmpty)
        .toSet()
        .toList();
    final catList = (options['categories'] as List? ?? const [])
        .whereType<String>()
        .where((e) => e.isNotEmpty)
        .toSet()
        .toList();

    final applied = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (sheetCtx) => StatefulBuilder(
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
                          '進階條件篩選',
                          style: theme.textTheme.titleMedium
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                      ),
                      TextButton(
                        onPressed: () {
                          setSheetState(() {
                            resetNonce++;
                            draftRegion = '';
                            draftCity = '';
                            draftCategory = '';
                            draftDistrict = '';
                            draftVerification = '';
                            draftFee = '';
                            draftFrom = null;
                          });
                        },
                        child: const Text('清除篩選'),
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
                      Text('地區', style: theme.textTheme.labelLarge),
                      const SizedBox(height: 8),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          for (final e in regions.entries)
                            ChoiceChip(
                              label: Text(e.value),
                              selected: draftRegion == e.key,
                              onSelected: (_) =>
                                  setSheetState(() => draftRegion = e.key),
                            ),
                        ],
                      ),
                      const SizedBox(height: 14),
                      Row(
                        children: [
                          Expanded(
                            child: DropdownButton<String>(
                              isExpanded: true,
                              value: cityList.contains(draftCity) ? draftCity : '',
                              items: [
                                const DropdownMenuItem(
                                    value: '', child: Text('全部縣市')),
                                for (final c in cityList)
                                  DropdownMenuItem(value: c, child: Text(c)),
                              ],
                              onChanged: (v) =>
                                  setSheetState(() => draftCity = v ?? ''),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: TextFormField(
                              key: ValueKey('activity-filter-district-$resetNonce'),
                              initialValue: draftDistrict,
                              decoration: const InputDecoration(
                                labelText: '行政區',
                                hintText: '例：中正區',
                                isDense: true,
                                border: OutlineInputBorder(),
                              ),
                              onChanged: (v) => draftDistrict = v.trim(),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 14),
                      Text('活動類別', style: theme.textTheme.labelLarge),
                      const SizedBox(height: 6),
                      DropdownButton<String>(
                        isExpanded: true,
                        value: catList.contains(draftCategory) ? draftCategory : '',
                        items: [
                          const DropdownMenuItem(value: '', child: Text('全部類別')),
                          for (final c in catList)
                            DropdownMenuItem(value: c, child: Text(c)),
                        ],
                        onChanged: (v) =>
                            setSheetState(() => draftCategory = v ?? ''),
                      ),
                      const SizedBox(height: 14),
                      Text('費用與核證狀態', style: theme.textTheme.labelLarge),
                      const SizedBox(height: 8),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          for (final e in _feeLabels.entries)
                            ChoiceChip(
                              label: Text(e.value),
                              selected: draftFee == e.key,
                              onSelected: (_) =>
                                  setSheetState(() => draftFee = e.key),
                            ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      DropdownButton<String>(
                        isExpanded: true,
                        value: _verificationLabels.containsKey(draftVerification)
                            ? draftVerification
                            : '',
                        items: [
                          for (final e in _verificationLabels.entries)
                            DropdownMenuItem(value: e.key, child: Text(e.value)),
                        ],
                        onChanged: (v) =>
                            setSheetState(() => draftVerification = v ?? ''),
                      ),
                      const SizedBox(height: 12),
                      OutlinedButton.icon(
                        icon: const Icon(Icons.event),
                        label: Text(
                          draftFrom == null
                              ? '選擇活動開始日期'
                              : '開始日期：${draftFrom!.year}/${draftFrom!.month}/${draftFrom!.day}',
                        ),
                        onPressed: () async {
                          final picked = await showDatePicker(
                            context: sheetCtx,
                            initialDate: draftFrom ?? DateTime.now(),
                            firstDate: DateTime(2000),
                            lastDate: DateTime(2100),
                          );
                          if (picked != null && sheetCtx.mounted) {
                            setSheetState(() => draftFrom = picked);
                          }
                        },
                      ),
                    ],
                  ),
                ),
                const Divider(height: 1),
                Padding(
                  padding: const EdgeInsets.all(12),
                  child: SizedBox(
                    width: double.infinity,
                    child: FilledButton(
                      key: const ValueKey('activity-filter-apply'),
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
    );

    if (applied == true && mounted) {
      filter(() {
        region = draftRegion;
        city = draftCity;
        category = draftCategory;
        district = draftDistrict;
        verification = draftVerification;
        fee = draftFee;
        from = draftFrom;
      });
    }
  }

  List<Widget> _activeFilterChips() {
    final chips = <Widget>[];
    void addChip(String label, VoidCallback onRemove) {
      chips.add(
        Padding(
          padding: const EdgeInsets.only(right: 6),
          child: InputChip(
            visualDensity: VisualDensity.compact,
            materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
            label: Text(label),
            onDeleted: () => filter(onRemove),
          ),
        ),
      );
    }

    if (keyword.isNotEmpty) {
      addChip('關鍵字：$keyword', () {
        keyword = '';
        search.clear();
      });
    }
    if (region.isNotEmpty) {
      addChip(regions[region] ?? region, () => region = '');
    }
    if (city.isNotEmpty) addChip(city, () => city = '');
    if (district.isNotEmpty) addChip(district, () => district = '');
    if (category.isNotEmpty) addChip(category, () => category = '');
    if (fee.isNotEmpty) {
      addChip(_feeLabels[fee] ?? fee, () => fee = '');
    }
    if (verification.isNotEmpty) {
      addChip(_verificationLabels[verification] ?? verification,
          () => verification = '');
    }
    if (from != null) {
      addChip('${from!.year}/${from!.month}/${from!.day} 起',
          () => from = null);
    }
    return chips;
  }

  @override
  Widget build(BuildContext context) {
    final features = ref.watch(effectiveFeaturesProvider).asData?.value;
    // Existing accounts may still have the legacy opportunity feature enabled.
    // Do not disable the unified list solely because the old tab was removed.
    final canExplore = features?['explore'] == true ||
        features?['opportunities'] == true;
    final chips = explorationChips;
    final optionState = ref.watch(curatedOptionsProvider);
    final options = optionState.asData?.value ?? const <String, dynamic>{};
    final pages = <Widget>[];
    var hasMore = false;
    int? nextOffset;
    var loadingLast = false;

    for (final offset in offsets) {
      final key = _query(offset);
      final result = ref.watch(curatedListProvider(key));
      final last = offset == offsets.last;
      pages.add(result.when(
        loading: () {
          if (last) loadingLast = true;
          return const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: CircularProgressIndicator()),
          );
        },
        error: (error, __) {
          final detail = error.toString();
          final message = detail.contains('API 403')
              ? '此帳號尚未開放活動功能，請檢查管理員的功能設定。'
              : detail.contains('API 401')
                  ? '登入已失效，請重新登入。'
                  : '活動載入失敗，請檢查連線後重試。';
          return Padding(
            padding: const EdgeInsets.all(12),
            child: Row(
              children: [
                Expanded(child: Text(message)),
                TextButton(
                  onPressed: () => ref.invalidate(curatedListProvider(key)),
                  child: const Text('重試'),
                ),
              ],
            ),
          );
        },
        data: (data) {
          if (offset == 0) snapshot = data['snapshot']?.toString();
          if (last) {
            hasMore = data['has_more'] == true;
            nextOffset = int.tryParse(data['next_cursor']?.toString() ?? '');
          }
          final items = (data['items'] as List? ?? const [])
              .whereType<Map<String, dynamic>>()
              .toList();
          final groups = groupActivities(items);
          final visibleIds =
              items.map((x) => x['identity_key']?.toString() ?? '').toList();
          // The actions API has an explicit 100-ID/6500-char upper bound.
          // Fall back to per-group queries for unusually large parent groups.
          final batchedActionIds = visibleIds.length <= 100 &&
                  visibleIds.every((id) => RegExp(r'^[0-9a-f]{64}$').hasMatch(id))
              ? visibleIds.join(',')
              : null;
          if (groups.isEmpty && offset == 0) {
            return Padding(
              padding: const EdgeInsets.symmetric(vertical: 24),
              child: Column(
                children: [
                  const Icon(Icons.search_off_outlined, size: 44),
                  const SizedBox(height: 8),
                  const Text('目前沒有符合條件的活動'),
                  TextButton(
                    onPressed: _clearAllFilters,
                    child: const Text('清除篩選'),
                  ),
                ],
              ),
            );
          }
          Widget activityCard(List<Map<String, dynamic>> group) {
            final title = group.first['title']?.toString();
            return CuratedActivityCard(
              key: ValueKey(
                'group-${group.first['parent_event_key'] ?? group.first['handoff_event_key'] ?? group.first['identity_key']}',
              ),
              items: group,
              entry: 'explore',
              actionIds: batchedActionIds,
              onOpenMap: () => _openMap(context, overrideKeyword: title),
              onChanged: _refreshPages,
            );
          }

          return LayoutBuilder(
            builder: (context, constraints) {
              if (constraints.maxWidth < 840) {
                return Column(
                  children: [
                    for (final group in groups) activityCard(group),
                  ],
                );
              }
              return Column(
                children: [
                  for (var i = 0; i < groups.length; i += 2)
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(child: activityCard(groups[i])),
                        const SizedBox(width: 12),
                        Expanded(
                          child: i + 1 < groups.length
                              ? activityCard(groups[i + 1])
                              : const SizedBox.shrink(),
                        ),
                      ],
                    ),
                ],
              );
            },
          );
        },
      ));
    }

    final width = MediaQuery.sizeOf(context).width;
    final compact = width < 600;
    final activeChips = _activeFilterChips();
    final filterBadgeCount = _advancedFilterCount;

    return Scaffold(
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1160),
          child: RefreshIndicator(
            onRefresh: () async {
              ref.invalidate(curatedOptionsProvider);
              _refreshPages();
              await ref.read(curatedListProvider(_query(0)).future);
            },
            child: ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: EdgeInsets.all(compact ? 12 : 16),
              children: [
                LifeFeatureHeader(
                  feature: LifeVisualFeature.explore,
                  trailing: FilledButton.tonalIcon(
                    key: const ValueKey('activity-view-map'),
                    onPressed: () => _openMap(context),
                    icon: const Icon(Icons.map_outlined, size: 18),
                    label: const Text('地圖'),
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                  '活動與報名資訊以原站為準；收藏不代表已報名。',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: search,
                        textInputAction: TextInputAction.search,
                        decoration: InputDecoration(
                          prefixIcon: const Icon(Icons.search),
                          hintText: '搜尋標題、主辦、地點、活動內容',
                          isDense: true,
                          suffixIcon: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              ValueListenableBuilder<TextEditingValue>(
                                valueListenable: search,
                                builder: (_, val, __) {
                                  if (val.text.isEmpty && keyword.isEmpty) {
                                    return const SizedBox.shrink();
                                  }
                                  return IconButton(
                                    key: const ValueKey('activity-search-clear'),
                                    tooltip: '清除搜尋',
                                    onPressed: () {
                                      search.clear();
                                      if (keyword.isNotEmpty) {
                                        filter(() => keyword = '');
                                      }
                                    },
                                    icon: const Icon(Icons.close, size: 18),
                                  );
                                },
                              ),
                              IconButton(
                                tooltip: '搜尋',
                                onPressed: () =>
                                    filter(() => keyword = search.text.trim()),
                                icon: const Icon(Icons.arrow_forward),
                              ),
                            ],
                          ),
                          border: const OutlineInputBorder(),
                        ),
                        onSubmitted: (v) => filter(() => keyword = v.trim()),
                      ),
                    ),
                    const SizedBox(width: 8),
                    OutlinedButton.icon(
                      key: const ValueKey('activity-filter-sheet-button'),
                      onPressed: () => _openFilterSheet(context, options),
                      icon: Badge.count(
                        count: filterBadgeCount,
                        isLabelVisible: filterBadgeCount > 0,
                        child: const Icon(Icons.tune, size: 18),
                      ),
                      label: const Text('篩選'),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      ChoiceChip(
                        key: const ValueKey('activity-mode-all'),
                        label: const Text('全部活動'),
                        selected: !savedOnly,
                        onSelected: canExplore
                            ? (_) => filter(() {
                                  savedOnly = false;
                                  quick = '';
                                })
                            : null,
                      ),
                      const SizedBox(width: 7),
                      ChoiceChip(
                        key: const ValueKey('activity-mode-saved'),
                        label: const Text('已收藏'),
                        avatar: const Icon(Icons.bookmark_outline, size: 17),
                        selected: savedOnly,
                        onSelected: canExplore
                            ? (_) => filter(() {
                                  savedOnly = true;
                                  quick = '';
                                })
                            : null,
                      ),
                      const SizedBox(width: 10),
                      for (final entry in chips.entries)
                        Padding(
                          padding: const EdgeInsets.only(right: 7),
                          child: ChoiceChip(
                            label: Text(entry.value),
                            selected: quick == entry.key,
                            onSelected: (on) =>
                                filter(() => quick = on ? entry.key : ''),
                          ),
                        ),
                      PopupMenuButton<String>(
                        key: const ValueKey('activity-more-quick-filters'),
                        tooltip: '更多活動篩選',
                        onSelected: (value) => filter(
                          () => quick = quick == value ? '' : value,
                        ),
                        itemBuilder: (context) => [
                          for (final entry in explorationMoreChips.entries)
                            CheckedPopupMenuItem<String>(
                              value: entry.key,
                              checked: quick == entry.key,
                              child: Text(entry.value),
                            ),
                        ],
                        child: Chip(
                          avatar: const Icon(Icons.arrow_drop_down),
                          backgroundColor: explorationMoreChips.containsKey(quick)
                              ? Theme.of(context).colorScheme.secondaryContainer
                              : null,
                          label: Text(
                            explorationMoreChips.containsKey(quick)
                                ? '更多：${explorationMoreChips[quick]}'
                                : '更多',
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                if (activeChips.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        ...activeChips,
                        TextButton(
                          onPressed: _clearAllFilters,
                          child: const Text('清除全部'),
                        ),
                      ],
                    ),
                  ),
                ],
                const SizedBox(height: 12),
                ...pages,
                if (loadingLast) const SizedBox(height: 12),
                if (hasMore && nextOffset != null)
                  Center(
                    child: OutlinedButton.icon(
                      key: const ValueKey('curated-load-more'),
                      onPressed: () => setState(() => offsets.add(nextOffset!)),
                      icon: const Icon(Icons.expand_more),
                      label: const Text('再看 10 筆'),
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
