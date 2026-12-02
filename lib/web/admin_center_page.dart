import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'platform_api.dart';

final _adminRollouts = FutureProvider<Map<String, dynamic>>(
  (ref) => ref.read(platformApiProvider).get('/admin/feature-rollouts'),
);
final _activityStatus = FutureProvider<Map<String, dynamic>>(
  (ref) => ref.read(platformApiProvider).get('/free-events/curated/status'),
);
final _batchReportsProvider =
    FutureProvider.family<Map<String, dynamic>, String?>((ref, batchType) {
  final query = batchType == null
      ? '/admin/batch-reports?limit=30'
      : '/admin/batch-reports?batch_type=$batchType&limit=30';
  return ref.read(platformApiProvider).get(query);
});
final _batchPromptsProvider = FutureProvider<Map<String, dynamic>>(
  (ref) => ref.read(platformApiProvider).get('/admin/batch-prompts'),
);

String rolloutStatusText(Map<String, dynamic> feature) {
  final status = switch (feature['status']) {
    'enabled' => '已啟用',
    'beta' => '測試中',
    'hidden' => '已隱藏',
    'maintenance' => '維護中',
    _ => '狀態未確認',
  };
  final audience = feature['public_capable'] == false || feature['audience'] == 'owner'
      ? '僅管理員'
      : '所有使用者';
  return '$status · $audience';
}

class AdminCenterPage extends ConsumerWidget {
  const AdminCenterPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final rollouts = ref.watch(_adminRollouts);
    return DefaultTabController(
      length: 3,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('管理中心'),
          bottom: const TabBar(
            tabs: [
              Tab(icon: Icon(Icons.tune), text: '功能開放'),
              Tab(icon: Icon(Icons.assessment_outlined), text: '批次報告'),
              Tab(icon: Icon(Icons.smart_toy_outlined), text: 'AI 指令'),
            ],
          ),
        ),
        body: TabBarView(
          children: [
            // 分頁 1：功能開放與活動池統計
            rollouts.when(
              loading: () => const Center(child: CircularProgressIndicator()),
              error: (_, __) => const Center(child: Text('管理員授權不足或設定讀取失敗')),
              data: (data) => ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Text('功能開放', style: Theme.of(context).textTheme.headlineSmall),
                  const Text('調整各功能的使用範圍；未開放的功能不會出現在一般使用者畫面。'),
                  // Retired curated/events is a compatibility key, not a
                  // public feature users can reach through current navigation.
                  for (final dynamic feature in (data['features'] as List))
                    if (feature['key'] != 'events')
                      ListTile(
                        title: Text(feature['title'].toString()),
                        subtitle: Text(
                          rolloutStatusText(Map<String, dynamic>.from(feature as Map)),
                        ),
                        trailing: PopupMenuButton<String>(
                          tooltip: '調整開放狀態',
                          onSelected: (selection) async {
                            final parts = selection.split('/');
                            final status = parts.first;
                            final audience =
                                parts.length == 2 ? parts.last : feature['audience'];
                            try {
                              await ref.read(platformApiProvider).put('/admin/feature-rollouts', {
                                'key': feature['key'],
                                'status': status,
                                'audience': audience,
                                'expected_revision': feature['revision'],
                              });
                              ref.invalidate(_adminRollouts);
                              ref.invalidate(effectiveFeaturesProvider);
                            } catch (_) {
                              if (context.mounted) {
                                ScaffoldMessenger.of(context).showSnackBar(
                                  const SnackBar(content: Text('修改失敗：權限、發版門檻或版本衝突')),
                                );
                              }
                            }
                          },
                          itemBuilder: (_) => <String, String>{
                            if (feature['public_capable'] != false)
                              'enabled/all': '開放給所有使用者',
                            'enabled/owner': '開放給管理員',
                            'beta/owner': '測試（管理員）',
                            'hidden': '隱藏',
                            'maintenance': '維護中',
                          }
                              .entries
                              .map(
                                (entry) =>
                                    PopupMenuItem(value: entry.key, child: Text(entry.value)),
                              )
                              .toList(),
                        ),
                      ),
                  const Divider(),
                  Text('活動精選池：統計', style: Theme.of(context).textTheme.titleMedium),
                  const _ActivityAdmin(),
                ],
              ),
            ),
            // 分頁 2：GCP 每日批次報告（含指定官網抓取與檔案下載解析狀況）
            ListView(
              padding: const EdgeInsets.all(16),
              children: const [_BatchReportsSection()],
            ),
            // 分頁 3：完整 AI 執行指令檢視與線上調整
            ListView(
              padding: const EdgeInsets.all(16),
              children: const [_BatchPromptsSection()],
            ),
          ],
        ),
      ),
    );
  }
}

