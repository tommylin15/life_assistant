import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'life_ui_environment.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../app/design_system/app_components.dart';
import '../app/theme/app_tokens.dart';
import 'browser_navigation.dart';
import 'calendar_api.dart';
import 'visual_system.dart';
import 'activity_link.dart';

DateTime _dateOnly(DateTime date) => DateTime(date.year, date.month, date.day);
DateTime _monthOnly(DateTime date) => DateTime(date.year, date.month);
String _dayText(DateTime date) => DateFormat('yyyy/M/d').format(date);

class _CalendarEvent {
  _CalendarEvent(Map<String, dynamic> data)
      : id = (data['id'] as String?) ?? '',
        title = (data['summary'] as String?)?.trim().isNotEmpty == true
            ? data['summary'] as String
            : '未命名行程',
        description = (data['description'] as String?) ?? '',
        location = (data['location'] as String?) ?? '',
        start = _readDate(data['start']),
        end = _readDate(data['end']),
        allDay = (data['start'] as Map?)?['dateTime'] == null,
        source = (data['source'] as String?) ?? 'life',
        recurrence = (data['recurrence'] as String?) ?? 'none',
        readonly = data['readonly'] == true;

  final String id;
  final String title;
  final String description;
  final String location;
  final DateTime start;
  final DateTime end;
  final bool allDay;
  final String source;
  final String recurrence;
  final bool readonly;

  String get sourceLabel => switch (source) {
        'google' => 'Google 行事曆',
        'ical' => '外部 iCal 訂閱（唯讀）',
        _ => 'Life 行事曆',
      };

  String get recurrenceLabel => switch (recurrence) {
        'daily' => '每天重複',
        'weekly' => '每週重複',
        'monthly' => '每月重複',
        'yearly' => '每年重複',
        _ => '',
      };

  String googleTemplateUrl() {
    String fmtDate(DateTime d) => DateFormat('yyyyMMdd').format(d);
    String fmtUtc(DateTime d) =>
        '${DateFormat("yyyyMMdd'T'HHmmss").format(d.toUtc())}Z';
    final dates = allDay
        ? '${fmtDate(start)}/${fmtDate(end)}'
        : '${fmtUtc(start)}/${fmtUtc(end)}';
    final params = <String, String>{
      'action': 'TEMPLATE',
      'text': title,
      'dates': dates,
      if (description.isNotEmpty) 'details': description,
      if (location.isNotEmpty) 'location': location,
    };
    return Uri.https('calendar.google.com', '/calendar/render', params)
        .toString();
  }

  // Visual hints are derived from existing event text, never from guessed
  // holiday/weather metadata. Unknown types get the neutral calendar icon.
  IconData get icon {
    if (title.startsWith('活動日期參考：') ||
        description.startsWith('活動網址：')) return Icons.local_activity_outlined;
    if (title.contains('生日') || title.contains('慶生')) return Icons.cake_outlined;
    if (title.contains('會議') || title.contains('開會')) return Icons.groups_outlined;
    if (title.contains('繳費') || title.contains('帳單')) return Icons.receipt_long_outlined;
    if (title.contains('旅行') || title.contains('旅遊') ||
        title.contains('出遊')) return Icons.luggage_outlined;
    if (title.contains('搭車') || title.contains('公車') ||
        title.contains('火車')) return Icons.directions_transit_outlined;
    if (title.contains('提醒')) return Icons.notifications_outlined;
    return allDay ? Icons.event_available_outlined : Icons.event_note_outlined;
  }

  static DateTime _readDate(dynamic raw) {
    final field = raw is Map ? raw : const <String, dynamic>{};
    final timed = field['dateTime'] as String?;
    if (timed != null) {
      return DateTime.tryParse(timed)?.toLocal() ?? DateTime(1970);
    }
    // All-day end.date is exclusive; never shift a civil date across time zones.
    return DateTime.tryParse((field['date'] as String?) ?? '') ??
        DateTime(1970);
  }

