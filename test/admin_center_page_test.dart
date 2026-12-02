import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:life_assistant/web/admin_center_page.dart';
import 'package:life_assistant/web/platform_api.dart';

class _Api extends PlatformApi {
  String status = 'beta';
  String audience = 'owner';
  int revision = 0;
  final writes = <Map<String, dynamic>>[];

  @override
  Future<Map<String, dynamic>> get(String path) async {
    if (path != '/admin/feature-rollouts') throw StateError('Not needed for this test');
    return {'features': [{'key': 'opportunities', 'title': '限時機會',
      'status': status, 'audience': audience, 'revision': revision}]};
  }

  @override
  Future<Map<String, dynamic>> put(String path, Map<String, dynamic> body) async {
    expect(path, '/admin/feature-rollouts');
    expect(body['expected_revision'], revision);
    writes.add(body);
    status = body['status'] as String;
    audience = body['audience'] as String;
    revision++;
    return {'revision': revision};
  }
}

void main() {
  test('restricted features never promise public access', () {
    expect(rolloutStatusText({'status': 'enabled', 'audience': 'all',
      'public_capable': false}), '已啟用 · 僅管理員');
  });

  testWidgets('admin can open a beta activity to all and restore owner access', (tester) async {
    final api = _Api();
    await tester.pumpWidget(ProviderScope(overrides: [
      platformApiProvider.overrideWithValue(api),
    ], child: const MaterialApp(home: AdminCenterPage())));
    await tester.pumpAndSettle();
    expect(api.writes, isEmpty);
    for (final choice in ['開放給所有使用者', '開放給管理員', '測試（管理員）']) {
      await tester.tap(find.byTooltip('調整開放狀態'));
      await tester.pumpAndSettle();
      await tester.tap(find.text(choice));
      await tester.pumpAndSettle();
    }
    expect(api.writes.map((b) => [b['status'], b['audience']]).toList(),
      [['enabled', 'all'], ['enabled', 'owner'], ['beta', 'owner']]);
    expect(find.text('測試中 · 僅管理員'), findsOneWidget);
  });

  testWidgets('admin can view daily batch reports, blocked sources, suggestions and edit full prompt', (tester) async {
    final batchApi = _BatchAdminApi();
    await tester.pumpWidget(ProviderScope(overrides: [
      platformApiProvider.overrideWithValue(batchApi),
    ], child: const MaterialApp(home: AdminCenterPage())));
    await tester.pumpAndSettle();

    // 切換到「批次報告」Tab
    await tester.tap(find.text('批次報告'));
    await tester.pumpAndSettle();

    expect(find.text('GCP 每日批次報告（美食 / 活動）'), findsOneWidget);
    expect(find.textContaining('新增 5 筆'), findsOneWidget);
    expect(find.textContaining('阻擋 1 個來源'), findsOneWidget);
    expect(find.text('有新 AI 指令建議'), findsOneWidget);

    await tester.tap(find.text('2026-12-02 · 雙北 41 區美食優惠探索'));
    await tester.pumpAndSettle();
    expect(find.textContaining('檢查 2 站 · 成功 1 站'), findsOneWidget);
    expect(find.text('JSON: 1 站'), findsOneWidget);
    expect(find.text('blocked.gov.tw (403)'), findsOneWidget);
    expect(find.text('改採官方粉專來源作為替代'), findsOneWidget);

    // 切換到「AI 指令」Tab
    await tester.tap(find.text('AI 指令'));
    await tester.pumpAndSettle();

    expect(find.textContaining('可用 Gemini API 模型清單'), findsOneWidget);
    expect(find.text('gemini-3.8-flash-lite [Lite]'), findsOneWidget);

    await tester.tap(find.byType(DropdownButtonFormField<String>).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('gemini-3.8-flash-lite [Lite]').last);
    await tester.pumpAndSettle();
    expect(batchApi.savedModels['food_discounts'], 'gemini-3.8-flash-lite');

    await tester.tap(find.text('編輯指令').first);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '更新後的完整 AI 執行指令內容，涵蓋雙北 41 區與阻擋避讓規則。');
    await tester.tap(find.text('儲存更新'));
    await tester.pumpAndSettle();

    expect(batchApi.savedPrompts['food_discounts'], '更新後的完整 AI 執行指令內容，涵蓋雙北 41 區與阻擋避讓規則。');
  });
}

