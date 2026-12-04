import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:life_assistant/web/browser_navigation.dart';
import 'package:life_assistant/web/curated_events_page.dart';
import 'package:life_assistant/web/food_discounts_page.dart';
import 'package:life_assistant/web/platform_api.dart';
import 'package:life_assistant/web/session_identity.dart';

class _FakeBrowserNav implements BrowserNavigation {
  final openedUrls = <String>[];

  @override
  void navigate(String url) => openedUrls.add(url);

  @override
  void openExternal(String url) => openedUrls.add(url);
}

class _FakeMapApi extends PlatformApi {
  _FakeMapApi({this.configured = true});

  final bool configured;
  final reads = <String>[];

  @override
  Future<Map<String, dynamic>> get(String path) async {
    reads.add(path);
    if (path == '/ui/features') {
      return {
        'features': [
          {'key': 'explore', 'available': true},
          {'key': 'food_discounts', 'available': true},
        ],
      };
    }
    if (path == '/free-events/curated/filters') {
      return {'cities': ['臺南市'], 'categories': ['藝文展演']};
    }
    if (path.startsWith('/free-events/curated?')) {
      return {'items': <Map<String, dynamic>>[], 'has_more': false};
    }
    if (path == '/food-discounts/filters') {
      return {
        'cities': ['台北市', '新北市', '雙北通用'],
        'districts': ['大安區'],
        'categories': ['手搖飲'],
      };
    }
    if (path.startsWith('/food-discounts?')) {
      return {'items': <Map<String, dynamic>>[], 'total': 0, 'has_more': false};
    }
    if (path == '/map/config') {
      return {
        'configured': configured,
        'provider': 'google_maps',
        'browser_api_key': configured ? 'test-browser-key' : '',
        'map_id': '',
        'geocoding_configured': true,
        'default_center': {'lat': 23.75, 'lng': 120.95},
        'default_zoom': 8,
        'available_layers': ['activities', 'food_discounts'],
      };
    }
    if (path.startsWith('/map/items?')) {
      final uri = Uri.parse(path);
      final layers = uri.queryParameters['layers'] ?? '';
      final points = <Map<String, dynamic>>[];
      if (layers.contains('activities')) {
        points.add({
          'point_id': 'pt-tainan',
          'lat': 22.9918,
          'lng': 120.2044,
          'geo_precision': 'exact_address',
          'is_approximate': false,
          'venue_label': '國立臺灣文學館',
          'city': '臺南市',
          'district': '中西區',
          'layers': ['activities'],
          'has_priority': true,
          'count': 1,
          'items': [
            {
              'layer': 'activities',
              'id': 'act-1',
              'title': '2026故事聯合國親子活動',
              'city': '臺南市',
              'district': '中西區',
              'venue': '國立臺灣文學館 B1（臺南市中西區中正路1號）',
              'organizer': '國立臺灣文學館',
              'starts_on': '2026-12-12',
              'ends_on': '2026-12-13',
              'start_at_tpe': '2026-12-12T10:30:00+08:00',
              'end_at_tpe': '2026-12-13T17:00:00+08:00',
              'official_url': 'https://event.culture.tw/NMTL/1',
              'registration_url': 'https://event.culture.tw/NMTL/1/register',
              'source_url': 'https://event.culture.tw/NMTL/1',
              'google_maps_url': 'https://www.google.com/maps/search/?api=1&query=22.991800,120.204400',
              'fee_kind': 'free',
              'has_priority': true,
              'verification_status': 'verified',
              'is_multi_venue': false,
              'group_items': const [],
            },
          ],
        });
      }
      if (layers.contains('food_discounts')) {
        points.add({
          'point_id': 'pt-daan-food',
          'lat': 25.0431,
          'lng': 121.5437,
          'geo_precision': 'exact_address',
          'is_approximate': false,
          'venue_label': '大安茶飲旗艦店',
          'city': '臺北市',
          'district': '大安區',
          'layers': ['food_discounts'],
          'has_priority': false,
          'count': 1,
          'items': [
            {
              'layer': 'food_discounts',
              'id': 'food-1',
              'title': '大安茶飲旗艦店',
              'merchant': '大安茶飲旗艦店',
              'offer_summary': '純茶買一送一',
              'offer_type': '買一送一',
              'nominal_discount': '50%',
              'category': '手搖飲',
              'city': '臺北市',
              'district': '大安區',
              'address': '台北市大安區復興南路一段100號',
              'period_text': '2026/12/01 - 2026/12/31',
              'offer_ends_on': '2026-12-31',
              'source_url': 'https://example.org/food/1',
              'google_maps_url': 'https://www.google.com/maps/search/?api=1&query=25.043100,121.543700',
              'disclosure': '公開來源宣稱，未逐項核實，不保證到店可使用',
            },
          ],
        });
      }
      return {
        'points': points,
        'unmapped': [
          {
            'layer': 'activities',
            'id': 'act-online',
            'title': '線上藝文講座',
            'city': '全臺／線上',
            'venue': '線上直播',
            'start_at_tpe': '2026-12-20T14:00:00+08:00',
            'official_url': 'https://example.org/online',
            'source_url': 'https://example.org/online',
          },
        ],
        'summary': {
          'points_count': points.length,
          'mapped_items_count': points.length,
          'unmapped_count': 1,
          'exact_items_count': points.length,
          'approximate_items_count': 0,
        },
      };
    }
    throw StateError('Unexpected API GET: $path');
  }
}