  bool occursOn(DateTime day) {
    final startOfDay = _dateOnly(day);
    final nextDay = startOfDay.add(const Duration(days: 1));
    return start.isBefore(nextDay) && end.isAfter(startOfDay);
  }

  String period(BuildContext context) {
    if (allDay) {
      final lastDay = end.subtract(const Duration(days: 1));
      return start.year == lastDay.year &&
              start.month == lastDay.month &&
              start.day == lastDay.day
          ? _dayText(start) + ' · 全天'
          : _dayText(start) + ' — ' + _dayText(lastDay) + ' · 全天';
    }
    final first = _dayText(start) + ' ' +
        TimeOfDay.fromDateTime(start).format(context);
    final second = _dayText(end) + ' ' +
        TimeOfDay.fromDateTime(end).format(context);
    return first + ' — ' + second;
  }
}

class _CalendarWorkspace {
  _CalendarWorkspace(this.connected, this.events);

  final bool connected;
  final List<_CalendarEvent> events;
}

final _calendarWorkspace = FutureProvider.family<_CalendarWorkspace, DateTime>(
  (ref, month) async {
    final api = ref.read(calendarApiProvider);
    final state = await api.status();
    final services = (state['granted_services'] as List? ?? const []);
    final connected = state['connected'] == true &&
        services.contains('calendar');
    if (!connected) return _CalendarWorkspace(false, const []);
    final next = DateTime(month.year, month.month + 1);
    final data = await api.events(month, next);
    final events = data.map(_CalendarEvent.new).toList()
      ..sort((a, b) => a.start.compareTo(b.start));
    return _CalendarWorkspace(true, events);
  },
);

class CalendarPage extends ConsumerStatefulWidget {
  const CalendarPage({super.key});

  @override
  ConsumerState<CalendarPage> createState() => _CalendarPageState();
}

class _CalendarPageState extends ConsumerState<CalendarPage> {
  late DateTime _month = _monthOnly(DateTime.now());
  late DateTime _selectedDay = _dateOnly(DateTime.now());
  bool _busy = false;

  void _reload() => ref.invalidate(_calendarWorkspace(_month));

  void _moveMonth(int change) {
    setState(() {
      _month = DateTime(_month.year, _month.month + change);
      _selectedDay = DateTime(_month.year, _month.month, 1);
    });
  }

  Future<void> _chooseDay() async {
    final value = await showDatePicker(
      context: context,
      initialDate: _selectedDay,
      firstDate: DateTime(2000),
      lastDate: DateTime(2100),
    );
    if (value == null || !mounted) return;
    setState(() {
      _selectedDay = _dateOnly(value);
      _month = _monthOnly(value);
    });
  }

