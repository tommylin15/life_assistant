import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'activity_link.dart';
import 'browser_navigation.dart';
import 'discovery_map_page.dart';
import 'platform_api.dart';
import 'session_identity.dart';
import 'task_api.dart';
import 'visual_system.dart';

final foodDiscountsListProvider =
    FutureProvider.family<Map<String, dynamic>, String>((ref, query) {
  if (ref.watch(sessionIdentityProvider) == null) {
    throw StateError('Authentication required');
  }
  return ref.read(platformApiProvider).get('/food-discounts?$query');
});

final foodDiscountsFiltersProvider =
    FutureProvider<Map<String, dynamic>>((ref) {
  if (ref.watch(sessionIdentityProvider) == null) {
    throw StateError('Authentication required');
  }
  return ref.read(platformApiProvider).get('/food-discounts/filters');
});

class FoodDiscountsPage extends ConsumerStatefulWidget {
  const FoodDiscountsPage({super.key});

  @override
  ConsumerState<FoodDiscountsPage> createState() => _FoodDiscountsPageState();
}

class _FoodDiscountsPageState extends ConsumerState<FoodDiscountsPage> {
  final TextEditingController _search = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  String _keyword = '';
  String _city = '';
  String _district = '';
  String _category = '';
  String _offerType = '';
  int _offset = 0;

  static const _categories = <String, String>{
    '': '全部品類',
    '手搖飲': '手搖飲',
    '國民美食': '國民美食',
    '咖啡甜點': '咖啡甜點',
    '餐飲聚餐': '餐飲聚餐',
  };

  static const _offerTypes = <String, String>{
    '': '全部優惠',
    'bogo': '買一送一／買N送N',
    'second_cup': '第二件優惠',
    'percent': '8折以下／票券',
  };