class _ActivityAdmin extends ConsumerWidget {
  const _ActivityAdmin();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ref.watch(_activityStatus).when(
      loading: () => const LinearProgressIndicator(),
      error: (_, __) => const Text('活動狀態無法讀取'),
      data: (state) => Text('已收錄活動：${state['items']} · 最新更新：${state['last_updated_at'] ?? '未知'}'),
    );
  }
}

class _BatchReportsSection extends ConsumerStatefulWidget {
  const _BatchReportsSection();

  @override
  ConsumerState<_BatchReportsSection> createState() => _BatchReportsSectionState();
}

class _BatchReportsSectionState extends ConsumerState<_BatchReportsSection> {
  String? _selectedType;

  @override
  Widget build(BuildContext context) {
    final reportsAsync = ref.watch(_batchReportsProvider(_selectedType));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                'GCP 每日批次報告（美食 / 活動）',
                style: Theme.of(context).textTheme.titleLarge,
              ),
            ),
            IconButton(
              tooltip: '重新整理批次報告',
              icon: const Icon(Icons.refresh),
              onPressed: () => ref.invalidate(_batchReportsProvider(_selectedType)),
            ),
          ],
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          children: [
            ChoiceChip(
              label: const Text('全部'),
              selected: _selectedType == null,
              onSelected: (_) => setState(() => _selectedType = null),
            ),
            ChoiceChip(
              label: const Text('美食優惠'),
              selected: _selectedType == 'food_discounts',
              onSelected: (_) => setState(() => _selectedType = 'food_discounts'),
            ),
            ChoiceChip(
              label: const Text('台灣活動'),
              selected: _selectedType == 'tw_events',
              onSelected: (_) => setState(() => _selectedType = 'tw_events'),
            ),
          ],
        ),
        const SizedBox(height: 12),
        reportsAsync.when(
          loading: () => const LinearProgressIndicator(),
          error: (_, __) => const Text('每日批次報告讀取失敗或尚未啟用'),
          data: (payload) {
            final items = (payload['items'] as List? ?? const [])
                .map((e) => Map<String, dynamic>.from(e as Map))
                .toList();
            if (items.isEmpty) {
              return const Text('目前尚無 GCP 批次執行報告紀錄。');
            }
            return Column(
              children: [
                for (final report in items) _BatchReportCard(report: report),
              ],
            );
          },
        ),
      ],
    );
  }
}

class _BatchReportCard extends StatelessWidget {
  const _BatchReportCard({required this.report});
  final Map<String, dynamic> report;

  Color _statusColor(String status) => switch (status) {
        'PASS' => Colors.green,
        'PARTIAL' => Colors.orange,
        _ => Colors.red,
      };