  void _notify(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _edit([_CalendarEvent? event]) async {
    if (_busy) return;
    final body = await showDialog<Map<String, dynamic>>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _CalendarEditor(
        event: event,
        selectedDay: _selectedDay,
      ),
    );
    if (body == null || !mounted) return;
    setState(() => _busy = true);
    try {
      final api = ref.read(calendarApiProvider);
      if (event == null) {
        await api.create(body);
      } else {
        await api.update(event.id, body);
      }
      _reload();
      if (mounted) _notify(event == null ? '行程已新增' : '行程已更新');
    } catch (error) {
      if (mounted) _notify(lifeUserError('儲存行程失敗', error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _delete(_CalendarEvent event) async {
    if (_busy || event.id.isEmpty) return;
    final confirmed = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      // showDialog uses the root Navigator. Pop with the dialog context,
      // not the Calendar page's context (which can be nested under an app shell).
      builder: (dialogContext) => AlertDialog(
        title: const Text('確認刪除行程'),
        content: Text('確定要刪除「' + event.title +
            '」嗎？這個操作無法復原。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('確認刪除'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await ref.read(calendarApiProvider).deleteConfirmed(event.id);
      _reload();
      if (mounted) _notify('行程已刪除');
    } catch (error) {
      if (mounted) _notify(lifeUserError('刪除行程失敗', error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final result = ref.watch(_calendarWorkspace(_month));
    final workspace = result.asData?.value;
    final wide = MediaQuery.sizeOf(context).width >= AppBreakpoints.pageActions;

    return Scaffold(
      floatingActionButton: !wide && workspace?.connected == true
          ? FloatingActionButton(
              tooltip: '新增行程',
              onPressed: _busy ? null : () => _edit(),
              child: const Icon(Icons.add),
            )
          : null,
      body: result.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (error, _) => AppStatePanel(
          title: '無法載入日曆',
          message: lifeUserError('', error),
          icon: const Icon(Icons.cloud_off_outlined),
          action: FilledButton.icon(
            onPressed: _reload,
            icon: const Icon(Icons.refresh),
            label: const Text('重試'),
          ),
        ),
        data: (value) => value.connected
            ? _content(value)
            : AppStatePanel(
                title: '尚未連結 Google Calendar',
                message: '授權日曆後即可查看及管理你的 Google 行程。',
                icon: const Icon(Icons.event_busy_outlined),
                action: FilledButton.icon(
                  onPressed: () => navigateBrowser(
                    ref.read(calendarApiProvider).authorizationUrl(),
                  ),
                  icon: const Icon(Icons.link),
                  label: const Text('連結 Google Calendar'),
                ),
              ),
      ),
    );
  }


  Widget _monthGrid(_CalendarWorkspace value) {
    final first = DateTime(_month.year, _month.month);
    final leading = first.weekday % 7; // Sunday-first month grid.
    final firstCell = first.subtract(Duration(days: leading));
    final count = ((leading + DateUtils.getDaysInMonth(
        _month.year, _month.month) + 6) ~/ 7) * 7;
    const weekdays = ['日', '一', '二', '三', '四', '五', '六'];
    final scheme = Theme.of(context).colorScheme;
    return Column(children: [
      Row(children: [
        for (var i = 0; i < 7; i++)
          Expanded(child: Center(child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Text(weekdays[i], style: TextStyle(
              fontWeight: FontWeight.bold,
              color: i == 0 ? scheme.error : scheme.onSurfaceVariant)),
          ))),
      ]),
      LayoutBuilder(builder: (context, constraints) {
        final compact = constraints.maxWidth < 520;
        return GridView.builder(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          itemCount: count,
          gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: 7, crossAxisSpacing: 2, mainAxisSpacing: 2,
            childAspectRatio: compact ? 0.72 : 1.1),
          itemBuilder: (context, index) {
            final day = DateTime(firstCell.year, firstCell.month, firstCell.day + index);
            final inMonth = day.month == _month.month && day.year == _month.year;
            final selected = DateUtils.isSameDay(day, _selectedDay);
            final today = DateUtils.isSameDay(day, DateTime.now());
            final items = inMonth ? value.events.where((e) => e.occursOn(day)).toList()
                : <_CalendarEvent>[];
            return Semantics(
              button: true, selected: selected,
              label: _dayText(day) + '，' + items.length.toString() + ' 筆行程',
              child: InkWell(
                key: ValueKey('calendar-day-' + _dayText(day)),
                onTap: () => setState(() {
                  _month = _monthOnly(day);
                  _selectedDay = _dateOnly(day);
                }),
                child: Container(
                  padding: EdgeInsets.symmetric(horizontal: compact ? 2 : 6, vertical: 3),
                  decoration: BoxDecoration(
                    color: selected ? scheme.primaryContainer
                        : today ? scheme.surfaceContainerHighest : null,
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: selected ? scheme.primary : scheme.outlineVariant)),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                        if (today) Padding(
                          padding: const EdgeInsets.only(right: 2),
                          child: Icon(Icons.circle, size: 5, color: scheme.primary)),
                        Text(day.day.toString(),
                          style: TextStyle(
                            fontWeight: selected || today ? FontWeight.bold : FontWeight.normal,
                            color: inMonth ? scheme.onSurface : scheme.outline)),
                      ]),
                      if (items.isNotEmpty) ...[
                        const SizedBox(height: 2),
                        Wrap(alignment: WrapAlignment.center, spacing: 2,
                          runSpacing: 0, children: [
                            for (final event in items.take(compact ? 2 : 3))
                              Icon(event.icon, size: compact ? 12 : 14,
                                color: selected ? scheme.onPrimaryContainer
                                    : scheme.tertiary),
                          ]),
                        Text(items.first.title, maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          textAlign: TextAlign.center,
                          style: TextStyle(fontSize: compact ? 9 : 11, height: 1.1,
                            color: selected ? scheme.onPrimaryContainer : scheme.onSurface)),
                        if (items.length > (compact ? 2 : 3))
                          Text('+' + (items.length - (compact ? 2 : 3)).toString(),
                            textAlign: TextAlign.center,
                            style: TextStyle(fontSize: 10, color: scheme.primary)),
                      ],
                    ]),
                ),
              ),
            );
          },
        );
      }),
    ]);
  }