class _BatchAdminApi extends PlatformApi {
  final Map<String, String> savedPrompts = {
    'food_discounts': '原始完整美食探索 AI 指令內容，長度超過二十個字元。',
  };
  final Map<String, String?> savedModels = {
    'food_discounts': null,
  };

  @override
  Future<Map<String, dynamic>> get(String path) async {
    if (path == '/admin/feature-rollouts') {
      return {'features': []};
    }
    if (path == '/free-events/curated/status') {
      return {'items': 12, 'last_updated_at': '2026-12-02T04:00:00+08:00'};
    }
    if (path.startsWith('/admin/batch-reports')) {
      return {
        'count': 1,
        'items': [
          {
            'id': 'r1',
            'batch_type': 'food_discounts',
            'title': '雙北 41 區美食優惠探索',
            'run_date': '2026-12-02',
            'status': 'PARTIAL',
            'new_items_count': 5,
            'updated_items_count': 2,
            'expired_items_count': 1,
            'blocked_count': 1,
            'blocked_sources': [
              {
                'domain': 'blocked.gov.tw',
                'url': 'https://blocked.gov.tw/promo',
                'status_code': 403,
                'reason': 'HTTP_403_FORBIDDEN_AFTER_PROXY',
                'route_used': 'TW_PROXY',
              }
            ],
            'has_prompt_suggestion': true,
            'suggested_prompt_changes': [
              {
                'title': '排除 blocked.gov.tw',
                'reason': 'Proxy 仍回 403',
                'suggested_instruction': '改採官方粉專來源作為替代',
              }
            ],
            'ai_prompt_version': 'default-v1',
            'ai_prompt_full': savedPrompts['food_discounts'],
            'summary': '本次新增 5 筆，1 個來源被阻擋',
            'details': {
              'sources_checked': 2,
              'sources_succeeded': 1,
              'format_stats': {'json': 1},
              'source_results': [
                {
                  'name': '文化部開放資料',
                  'url': 'https://cloud.culture.tw/events.json',
                  'format': 'json',
                  'route_used': 'TW_PROXY',
                  'status': 'OK',
                  'records_extracted': 12,
                  'error': '',
                }
              ],
            },
          }
        ],
      };
    }
    if (path == '/admin/batch-prompts') {
      return {
        'auto_recommended_model': 'gemini-4-hydrogen',
        'models_source': 'live',
        'available_models': [
          {'id': 'gemini-4-hydrogen', 'display_name': 'Gemini 4 Hydrogen', 'is_lite': false, 'is_auto_recommended': true},
          {'id': 'gemini-3.8-flash-lite', 'display_name': 'Gemini 3.8 Flash-Lite', 'is_lite': true, 'is_auto_recommended': false},
        ],
        'items': [
          {
            'batch_type': 'food_discounts',
            'title': '雙北 41 區美食優惠探索',
            'version': 'default-v1',
            'system_prompt': savedPrompts['food_discounts'],
            'ai_model': savedModels['food_discounts'],
            'is_custom': false,
          }
        ],
      };
    }
    throw StateError('Unexpected path: $path');
  }

  @override
  Future<Map<String, dynamic>> put(String path, Map<String, dynamic> body) async {
    expect(path, '/admin/batch-prompts/food_discounts');
    if (body.containsKey('system_prompt') && body['system_prompt'] != null) {
      savedPrompts['food_discounts'] = body['system_prompt'] as String;
    }
    if (body.containsKey('ai_model')) {
      savedModels['food_discounts'] = body['ai_model'] as String?;
    }
    return {
      'batch_type': 'food_discounts',
      'version': 'custom-v1',
      'system_prompt': savedPrompts['food_discounts'],
      'ai_model': savedModels['food_discounts'],
    };
  }
}