  Future<void> _copyText(BuildContext context, String label, String text) async {
    await Clipboard.setData(ClipboardData(text: text));
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('已複製$label')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final status = (report['status'] ?? 'UNKNOWN').toString();
    final runDate = (report['run_date'] ?? '').toString();
    final title = (report['title'] ?? report['batch_type'] ?? '').toString();
    final newCount = report['new_items_count'] ?? 0;
    final updatedCount = report['updated_items_count'] ?? 0;
    final expiredCount = report['expired_items_count'] ?? 0;
    final blockedCount = report['blocked_count'] ?? 0;
    final hasSuggestion = report['has_prompt_suggestion'] == true;
    final blockedSources = (report['blocked_sources'] as List? ?? const [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    final suggestions = (report['suggested_prompt_changes'] as List? ?? const [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    final fullPrompt = (report['ai_prompt_full'] ?? '').toString();
    final details = report['details'] is Map
        ? Map<String, dynamic>.from(report['details'] as Map)
        : <String, dynamic>{};
    final sourceResults = (details['source_results'] as List? ?? const [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    final formatStats = details['format_stats'] is Map
        ? Map<String, dynamic>.from(details['format_stats'] as Map)
        : <String, dynamic>{};

    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: ExpansionTile(
        title: Row(
          children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
              decoration: BoxDecoration(
                color: _statusColor(status).withValues(alpha: 0.15),
                borderRadius: BorderRadius.circular(4),
              ),
              child: Text(
                status,
                style: TextStyle(
                  color: _statusColor(status),
                  fontWeight: FontWeight.bold,
                  fontSize: 12,
                ),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(child: Text('$runDate · $title')),
            if (hasSuggestion)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: Colors.amber.withValues(alpha: 0.25),
                  borderRadius: BorderRadius.circular(4),
                ),
                child: const Text(
                  '有新 AI 指令建議',
                  style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
                ),
              ),
          ],
        ),
        subtitle: Padding(
          padding: const EdgeInsets.only(top: 4),
          child: Text(
            '新增 $newCount 筆 · 更新 $updatedCount 筆 · 到期 $expiredCount 筆 · 阻擋 $blockedCount 個來源',
          ),
        ),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        children: [
          Align(
            alignment: Alignment.centerLeft,
            child: Text((report['summary'] ?? '').toString()),
          ),
          if (sourceResults.isNotEmpty || formatStats.isNotEmpty) ...[
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerLeft,
              child: Text(
                '指定官網抓取與檔案下載解析狀況'
                '（檢查 ${details['sources_checked'] ?? sourceResults.length} 站 · '
                '成功 ${details['sources_succeeded'] ?? 0} 站）',
                style: Theme.of(context).textTheme.titleSmall,
              ),
            ),
            if (formatStats.isNotEmpty) ...[
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 4,
                children: [
                  for (final entry in formatStats.entries)
                    Chip(
                      visualDensity: VisualDensity.compact,
                      label: Text('${entry.key.toUpperCase()}: ${entry.value} 站'),
                    ),
                ],
              ),
            ],
            if (sourceResults.isNotEmpty)
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                title: Text('展開逐站抓取與解析明細（${sourceResults.length} 站）'),
                children: [
                  for (final sr in sourceResults)
                    ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(
                        sr['status'] == 'OK' ? Icons.check_circle : Icons.error_outline,
                        color: sr['status'] == 'OK' ? Colors.green : Colors.orange,
                        size: 18,
                      ),
                      title: Text(
                        '${sr['name'] ?? sr['url']} · ${sr['format'] ?? 'auto'} · ${sr['status']}',
                      ),
                      subtitle: Text(
                        '路由：${sr['route_used'] ?? 'DIRECT'} · '
                        '解析筆數：${sr['records_extracted'] ?? 0}'
                        '${(sr['error'] ?? '').toString().isNotEmpty ? ' · 錯誤：${sr['error']}' : ''}\n'
                        '${sr['url'] ?? ''}',
                      ),
                    ),
                ],
              ),
          ],
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerLeft,
            child: Text(
              '被阻擋來源（$blockedCount）',
              style: Theme.of(context).textTheme.titleSmall,
            ),
          ),
          const SizedBox(height: 4),
          if (blockedSources.isEmpty)
            const Align(
              alignment: Alignment.centerLeft,
              child: Text('無被阻擋來源。'),
            )
          else
            for (final b in blockedSources)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.block, color: Colors.red, size: 18),
                title: Text('${b['domain'] ?? '未知網域'} (${b['status_code'] ?? '連線錯誤'})'),
                subtitle: Text(
                  '原因：${b['reason'] ?? '未知'} · 路由：${b['route_used'] ?? '未知'}\n${b['url'] ?? ''}',
                ),
              ),
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerLeft,
            child: Text(
              '新建議的 AI 執行指令（${suggestions.length}）',
              style: Theme.of(context).textTheme.titleSmall,
            ),
          ),
          const SizedBox(height: 4),
          if (suggestions.isEmpty)
            const Align(
              alignment: Alignment.centerLeft,
              child: Text('本次執行無須調整 AI 執行指令。'),
            )
          else
            for (final s in suggestions)
              Card(
                color: Theme.of(context).colorScheme.surfaceContainerHighest,
                margin: const EdgeInsets.only(bottom: 8),
                child: Padding(
                  padding: const EdgeInsets.all(10),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              (s['title'] ?? '指令修正建議').toString(),
                              style: const TextStyle(fontWeight: FontWeight.bold),
                            ),
                          ),
                          TextButton.icon(
                            icon: const Icon(Icons.copy, size: 16),
                            label: const Text('複製建議'),
                            onPressed: () => _copyText(
                              context,
                              '建議指令',
                              (s['suggested_instruction'] ?? '').toString(),
                            ),
                          ),
                        ],
                      ),
                      Text('原因：${s['reason'] ?? ''}'),
                      const SizedBox(height: 4),
                      SelectableText((s['suggested_instruction'] ?? '').toString()),
                    ],
                  ),
                ),
              ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: Text(
                  '本次執行完整 AI 指令（版本：${report['ai_prompt_version'] ?? ''}）',
                  style: Theme.of(context).textTheme.titleSmall,
                ),
              ),
              TextButton.icon(
                icon: const Icon(Icons.copy, size: 16),
                label: const Text('複製完整指令'),
                onPressed: () => _copyText(context, '完整 AI 指令', fullPrompt),
              ),
            ],
          ),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              border: Border.all(color: Theme.of(context).dividerColor),
              borderRadius: BorderRadius.circular(6),
            ),
            child: SelectableText(
              fullPrompt,
              style: const TextStyle(fontSize: 12, fontFamily: 'monospace'),
            ),
          ),
        ],
      ),
    );
  }
}