  void _showDetails(_CalendarEvent event) {
    final source = event.title.startsWith('活動日期參考：') ||
        event.description.startsWith('活動網址：');
    final url = source ? activityUrlInText(event.description,
        allowBare: event.title.startsWith('活動日期參考：')) : null;
    showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(event.title),
        content: SizedBox(width: 480, child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min, children: [
              Text(event.period(dialogContext)),
              const SizedBox(height: 6),
              Wrap(spacing: 8, runSpacing: 4, children: [
                Chip(
                  label: Text(event.sourceLabel, style: const TextStyle(fontSize: 12)),
                  visualDensity: VisualDensity.compact,
                ),
                if (event.recurrenceLabel.isNotEmpty)
                  Chip(
                    label: Text(event.recurrenceLabel, style: const TextStyle(fontSize: 12)),
                    visualDensity: VisualDensity.compact,
                  ),
              ]),
              if (event.location.isNotEmpty) ...[
                const SizedBox(height: 8), Text('地點：' + event.location)],
              if (event.description.isNotEmpty) ...[
                const SizedBox(height: 12), SelectableText(event.description)],
              if (url != null) TextButton.icon(
                onPressed: () => openExternalBrowser(url.toString()),
                icon: const Icon(Icons.open_in_new),
                label: const Text('前往網址')),
              if (event.source != 'google')
                TextButton.icon(
                  onPressed: () => openExternalBrowser(event.googleTemplateUrl()),
                  icon: const Icon(Icons.event_repeat_outlined),
                  label: const Text('加到 Google 行事曆'),
                ),
            ]),
        )),
        actions: [
          TextButton(onPressed: () => Navigator.of(dialogContext).pop(),
            child: const Text('關閉')),
          if (!event.readonly) ...[
            TextButton.icon(onPressed: _busy ? null : () {
              Navigator.of(dialogContext).pop();
              _edit(event);
            }, icon: const Icon(Icons.edit_outlined), label: const Text('編輯')),
            TextButton.icon(onPressed: _busy ? null : () {
              Navigator.of(dialogContext).pop();
              _delete(event);
            }, icon: const Icon(Icons.delete_outline), label: const Text('刪除')),
          ],
        ],
      ),
    );
  }

  Future<void> _openSyncDialog() async {
    final api = ref.read(calendarApiProvider);
    final authUrl = api.authorizationUrl();
    if (api is! LifeCalendarSyncApi) return;
    await showDialog<void>(
      context: context,
      builder: (_) => _CalendarSyncDialog(
        syncApi: api,
        googleAuthUrl: authUrl,
        onChanged: _reload,
      ),
    );
  }

  Widget _content(_CalendarWorkspace value) {
    final daily = value.events.where((e) => e.occursOn(_selectedDay)).toList();
    return RefreshIndicator(
      onRefresh: () async {
        _reload();
        await ref.read(_calendarWorkspace(_month).future);
      },
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        children: [
          AppPageFrame(child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              LifeFeatureHeader(feature: LifeVisualFeature.calendar,
                trailing: MediaQuery.sizeOf(context).width >= AppBreakpoints.pageActions
                    ? FilledButton.icon(
                        onPressed: _busy ? null : () => _edit(),
                        icon: const Icon(Icons.add),
                        label: const Text('新增行程')) : null),
              const SizedBox(height: AppSpacing.md),
              Row(children: [
                IconButton(tooltip: '上一個月', onPressed: () => _moveMonth(-1),
                  icon: const Icon(Icons.chevron_left)),
                Expanded(child: TextButton(
                  onPressed: _chooseDay,
                  child: Text(DateFormat('yyyy年 M月').format(_month),
                    style: Theme.of(context).textTheme.titleLarge))),
                IconButton(tooltip: '下一個月', onPressed: () => _moveMonth(1),
                  icon: const Icon(Icons.chevron_right)),
                IconButton(tooltip: '今天', onPressed: () => setState(() {
                  _selectedDay = _dateOnly(DateTime.now());
                  _month = _monthOnly(_selectedDay);
                }), icon: const Icon(Icons.today_outlined)),
                IconButton(tooltip: '重新讀取目前月份行程',
                  onPressed: _busy ? null : _reload,
                  icon: const Icon(Icons.refresh)),
                if (ref.read(calendarApiProvider) is LifeCalendarSyncApi)
                  IconButton(
                    tooltip: '同步 Google 行事曆',
                    onPressed: _busy ? null : _openSyncDialog,
                    icon: const Icon(Icons.sync_alt),
                  ),
              ]),
              _monthGrid(value),
              const SizedBox(height: AppSpacing.md),
              AppSectionCard(
                title: '${_selectedDay.month}月${_selectedDay.day}日 星期${const ['日', '一', '二', '三', '四', '五', '六'][_selectedDay.weekday % 7]}',
                subtitle: daily.length.toString() + ' 筆行程',
                child: daily.isEmpty
                    ? const Padding(padding: EdgeInsets.symmetric(vertical: 12),
                        child: Text('這一天沒有行程'))
                    : Column(children: [
                        for (final event in daily)
                          ListTile(
                            key: ValueKey('calendar-agenda-' + event.id),
                            dense: true, contentPadding: EdgeInsets.zero,
                            leading: Icon(event.icon),
                            title: Text(event.title, maxLines: 1,
                                overflow: TextOverflow.ellipsis),
                            subtitle: Text([
                              if (event.allDay) '全天'
                              else if (DateUtils.isSameDay(event.start, _selectedDay))
                                TimeOfDay.fromDateTime(event.start).format(context)
                              else '跨日行程',
                              if (event.location.isNotEmpty) event.location,
                            ].join(' · '), maxLines: 1,
                                overflow: TextOverflow.ellipsis),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: () => _showDetails(event),
                          ),
                      ]),
              ),
              const SizedBox(height: 76),
            ],
          )),
        ],
      ),
    );
  }

}