  @override
  void dispose() {
    _search.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  void _updateFilter(VoidCallback fn) {
    setState(() {
      fn();
      _offset = 0;
    });
  }

  void _clearAllFilters() => _updateFilter(() {
        _search.clear();
        _keyword = '';
        _city = '';
        _district = '';
        _category = '';
        _offerType = '';
      });

  String _buildQuery() {
    final params = <String, String>{
      'limit': '20',
      'offset': '$_offset',
    };
    if (_keyword.isNotEmpty) params['keyword'] = _keyword;
    if (_city.isNotEmpty) params['city'] = _city;
    if (_district.isNotEmpty) params['district'] = _district;
    if (_category.isNotEmpty) params['category'] = _category;
    if (_offerType.isNotEmpty) params['offer_type'] = _offerType;
    return Uri(queryParameters: params).query;
  }

  Map<String, String> _mapFoodParams({String? overrideKeyword}) {
    final kw = (overrideKeyword ?? _keyword).trim();
    return <String, String>{
      if (kw.isNotEmpty) 'keyword': kw,
      if (_city.isNotEmpty) 'city': _city,
      if (_district.isNotEmpty) 'district': _district,
      if (_category.isNotEmpty) 'food_category': _category,
      if (_offerType.isNotEmpty) 'offer_type': _offerType,
    };
  }

  void _openMap(BuildContext context, {String? overrideKeyword}) {
    final params = _mapFoodParams(overrideKeyword: overrideKeyword);
    final router = GoRouter.maybeOf(context);
    if (router != null) {
      final uri = Uri(
        path: '/more/map',
        queryParameters: <String, String>{'layer': 'food_discounts', ...params},
      );
      router.push(uri.toString());
      return;
    }
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => DiscoveryMapPage(
          initialLayers: const {'food_discounts'},
          initialFoodParams: params,
        ),
      ),
    );
  }

  void _scrollToTop() {
    if (_scrollController.hasClients) {
      _scrollController.animateTo(
        0,
        duration: const Duration(milliseconds: 240),
        curve: Curves.easeOut,
      );
    }
  }

  int get _locationFilterCount =>
      (_city.isNotEmpty ? 1 : 0) + (_district.isNotEmpty ? 1 : 0);

  Future<void> _openLocationFilterSheet(
    BuildContext context,
    List<String> cities,
    List<String> districts,
  ) async {
    var draftCity = _city;
    var draftDistrict = _district;

    final applied = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (sheetCtx) => StatefulBuilder(
        builder: (sheetCtx, setSheetState) {
          final theme = Theme.of(sheetCtx);
          return DraggableScrollableSheet(
            expand: false,
            initialChildSize: 0.62,
            minChildSize: 0.4,
            maxChildSize: 0.88,
            builder: (_, scrollController) => Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
                  child: Row(
                    children: [
                      const Icon(Icons.location_city_outlined),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          '地區與門市篩選',
                          style: theme.textTheme.titleMedium
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                      ),
                      TextButton(
                        onPressed: () => setSheetState(() {
                          draftCity = '';
                          draftDistrict = '';
                        }),
                        child: const Text('清除'),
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
                      Text('縣市／範圍', style: theme.textTheme.labelLarge),
                      const SizedBox(height: 8),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          ChoiceChip(
                            label: const Text('全部地區'),
                            selected: draftCity.isEmpty,
                            onSelected: (_) => setSheetState(() {
                              draftCity = '';
                              draftDistrict = '';
                            }),
                          ),
                          for (final c in cities)
                            ChoiceChip(
                              label: Text(c),
                              selected: draftCity == c,
                              onSelected: (_) => setSheetState(() {
                                draftCity = c;
                                draftDistrict = '';
                              }),
                            ),
                        ],
                      ),
                      if (districts.isNotEmpty) ...[
                        const SizedBox(height: 16),
                        Text('行政區／範圍', style: theme.textTheme.labelLarge),
                        const SizedBox(height: 6),
                        DropdownButton<String>(
                          isExpanded: true,
                          value: districts.contains(draftDistrict)
                              ? draftDistrict
                              : '',
                          items: [
                            const DropdownMenuItem(
                              value: '',
                              child: Text('全部行政區／範圍'),
                            ),
                            for (final d in districts)
                              DropdownMenuItem(
                                value: d,
                                child: Text(
                                  d.length > 22 ? '${d.substring(0, 22)}…' : d,
                                ),
                              ),
                          ],
                          onChanged: (v) =>
                              setSheetState(() => draftDistrict = v ?? ''),
                        ),
                      ],
                      const SizedBox(height: 16),
                      Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: theme.colorScheme.surfaceContainerHighest
                              .withValues(alpha: 0.45),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Text(
                          '說明：雙北 41 區日常手搖飲與國民美食優惠情報，僅收錄公開來源宣稱買一送一或折幅 ≥ 20% 情報，未逐店核實，實際兌換請以門市現場與原始公告為準。',
                          style: theme.textTheme.bodySmall,
                        ),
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
                      key: const ValueKey('food-filter-apply'),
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
      _updateFilter(() {
        _city = draftCity;
        _district = draftDistrict;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final query = _buildQuery();
    final listing = ref.watch(foodDiscountsListProvider(query));
    final filters =
        ref.watch(foodDiscountsFiltersProvider).asData?.value ?? const {};
    final cities = (filters['cities'] as List? ?? const ['台北市', '新北市', '雙北通用'])
        .map((e) => e.toString())
        .where((e) => e.isNotEmpty)
        .toSet()
        .toList();
    final districts = (filters['districts'] as List? ?? const [])
        .map((e) => e.toString())
        .where((e) => e.isNotEmpty)
        .toSet()
        .toList();

    final width = MediaQuery.sizeOf(context).width;
    final compact = width < 600;
    final theme = Theme.of(context);

    return Scaffold(
      body: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1120),
          child: RefreshIndicator(
            onRefresh: () async {
              ref.invalidate(foodDiscountsFiltersProvider);
              ref.invalidate(foodDiscountsListProvider(query));
              await ref.read(foodDiscountsListProvider(query).future);
            },
            child: ListView(
              controller: _scrollController,
              physics: const AlwaysScrollableScrollPhysics(),
              padding: EdgeInsets.all(compact ? 12 : 16),
              children: [
                LifeFeatureHeader(
                  feature: LifeVisualFeature.foodDiscounts,
                  trailing: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      FilledButton.tonalIcon(
                        key: const ValueKey('food-view-map'),
                        onPressed: () => _openMap(context),
                        icon: const Icon(Icons.map_outlined, size: 18),
                        label: const Text('地圖'),
                      ),
                      const SizedBox(width: 4),
                      IconButton(
                        tooltip: '重新整理',
                        icon: const Icon(Icons.refresh),
                        onPressed: () {
                          ref.invalidate(foodDiscountsFiltersProvider);
                          ref.invalidate(foodDiscountsListProvider(query));
                        },
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                  '雙北 41 區公開來源情報，實際優惠以店家現場與原公告為準。',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        key: const ValueKey('food-discounts-search'),
                        controller: _search,
                        textInputAction: TextInputAction.search,
                        decoration: InputDecoration(
                          hintText: '搜尋店家、手搖飲、雞排、行政區或路段',
                          prefixIcon: const Icon(Icons.search),
                          isDense: true,
                          border: const OutlineInputBorder(),
                          suffixIcon: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              ValueListenableBuilder<TextEditingValue>(
                                valueListenable: _search,
                                builder: (_, val, __) {
                                  if (val.text.isEmpty && _keyword.isEmpty) {
                                    return const SizedBox.shrink();
                                  }
                                  return IconButton(
                                    key: const ValueKey('food-search-clear'),
                                    tooltip: '清除搜尋',
                                    icon: const Icon(Icons.close, size: 18),
                                    onPressed: () {
                                      _search.clear();
                                      if (_keyword.isNotEmpty) {
                                        _updateFilter(() => _keyword = '');
                                      }
                                    },
                                  );
                                },
                              ),
                              IconButton(
                                tooltip: '搜尋',
                                icon: const Icon(Icons.arrow_forward),
                                onPressed: () => _updateFilter(
                                  () => _keyword = _search.text.trim(),
                                ),
                              ),
                            ],
                          ),
                        ),
                        onSubmitted: (value) =>
                            _updateFilter(() => _keyword = value.trim()),
                      ),
                    ),
                    const SizedBox(width: 8),
                    OutlinedButton.icon(
                      key: const ValueKey('food-filter-sheet-button'),
                      onPressed: () =>
                          _openLocationFilterSheet(context, cities, districts),
                      icon: Badge.count(
                        count: _locationFilterCount,
                        isLabelVisible: _locationFilterCount > 0,
                        child: const Icon(Icons.location_on_outlined, size: 18),
                      ),
                      label: const Text('地區'),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (final entry in _categories.entries)
                        Padding(
                          padding: const EdgeInsets.only(right: 7),
                          child: ChoiceChip(
                            key: ValueKey(
                              'food-cat-${entry.key.isEmpty ? "all" : entry.key}',
                            ),
                            label: Text(entry.value),
                            selected: _category == entry.key,
                            onSelected: (_) =>
                                _updateFilter(() => _category = entry.key),
                          ),
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: 8),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (final entry in _offerTypes.entries)
                        Padding(
                          padding: const EdgeInsets.only(right: 7),
                          child: FilterChip(
                            key: ValueKey(
                              'food-type-${entry.key.isEmpty ? "all" : entry.key}',
                            ),
                            label: Text(entry.value),
                            selected: _offerType == entry.key,
                            onSelected: (_) =>
                                _updateFilter(() => _offerType = entry.key),
                          ),
                        ),
                    ],
                  ),
                ),
                if (_keyword.isNotEmpty ||
                    _city.isNotEmpty ||
                    _district.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: [
                        if (_keyword.isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.only(right: 6),
                            child: InputChip(
                              visualDensity: VisualDensity.compact,
                              label: Text('關鍵字：$_keyword'),
                              onDeleted: () => _updateFilter(() {
                                _search.clear();
                                _keyword = '';
                              }),
                            ),
                          ),
                        if (_city.isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.only(right: 6),
                            child: InputChip(
                              visualDensity: VisualDensity.compact,
                              label: Text(_city),
                              onDeleted: () => _updateFilter(() {
                                _city = '';
                                _district = '';
                              }),
                            ),
                          ),
                        if (_district.isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.only(right: 6),
                            child: InputChip(
                              visualDensity: VisualDensity.compact,
                              label: Text(_district),
                              onDeleted: () =>
                                  _updateFilter(() => _district = ''),
                            ),
                          ),
                        TextButton(
                          onPressed: _clearAllFilters,
                          child: const Text('清除全部'),
                        ),
                      ],
                    ),
                  ),
                ],
                const SizedBox(height: 12),
                listing.when(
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
                            child: Text(
                              err.toString().contains('API 403')
                                  ? '此帳號尚未開放美食優惠功能，請檢查管理員的功能設定。'
                                  : '美食優惠資料讀取失敗，請稍後重試。',
                            ),
                          ),
                          TextButton(
                            onPressed: () =>
                                ref.invalidate(foodDiscountsListProvider(query)),
                            child: const Text('重試'),
                          ),
                        ],
                      ),
                    ),
                  ),
                  data: (data) {
                    final items = (data['items'] as List? ?? const [])
                        .whereType<Map<String, dynamic>>()
                        .toList();
                    final total = data['total'] as int? ?? items.length;
                    final hasMore = data['has_more'] == true;
                    if (items.isEmpty) {
                      return Card(
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            vertical: 32,
                            horizontal: 16,
                          ),
                          child: Column(
                            children: [
                              const Icon(Icons.local_dining_outlined, size: 44),
                              const SizedBox(height: 8),
                              const Text('目前沒有符合篩選條件的當期美食優惠'),
                              const SizedBox(height: 8),
                              TextButton(
                                onPressed: _clearAllFilters,
                                child: const Text('清除篩選條件'),
                              ),
                            ],
                          ),
                        ),
                      );
                    }

                    final currentPage = (_offset ~/ 20) + 1;
                    final startIdx = _offset + 1;
                    final endIdx = _offset + items.length;

                    Widget cardFor(Map<String, dynamic> item) {
                      final merchant = item['merchant']?.toString();
                      return _FoodDiscountCard(
                        item: item,
                        onOpenMap: merchant != null && merchant.isNotEmpty
                            ? () => _openMap(context, overrideKeyword: merchant)
                            : null,
                      );
                    }

                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Padding(
                          padding: const EdgeInsets.only(bottom: 8, left: 4),
                          child: Text(
                            '第 $currentPage 頁 · 顯示 $startIdx–$endIdx / 共 $total 筆當期優惠情報',
                            style: theme.textTheme.bodySmall,
                          ),
                        ),
                        LayoutBuilder(
                          builder: (context, constraints) {
                            if (constraints.maxWidth < 840) {
                              return Column(
                                children: [
                                  for (final item in items) cardFor(item),
                                ],
                              );
                            }
                            return Column(
                              children: [
                                for (var i = 0; i < items.length; i += 2)
                                  Row(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Expanded(child: cardFor(items[i])),
                                      const SizedBox(width: 12),
                                      Expanded(
                                        child: i + 1 < items.length
                                            ? cardFor(items[i + 1])
                                            : const SizedBox.shrink(),
                                      ),
                                    ],
                                  ),
                              ],
                            );
                          },
                        ),
                        const SizedBox(height: 12),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            if (_offset > 0)
                              OutlinedButton.icon(
                                onPressed: () {
                                  setState(
                                    () => _offset = (_offset - 20).clamp(0, 10000),
                                  );
                                  _scrollToTop();
                                },
                                icon: const Icon(Icons.chevron_left),
                                label: const Text('上一頁'),
                              ),
                            if (_offset > 0 && hasMore)
                              const SizedBox(width: 12),
                            if (hasMore)
                              FilledButton.tonalIcon(
                                onPressed: () {
                                  setState(() => _offset += items.length);
                                  _scrollToTop();
                                },
                                icon: const Icon(Icons.chevron_right),
                                label: const Text('下一頁'),
                              ),
                          ],
                        ),
                      ],
                    );
                  },
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _FoodDiscountCard extends ConsumerWidget {
  const _FoodDiscountCard({
    required this.item,
    this.onOpenMap,
  });

  final Map<String, dynamic> item;
  final VoidCallback? onOpenMap;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final merchant = item['merchant']?.toString() ?? '未命名店家';
    final category = item['category']?.toString() ?? '餐飲優惠';
    final summary = item['offer_summary']?.toString() ?? '';
    final offerType = item['offer_type']?.toString() ?? '';
    final discount = item['nominal_discount']?.toString() ?? '';
    final district = item['district']?.toString() ?? '雙北門市未指定';
    final address = item['address']?.toString() ?? '';
    final period = item['period_text']?.toString() ?? '';
    final endsOn = item['offer_ends_on']?.toString() ?? '';
    final claimDeadline = item['claim_deadline_on']?.toString() ?? '';
    final notes = item['notes']?.toString() ?? '';
    final disclosure =
        item['disclosure']?.toString() ?? '公開來源宣稱，未逐項核實，不保證到店可使用';
    final sourceUrl = validActivityUrl(item['source_url']?.toString());
    final mapQuery = [
      merchant,
      if (district.isNotEmpty && district != '雙北門市未指定' && district != '雙北通用')
        district,
      if (address.isNotEmpty) address,
    ].join(' ').trim();
    final googleMapsUrl = mapQuery.isEmpty
        ? null
        : 'https://www.google.com/maps/search/?api=1&query=${Uri.encodeQueryComponent(mapQuery)}';

    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Text(
                      merchant,
                      style: theme.textTheme.titleMedium
                          ?.copyWith(fontWeight: FontWeight.w700),
                    ),
                  ),
                  if (discount.isNotEmpty)
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 8,
                        vertical: 4,
                      ),
                      decoration: BoxDecoration(
                        color: theme.colorScheme.tertiaryContainer
                            .withValues(alpha: 0.8),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Text(
                        discount,
                        style: theme.textTheme.labelMedium?.copyWith(
                          fontWeight: FontWeight.w700,
                          color: theme.colorScheme.onTertiaryContainer,
                        ),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  Chip(
                    label: Text(category),
                    visualDensity: VisualDensity.compact,
                  ),
                  if (offerType.isNotEmpty)
                    Chip(
                      label: Text(offerType),
                      visualDensity: VisualDensity.compact,
                      backgroundColor:
                          theme.colorScheme.primaryContainer.withValues(alpha: 0.45),
                    ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                summary,
                style: theme.textTheme.bodyLarge
                    ?.copyWith(fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 6),
              Text('地區／門市：$district${address.isEmpty ? "" : " · $address"}'),
              if (period.isNotEmpty ||
                  endsOn.isNotEmpty ||
                  claimDeadline.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  [
                    if (period.isNotEmpty) '期間：$period',
                    if (endsOn.isNotEmpty) '截止日：$endsOn',
                    if (claimDeadline.isNotEmpty) '領券截止：$claimDeadline',
                  ].join(' ｜ '),
                  style: theme.textTheme.bodySmall,
                ),
              ],
              if (notes.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  '限制與說明：$notes',
                  style: theme.textTheme.bodySmall,
                ),
              ],
              const SizedBox(height: 4),
              Text(
                disclosure,
                style: theme.textTheme.labelSmall,
              ),
              const SizedBox(height: 10),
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
                  if (onOpenMap != null)
                    OutlinedButton.icon(
                      icon: const Icon(Icons.map_outlined, size: 17),
                      label: const Text('地圖查看'),
                      onPressed: onOpenMap,
                    ),
                  if (googleMapsUrl != null)
                    OutlinedButton.icon(
                      icon: const Icon(Icons.directions_outlined, size: 17),
                      label: const Text('Google 導航'),
                      onPressed: () => ref
                          .read(browserNavigationProvider)
                          .openExternal(googleMapsUrl),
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
          ),
        ),
      ),
    );
  }
}