class _BatchPromptsSection extends ConsumerWidget {
  const _BatchPromptsSection();

  Future<void> _openEditor(
    BuildContext context,
    WidgetRef ref,
    Map<String, dynamic> promptItem,
  ) async {
    final batchType = (promptItem['batch_type'] ?? '').toString();
    final title = (promptItem['title'] ?? batchType).toString();
    final initialText = (promptItem['system_prompt'] ?? '').toString();
    final saved = await showDialog<bool>(
      context: context,
      builder: (_) => _PromptEditorDialog(
        title: title,
        initialText: initialText,
        onSave: (newText) async {
          await ref.read(platformApiProvider).put('/admin/batch-prompts/$batchType', {
            'system_prompt': newText,
          });
        },
      ),
    );
    if (saved == true) {
      ref.invalidate(_batchPromptsProvider);
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('已更新 AI 執行指令')),
        );
      }
    }
  }

  Future<void> _updateModel(
    BuildContext context,
    WidgetRef ref,
    String batchType,
    String? selectedModel,
  ) async {
    await ref.read(platformApiProvider).put('/admin/batch-prompts/$batchType', {
      'ai_model': (selectedModel == null || selectedModel.isEmpty) ? null : selectedModel,
    });
    ref.invalidate(_batchPromptsProvider);
    if (context.mounted) {
      final label = (selectedModel == null || selectedModel.isEmpty)
          ? '自動選擇最新穩定（非 Lite）'
          : selectedModel;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('已將 $batchType 模型設定為：$label')),
      );
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final promptsAsync = ref.watch(_batchPromptsProvider);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '完整 AI 執行指令與 Gemini 模型設定',
          style: Theme.of(context).textTheme.titleLarge,
        ),
        const SizedBox(height: 4),
        const Text('以下為目前雲端排程實際套用的 Gemini API 模型與完整 AI 指令全文，可隨時切換模型或線上微調指令。'),
        const SizedBox(height: 12),
        promptsAsync.when(
          loading: () => const LinearProgressIndicator(),
          error: (_, __) => const Text('AI 執行指令讀取失敗或尚未啟用'),
          data: (payload) {
            final items = (payload['items'] as List? ?? const [])
                .map((e) => Map<String, dynamic>.from(e as Map))
                .toList();
            final availableModels = (payload['available_models'] as List? ?? const [])
                .map((e) => Map<String, dynamic>.from(e as Map))
                .toList();
            final autoRecommended = (payload['auto_recommended_model'] ?? 'gemini-4-hydrogen').toString();
            final modelsSource = (payload['models_source'] ?? 'fallback').toString();

            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (availableModels.isNotEmpty)
                  Card(
                    margin: const EdgeInsets.only(bottom: 12),
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '可用 Gemini API 模型清單（來源：${modelsSource == 'live' ? 'Gemini API 即時查詢' : '內建預設清單'}）',
                            style: Theme.of(context).textTheme.titleSmall,
                          ),
                          const SizedBox(height: 6),
                          Wrap(
                            spacing: 6,
                            runSpacing: 6,
                            children: [
                              for (final m in availableModels)
                                Chip(
                                  visualDensity: VisualDensity.compact,
                                  label: Text(
                                    '${m['id']}${m['is_auto_recommended'] == true ? ' [推薦]' : ''}${m['is_lite'] == true ? ' [Lite]' : ''}',
                                    style: const TextStyle(fontSize: 12),
                                  ),
                                ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          Text(
                            '計費提醒：指定 Lite 模型仍會計算 Token 流量與配額（RPM/TPM/RPD），僅單價較低或免費層配額較寬鬆；若已綁定 GCP 計費帳戶則所有模型皆依用量計費。',
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                        ],
                      ),
                    ),
                  ),
                for (final item in items)
                  Builder(
                    builder: (context) {
                      final batchType = (item['batch_type'] ?? '').toString();
                      final currentModel = (item['ai_model'] ?? '').toString().trim();
                      final modelIds = availableModels
                          .map((m) => (m['id'] ?? '').toString())
                          .where((id) => id.isNotEmpty)
                          .toList();
                      final hasExtraCurrent =
                          currentModel.isNotEmpty && !modelIds.contains(currentModel);

                      return Card(
                        margin: const EdgeInsets.only(bottom: 12),
                        child: Padding(
                          padding: const EdgeInsets.all(12),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      '${item['title']}（版本：${item['version']}）',
                                      style: Theme.of(context).textTheme.titleMedium,
                                    ),
                                  ),
                                  TextButton.icon(
                                    icon: const Icon(Icons.copy, size: 16),
                                    label: const Text('複製'),
                                    onPressed: () async {
                                      await Clipboard.setData(
                                        ClipboardData(text: (item['system_prompt'] ?? '').toString()),
                                      );
                                      if (context.mounted) {
                                        ScaffoldMessenger.of(context).showSnackBar(
                                          const SnackBar(content: Text('已複製完整 AI 指令')),
                                        );
                                      }
                                    },
                                  ),
                                  const SizedBox(width: 4),
                                  OutlinedButton.icon(
                                    icon: const Icon(Icons.edit, size: 16),
                                    label: const Text('編輯指令'),
                                    onPressed: () => _openEditor(context, ref, item),
                                  ),
                                ],
                              ),
                              if (item['updated_at'] != null)
                                Padding(
                                  padding: const EdgeInsets.only(bottom: 6),
                                  child: Text(
                                    '最後更新：${item['updated_at']} · ${item['updated_by'] ?? ''}',
                                    style: Theme.of(context).textTheme.bodySmall,
                                  ),
                                ),
                              Padding(
                                padding: const EdgeInsets.symmetric(vertical: 6),
                                child: DropdownButtonFormField<String>(
                                  value: currentModel,
                                  isExpanded: true,
                                  decoration: const InputDecoration(
                                    labelText: '批次使用 Gemini API 模型',
                                    border: OutlineInputBorder(),
                                    isDense: true,
                                  ),
                                  items: [
                                    DropdownMenuItem<String>(
                                      value: '',
                                      child: Text('自動選擇最新穩定（非 Lite）— 推薦：$autoRecommended'),
                                    ),
                                    for (final m in availableModels)
                                      DropdownMenuItem<String>(
                                        value: (m['id'] ?? '').toString(),
                                        child: Text(
                                          '${m['id']}${m['is_auto_recommended'] == true ? ' [推薦]' : ''}${m['is_lite'] == true ? ' [Lite]' : ''}',
                                        ),
                                      ),
                                    if (hasExtraCurrent)
                                      DropdownMenuItem<String>(
                                        value: currentModel,
                                        child: Text('$currentModel（目前指定）'),
                                      ),
                                  ],
                                  onChanged: (val) {
                                    if (val == null || val == currentModel) return;
                                    _updateModel(context, ref, batchType, val);
                                  },
                                ),
                              ),
                              ExpansionTile(
                                tilePadding: EdgeInsets.zero,
                                title: const Text('展開完整 AI 執行指令全文'),
                                children: [
                                  Container(
                                    width: double.infinity,
                                    padding: const EdgeInsets.all(10),
                                    decoration: BoxDecoration(
                                      border: Border.all(color: Theme.of(context).dividerColor),
                                      borderRadius: BorderRadius.circular(6),
                                    ),
                                    child: SelectableText(
                                      (item['system_prompt'] ?? '').toString(),
                                      style: const TextStyle(fontSize: 12, fontFamily: 'monospace'),
                                    ),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
              ],
            );
          },
        ),
      ],
    );
  }
}