class _CalendarEditor extends StatefulWidget {
  const _CalendarEditor({required this.event, required this.selectedDay});
  final _CalendarEvent? event;
  final DateTime selectedDay;

  @override
  State<_CalendarEditor> createState() => _CalendarEditorState();
}

class _CalendarEditorState extends State<_CalendarEditor> {
  final _key = GlobalKey<FormState>();
  late final TextEditingController _title;
  late final TextEditingController _description;
  late final TextEditingController _location;
  late DateTime _start;
  late DateTime _end;
  late bool _allDay;
  late String _recurrence;
  String? _validation;

  @override
  void initState() {
    super.initState();
    _title = TextEditingController(text: widget.event?.title ?? '');
    _description = TextEditingController(text: widget.event?.description ?? '');
    _location = TextEditingController(text: widget.event?.location ?? '');
    _start = widget.event?.start ??
        DateTime(widget.selectedDay.year, widget.selectedDay.month,
            widget.selectedDay.day, 9);
    _allDay = widget.event?.allDay ?? false;
    _recurrence = widget.event?.recurrence ?? 'none';
    final existingEnd = widget.event?.end;
    // Google end.date excludes the last displayed day.
    _end = _allDay && existingEnd != null
        ? DateTime(existingEnd.year, existingEnd.month, existingEnd.day - 1)
        : existingEnd ?? _start.add(const Duration(hours: 1));
  }