void main() {
  testWidgets('CuratedEventsPage switches to map, inspects pin, and opens links without star glyphs',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final api = _FakeMapApi(configured: true);
    final nav = _FakeBrowserNav();
    await tester.pumpWidget(ProviderScope(
      overrides: [
        platformApiProvider.overrideWithValue(api),
        browserNavigationProvider.overrideWithValue(nav),
        sessionIdentityProvider.overrideWithValue('map@tests.local'),
      ],
      child: const MaterialApp(home: CuratedEventsPage()),
    ));
    await tester.pumpAndSettle();

    // Default remains list mode so existing list flows stay untouched.
    expect(api.reads.any((p) => p.startsWith('/map/')), isFalse);

    await tester.tap(find.byKey(const ValueKey('activity-view-map')));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('map-stub-canvas')), findsOneWidget);
    expect(find.byKey(const ValueKey('map-stub-point-pt-tainan')), findsOneWidget);
    expect(find.text('2026故事聯合國親子活動'), findsOneWidget);
    expect(find.textContaining('2026/12/12 10:30'), findsOneWidget);
    expect(find.text('活動官網'), findsOneWidget);
    expect(find.text('前往報名'), findsOneWidget);
    expect(find.text('Google 導航'), findsOneWidget);
    expect(find.textContaining('★'), findsNothing);

    await tester.ensureVisible(find.text('活動官網'));
    await tester.tap(find.text('活動官網'));
    await tester.pumpAndSettle();
    expect(nav.openedUrls, contains('https://event.culture.tw/NMTL/1'));

    await tester.ensureVisible(find.byKey(const ValueKey('map-unmapped-button')));
    await tester.tap(find.byKey(const ValueKey('map-unmapped-button')));
    await tester.pumpAndSettle();
    expect(find.text('線上藝文講座'), findsOneWidget);
    await tester.tap(find.text('關閉'));
    await tester.pumpAndSettle();
  });

  testWidgets('FoodDiscountsPage toggles map and overlays activities layer',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final api = _FakeMapApi(configured: true);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        platformApiProvider.overrideWithValue(api),
        sessionIdentityProvider.overrideWithValue('foodmap@tests.local'),
      ],
      child: const MaterialApp(home: FoodDiscountsPage()),
    ));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('food-view-map')));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('map-stub-point-pt-daan-food')), findsOneWidget);
    expect(find.text('純茶買一送一'), findsOneWidget);

    await tester.ensureVisible(find.byKey(const ValueKey('map-layer-activities')));
    await tester.tap(find.byKey(const ValueKey('map-layer-activities')));
    await tester.pumpAndSettle();

    expect(
      api.reads.any((p) =>
          p.startsWith('/map/items?') &&
          Uri.parse(p).queryParameters['layers'] == 'activities,food_discounts'),
      isTrue,
    );
    expect(find.byKey(const ValueKey('map-stub-point-pt-tainan')), findsOneWidget);
    expect(find.byKey(const ValueKey('map-stub-point-pt-daan-food')), findsOneWidget);
  });

  testWidgets('Map degrades gracefully when Google Maps browser key is unconfigured',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(420, 1100));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final api = _FakeMapApi(configured: false);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        platformApiProvider.overrideWithValue(api),
        sessionIdentityProvider.overrideWithValue('fallback@tests.local'),
      ],
      child: const MaterialApp(
        home: CuratedEventsPage(initialViewMode: 'map'),
      ),
    ));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('map-fallback-banner')), findsOneWidget);
    expect(find.byKey(const ValueKey('map-stub-canvas')), findsNothing);
    expect(find.text('2026故事聯合國親子活動'), findsOneWidget);
    expect(find.text('Google 導航'), findsOneWidget);
  });
}