class _PromptEditorDialog extends StatefulWidget {
  const _PromptEditorDialog({
    required this.title,
    required this.initialText,
    required this.onSave,
  });

  final String title;
  final String initialText;
  final Future<void> Function(String) onSave;

  @override
  State<_PromptEditorDialog> createState() => _PromptEditorDialogState();
}

class _PromptEditorDialogState extends State<_PromptEditorDialog> {
  late final TextEditingController _controller;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _controller = TextEditingController(text: widget.initialText);
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('編輯完整 AI 指令：${widget.title}'),
      content: SizedBox(
        width: 720,
        child: TextField(
          controller: _controller,
          maxLines: 18,
          decoration: const InputDecoration(
            border: OutlineInputBorder(),
            hintText: '請輸入完整 AI 執行指令（至少 20 字元）',
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _saving ? null : () => Navigator.of(context).pop(false),
          child: const Text('取消'),
        ),
        FilledButton(
          onPressed: _saving
              ? null
              : () async {
                  setState(() => _saving = true);
                  try {
                    await widget.onSave(_controller.text);
                    if (context.mounted) Navigator.of(context).pop(true);
                  } catch (_) {
                    if (context.mounted) {
                      setState(() => _saving = false);
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(content: Text('儲存失敗：請確認權限或指令長度（至少 20 字元）')),
                      );
                    }
                  }
                },
          child: Text(_saving ? '儲存中...' : '儲存更新'),
        ),
      ],
    );
  }
}