  @override
  void dispose() {
    _title.dispose();
    _description.dispose();
    _location.dispose();
    super.dispose();
  }

  Future<void> _pickDate(bool begin) async {
    final original = begin ? _start : _end;
    final picked = await showDatePicker(
      context: context,
      initialDate: original,
      firstDate: DateTime(2000),
      lastDate: DateTime(2100),
    );
    if (picked == null || !mounted) return;
    setState(() {
      final updated = DateTime(picked.year, picked.month, picked.day,
          original.hour, original.minute);
      if (begin) {
        final duration = _end.difference(_start);
        _start = updated;
        _end = updated.add(duration);
      } else {
        _end = updated;
      }
    });
  }

  Future<void> _pickTime(bool begin) async {
    final original = begin ? _start : _end;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(original),
    );
    if (time == null || !mounted) return;
    setState(() {
      final updated = DateTime(original.year, original.month, original.day,
          time.hour, time.minute);
      if (begin) {
        final duration = _end.difference(_start);
        _start = updated;
        _end = updated.add(duration);
      } else {
        _end = updated;
      }
    });
  }

  void _save() {
    if (!_key.currentState!.validate()) return;
    if (_allDay) {
      final firstDay = _dateOnly(_start);
      final lastDay = _dateOnly(_end);
      if (lastDay.isBefore(firstDay)) {
        setState(() => _validation = '結束日期不可早於開始日期');
        return;
      }
      final exclusiveEnd = DateTime(lastDay.year, lastDay.month, lastDay.day + 1);
      Navigator.pop(context, <String, dynamic>{
        'summary': _title.text.trim(),
        'description': _description.text.trim(),
        'location': _location.text.trim(),
        'start_date': DateFormat('yyyy-MM-dd').format(firstDay),
        'end_date': DateFormat('yyyy-MM-dd').format(exclusiveEnd),
        if (_recurrence != 'none') 'recurrence': _recurrence,
      });
      return;
    }
    if (!_end.isAfter(_start)) {
      setState(() => _validation = '結束時間必須晚於開始時間');
      return;
    }
    Navigator.pop(context, <String, dynamic>{
      'summary': _title.text.trim(),
      'description': _description.text.trim(),
      'location': _location.text.trim(),
      'start': _start.toUtc().toIso8601String(),
      'end': _end.toUtc().toIso8601String(),
      if (_recurrence != 'none') 'recurrence': _recurrence,
    });
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.event == null ? '新增行程' : '編輯行程'),
        content: SizedBox(
          width: 460,
          child: SingleChildScrollView(
            child: Form(
              key: _key,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TextFormField(
                    key: const ValueKey('calendar-title-field'),
                    controller: _title,
                    autofocus: true,
                    maxLength: 500,
                    decoration: const InputDecoration(labelText: '行程名稱'),
                    validator: (value) => (value ?? '').trim().isEmpty
                        ? '請輸入行程名稱'
                        : null,
                  ),
                  TextFormField(
                    controller: _location,
                    maxLength: 1000,
                    decoration: const InputDecoration(labelText: '地點（選填）'),
                  ),
                  TextFormField(
                    controller: _description,
                    maxLength: 5000,
                    minLines: 1,
                    maxLines: 3,
                    decoration: const InputDecoration(labelText: '備註（選填）'),
                  ),
                  const SizedBox(height: AppSpacing.md),
                  SwitchListTile(
                    title: const Text('全天行程'),
                    subtitle: const Text('全天活動的結束日期包含所選當天'),
                    value: _allDay,
                    onChanged: (value) => setState(() {
                      _allDay = value;
                      _validation = null;
                    }),
                  ),
                  for (final begin in [true, false]) ...[
                    Text(_allDay
                        ? (begin ? '開始日期' : '結束日期（含當天）')
                        : (begin ? '開始時間' : '結束時間')),
                    Wrap(
                      spacing: AppSpacing.sm,
                      children: [
                        OutlinedButton(
                          onPressed: () => _pickDate(begin),
                          child: Text(_dayText(begin ? _start : _end)),
                        ),
                        if (!_allDay)
                          OutlinedButton(
                            onPressed: () => _pickTime(begin),
                            child: Text(TimeOfDay.fromDateTime(
                              begin ? _start : _end,
                            ).format(context)),
                          ),
                      ],
                    ),
                  ],
                  if (widget.event == null || widget.event?.source == 'life') ...[
                    const SizedBox(height: AppSpacing.sm),
                    DropdownButtonFormField<String>(
                      initialValue: _recurrence,
                      decoration: const InputDecoration(labelText: '重複週期'),
                      items: const [
                        DropdownMenuItem(value: 'none', child: Text('不重複')),
                        DropdownMenuItem(value: 'daily', child: Text('每天')),
                        DropdownMenuItem(value: 'weekly', child: Text('每週')),
                        DropdownMenuItem(value: 'monthly', child: Text('每月')),
                        DropdownMenuItem(value: 'yearly', child: Text('每年')),
                      ],
                      onChanged: (value) {
                        if (value != null) setState(() => _recurrence = value);
                      },
                    ),
                  ],
                  if (_validation != null)
                    Text(_validation!,
                        style: TextStyle(color: Theme.of(context).colorScheme.error)),
                ],
              ),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: _save,
            child: const Text('儲存'),
          ),
        ],
      );
}

class _CalendarSyncDialog extends StatefulWidget {
  const _CalendarSyncDialog({
    required this.syncApi,
    required this.googleAuthUrl,
    required this.onChanged,
  });

  final LifeCalendarSyncApi syncApi;
  final String googleAuthUrl;
  final VoidCallback onChanged;

  @override
  State<_CalendarSyncDialog> createState() => _CalendarSyncDialogState();
}

class _CalendarSyncDialogState extends State<_CalendarSyncDialog> {
  final _icalController = TextEditingController();
  bool _loading = true;
  bool _busy = false;
  bool _googleConnected = false;
  String? _feedUrl;
  String? _statusMessage;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _icalController.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final data = await widget.syncApi.syncSettings();
      if (!mounted) return;
      setState(() {
        _feedUrl = data['feed_url'] as String?;
        _icalController.text = (data['external_ical_url'] as String?) ?? '';
        _googleConnected = data['google_connected'] == true;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _statusMessage = lifeUserError('讀取同步設定失敗', error);
        _loading = false;
      });
    }
  }

  Future<void> _rotateFeed() async {
    setState(() {
      _busy = true;
      _statusMessage = null;
    });
    try {
      final data = await widget.syncApi.rotateFeed();
      if (!mounted) return;
      setState(() {
        _feedUrl = data['feed_url'] as String?;
        _statusMessage = '已產生專屬訂閱網址，可貼到 Google / Apple 行事曆訂閱。';
      });
    } catch (error) {
      if (mounted) setState(() => _statusMessage = lifeUserError('產生失敗', error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _revokeFeed() async {
    setState(() {
      _busy = true;
      _statusMessage = null;
    });
    try {
      await widget.syncApi.revokeFeed();
      if (!mounted) return;
      setState(() {
        _feedUrl = null;
        _statusMessage = '已停用訂閱網址。';
      });
    } catch (error) {
      if (mounted) setState(() => _statusMessage = lifeUserError('停用失敗', error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _saveExternalIcal() async {
    setState(() {
      _busy = true;
      _statusMessage = null;
    });
    try {
      final raw = _icalController.text.trim();
      await widget.syncApi.updateExternalIcal(raw.isEmpty ? null : raw);
      widget.onChanged();
      if (!mounted) return;
      setState(() {
        _statusMessage = raw.isEmpty ? '已清除外部 iCal 匯入網址。' : '已儲存外部 iCal 網址並重新載入月曆。';
      });
    } catch (error) {
      if (mounted) setState(() => _statusMessage = lifeUserError('儲存失敗', error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('同步 Google 行事曆'),
      content: SizedBox(
        width: 500,
        child: _loading
            ? const Padding(
                padding: EdgeInsets.symmetric(vertical: 24),
                child: Center(child: CircularProgressIndicator()),
              )
            : SingleChildScrollView(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      '1. 訂閱 Life 行事曆到 Google / Apple（免授權、零紅字）',
                      style: Theme.of(context).textTheme.titleSmall,
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      '產生專屬 .ics 網址後，在 Google 行事曆網頁版「其他日曆 ＋ → 透過網址」貼上即可自動同步。',
                      style: TextStyle(fontSize: 13),
                    ),
                    const SizedBox(height: 8),
                    if (_feedUrl != null) ...[
                      SelectableText(
                        _feedUrl!,
                        style: const TextStyle(fontSize: 12),
                      ),
                      const SizedBox(height: 6),
                    ],
                    Wrap(
                      spacing: 8,
                      runSpacing: 6,
                      children: [
                        if (_feedUrl != null)
                          FilledButton.tonalIcon(
                            onPressed: _busy
                                ? null
                                : () async {
                                    await Clipboard.setData(ClipboardData(text: _feedUrl!));
                                    if (mounted) {
                                      setState(() => _statusMessage = '已複製訂閱網址');
                                    }
                                  },
                            icon: const Icon(Icons.copy, size: 16),
                            label: const Text('複製網址'),
                          ),
                        OutlinedButton.icon(
                          onPressed: _busy ? null : _rotateFeed,
                          icon: const Icon(Icons.autorenew, size: 16),
                          label: Text(_feedUrl == null ? '產生訂閱網址' : '重新產生'),
                        ),
                        if (_feedUrl != null)
                          TextButton(
                            onPressed: _busy ? null : _revokeFeed,
                            child: const Text('停用'),
                          ),
                      ],
                    ),
                    const Divider(height: 24),
                    Text(
                      '2. 匯入 Google 行事曆到 Life（免授權、零紅字）',
                      style: Theme.of(context).textTheme.titleSmall,
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      '貼上 Google 行事曆設定中的「iCal 格式秘密網址」，即可在 Life 月曆合併顯示（唯讀）。',
                      style: TextStyle(fontSize: 13),
                    ),
                    const SizedBox(height: 8),
                    TextField(
                      controller: _icalController,
                      decoration: const InputDecoration(
                        labelText: 'Google iCal HTTPS 網址（選填）',
                        hintText: 'https://calendar.google.com/calendar/ical/.../basic.ics',
                      ),
                    ),
                    const SizedBox(height: 8),
                    FilledButton.tonal(
                      onPressed: _busy ? null : _saveExternalIcal,
                      child: const Text('儲存匯入設定'),
                    ),
                    const Divider(height: 24),
                    Text(
                      '3. 進階：Google OAuth 即時雙向同步',
                      style: Theme.of(context).textTheme.titleSmall,
                    ),
                    const SizedBox(height: 6),
                    Text(
                      _googleConnected
                          ? '已連結 Google Calendar，月曆將自動合併顯示並支援即時雙向操作。'
                          : '適合需要即時雙向編輯 Google 行程的進階用戶（需額外 Google 授權）。',
                      style: const TextStyle(fontSize: 13),
                    ),
                    const SizedBox(height: 8),
                    if (!_googleConnected)
                      OutlinedButton.icon(
                        onPressed: _busy
                            ? null
                            : () => navigateBrowser(widget.googleAuthUrl),
                        icon: const Icon(Icons.link, size: 16),
                        label: const Text('連結 Google Calendar（進階）'),
                      ),
                    if (_statusMessage != null) ...[
                      const SizedBox(height: 12),
                      Text(
                        _statusMessage!,
                        style: TextStyle(
                          fontSize: 12,
                          color: Theme.of(context).colorScheme.primary,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('關閉'),
        ),
      ],
    );
  }
}
