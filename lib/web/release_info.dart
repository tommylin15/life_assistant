import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'appearance_storage.dart';
import 'life_ui_environment.dart';
import 'platform_api.dart';

/// Friendly Flutter version and immutable SHA injected by both Web builds.
const lifeAppVersion =
    String.fromEnvironment('LIFE_APP_VERSION', defaultValue: '開發版');
const lifeReleaseSha = String.fromEnvironment('LIFE_RELEASE_SHA');

class LifeReleaseNote {
  const LifeReleaseNote({
    required this.id,
    required this.title,
    required this.changes,
    this.version,
    this.publishedOn,
    this.featureKey,
  });

  final String id;
  final String title;
  final List<String> changes;
  final String? version;
  final String? publishedOn;
  /// Feature-specific posts are hidden until effective, account-bound rollout
  /// data explicitly allows the feature. Null means globally available.
  final String? featureKey;
}

/// A bundled changelog is rolled out atomically with the Hosting build.
/// Never claim unrelated / unverified candidate fixes are production releases.
const lifeReleaseNotes = <LifeReleaseNote>[
  LifeReleaseNote(
    id: 'web-0.11.0-independent-life-calendar',
    version: '0.11.0',
    publishedOn: '2026-12-26',
    title: '新增 Life 獨立行事曆與免授權 Google 行事曆同步',
    changes: <String>[
      '所有登入用戶不需額外 Google 敏感授權即可直接使用完整月曆，支援新增、編輯、刪除與每天／每週／每月／每年重複行程。',
      '新增「同步 Google 行事曆」設定：支援專屬 .ics 訂閱網址（Life → Google／Apple）、匯入外部 Google iCal 網址、單筆一鍵加到 Google 行事曆，並保留進階 Google OAuth 雙向同步。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.11.0-calendar-feature-note',
    version: '0.11.0',
    publishedOn: '2026-12-26',
    featureKey: 'calendar',
    title: '日曆頁升級為 Life 獨立行事曆＋雙軌 Google 同步',
    changes: <String>[
      '移除日曆頁強制連結 Google OAuth 門檻；活動探索「日曆日期標記」未連結 Google 時自動寫入 Life 行事曆。',
      '支援重複週期設定、行程詳情一鍵加到 Google 行事曆，以及右上角專屬 .ics 訂閱／外部 iCal 匯入管理。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.10.2-security-and-perf-hardening',
    version: '0.10.2',
    publishedOn: '2026-12-26',
    title: '全面資安強化與載入效能最佳化',
    changes: <String>[
      '強化 API 與網站全域資安防護：收斂 CORS 來源白名單、補齊 HTTP 安全標頭、匿名限流記憶體保護與公開欄位最小化。',
      '啟用 API GZip 壓縮、靜態資源長效快取與篩選清單快取，大幅縮短活動、美食優惠與地圖資料載入時間。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.10.1-direct-guest-entry',
    version: '0.10.1',
    publishedOn: '2026-12-26',
    title: '免登入直進活動探索並修復訪客載入',
    changes: <String>[
      '未登入訪問首頁直接進入活動探索（已登入則維持預設進入個人首頁），不再顯示登入歡迎頁。',
      '修復未登入狀態下載入活動與探索地圖資料的驗證門檻。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.10.1-food-discounts-guest-browse',
    version: '0.10.1',
    publishedOn: '2026-12-26',
    featureKey: 'food_discounts',
    title: '美食優惠支援免登入直接瀏覽',
    changes: <String>[
      '修復未登入狀態下載入雙北美食優惠與篩選清單的驗證門檻，訪客可直接瀏覽全部公開優惠。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.10.0-public-guest-discovery',
    version: '0.10.0',
    publishedOn: '2026-12-26',
    title: '支援免登入瀏覽活動、美食優惠與探索地圖',
    changes: <String>[
      '新增「免登入瀏覽活動・美食・地圖」訪客模式，不需登入即可直接探索公開活動、雙北美食優惠與地圖標記。',
      '個人任務、筆記、收藏與行事曆等功能維持需登入保護，並與公開探索服務分層隔離。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.9.0-dedicated-map-and-explore-ux',
    version: '0.9.0',
    publishedOn: '2026-12-07',
    featureKey: 'explore',
    title: '獨立全螢幕「探索地圖」與行動端活動體驗全面升級',
    changes: <String>[
      '新增獨立第一級「探索地圖」頁面（可於個人化釘選至手機底部選單），點選地標即直接於地圖下方顯示懸空地點卡片並支援同場館多活動左右切換。',
      '強化 Web 地圖觸控與點擊體驗：新增觸控防護遮罩、點選地圖空白處自動收合卡片，並將活動與美食進階篩選整合為底部抽屜式面板。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.9.0-food-discounts-mobile-ux',
    version: '0.9.0',
    publishedOn: '2026-12-07',
    featureKey: 'food_discounts',
    title: '美食優惠新增一鍵導航與精簡篩選排版',
    changes: <String>[
      '美食優惠卡片新增「Google 導航」與「地圖查看」快捷按鈕，並簡化手機版頂部搜尋與地區篩選佔用高度。',
      '換頁後自動平滑捲回頂部並顯示清晰頁碼，桌面版支援雙欄並排瀏覽。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.8.0-activity-map',
    version: '0.8.0',
    publishedOn: '2026-12-04',
    featureKey: 'explore',
    title: '活動探索新增 Google 地圖檢視',
    changes: <String>[
      '活動探索支援「列表／地圖」切換，於 Google 地圖標記活動地點、日期、官網與報名連結，並支援「Google 導航」及同場館多活動整合檢視。',
      '明確區分精準場館與行政區概略位置，並將線上／無固定地點活動集中於獨立檢視清單。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.8.0-food-map-layer',
    version: '0.8.0',
    publishedOn: '2026-12-04',
    featureKey: 'food_discounts',
    title: '美食優惠支援地圖切換與活動同圖疊加',
    changes: <String>[
      '雙北美食優惠新增「列表／地圖」檢視切換，支援查看門市位置、優惠期間與一鍵導航。',
      '共用同一張 Google 地圖，支援「台灣活動」與「雙北美食優惠」雙圖層自由開關疊加瀏覽。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.7.4-admin-gemini-model-selector',
    version: '0.7.4',
    publishedOn: '2026-12-02',
    title: '管理中心支援批次 Gemini API 模型清單與切換設定',
    changes: <String>[
      '管理中心「AI 指令」分頁新增可用 Gemini API 模型清單顯示與各批次專用模型切換選單。',
      '強化台灣活動探索來源清單與 HTTP 403/502 異常擷取規範。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.7.3-admin-tabs-and-source-stats',
    version: '0.7.3',
    publishedOn: '2026-12-02',
    title: '管理中心分頁優化與官網來源下載解析追蹤',
    changes: <String>[
      '管理中心整理為「功能開放」、「批次報告」、「AI 指令」三個獨立分頁，操作更精簡清晰。',
      '批次報告新增指定官網抓取與開放資料（ZIP/XLSX/CSV/JSON）下載解析狀況明細。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.7.2-admin-gcp-batch-reports',
    version: '0.7.2',
    publishedOn: '2026-12-02',
    title: '管理中心新增 GCP 每日批次報告與 AI 指令管理',
    changes: <String>[
      '管理中心新增美食優惠與台灣活動之每日 GCP 批次報告（含新增筆數、被阻擋來源與新建議 AI 指令）。',
      '管理中心提供完整 AI 執行指令檢視、一鍵複製與即時微調更新功能。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.7.1-food-home-and-line',
    version: '0.7.1',
    title: '首頁自訂美食優惠與 LINE 助手介接',
    featureKey: 'food_discounts',
    changes: <String>[
      '個人化設定「首頁卡片」新增「美食優惠」，支援排序與勾選顯示。',
      'LINE 助手介接美食優惠，可傳送「美食」、「美食優惠」滑動卡片探索或輸入「查 美食 關鍵字」。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.7.0-food-discounts',
    version: '0.7.0',
    title: '新增雙北美食優惠探索',
    featureKey: 'food_discounts',
    changes: <String>[
      '獨立「美食優惠」頁面，收錄雙北 41 區日常手搖飲與國民美食買一送一及 8 折以下公開來源情報。',
      '支援品類、優惠型態、縣市與行政區篩選，並可查看來源公告或一鍵加入待辦提醒。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.6.1-line-native-capture',
    version: '0.6.1',
    title: 'LINE 記錄操作更快速',
    featureKey: 'line',
    changes: <String>[
      '確認新增改為唯一醒目的橘色按鈕，必要欄位完整時才顯示。',
      '新增「重新開始」，清除尚未送出的 LINE 暫存操作，不影響 Life 正式資料。',
      '待辦、購物、筆記與行程可在 LINE 原生卡片操作，完整內容直接開啟 Life。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.6.0-line-life',
    version: '0.6.0',
    title: 'LINE 生活助手',
    featureKey: 'line',
    changes: <String>[
      '連結帳號後，可從 LINE 留下文字草稿並確認新增生活事項。',
      '支援個人資料查詢，以及 LINE 內的待辦、購物與行程操作。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.5.0-unified-activities',
    version: '0.5.0',
    title: '活動探索整合為全部活動',
    changes: <String>[
      '移除重複的「限時機會」分頁，活動集中在「全部活動」瀏覽。',
      '限額優惠、即將開報與截止提醒改由「更多」篩選快速查看。',
      '保留未驗證活動標示，方便辨識活動來源與確認狀態。',
    ],
  ),
  // 0.4.0 is a candidate until the matching production Hosting SHA passes.
  LifeReleaseNote(
    id: 'web-0.4.0-gmail-radar-compact',
    version: '0.4.0',
    title: 'Gmail 雷達操作更簡潔',
    featureKey: 'gmail_radar',
    changes: <String>[
      '整合掃描選項、收合郵件詳情，已完成與已忽略紀錄可分批查看。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.4.0-life-inbox-multi-actions',
    version: '0.4.0',
    title: '快速新增可拆解多件事項',
    featureKey: 'life_inbox',
    changes: <String>[
      '一句話中的行程、購物和待辦可分開確認後新增。',
      '日期與時間依各筆事項辨識，不會套用到其他事項。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.3.0-release-visibility',
    version: '0.3.0',
    title: '版本提醒更清楚',
    changes: <String>[
      '新增新版可用提示，可選擇何時重新整理。',
      '改善最新消息的未讀狀態與功能開放範圍。',
    ],
  ),
  LifeReleaseNote(
    id: 'web-0.2.0-release-center',
    version: '0.2.0',
    title: '最新消息上線',
    changes: <String>[
      '新增「最新消息」，可以查看 Life Assistant 最近的功能與體驗更新。',
      '增加清楚的版本資訊，方便辨識目前使用的版本。',
    ],
  ),
];

List<int>? _parseVersion(String version) {
  final parts = version.split('.');
  if (parts.length != 3) return null;
  final numbers = parts.map(int.tryParse).toList();
  if (numbers.any((number) => number == null || number < 0)) return null;
  return numbers.cast<int>();
}

bool isReleaseAtLeast(String current, String release) {
  final a = _parseVersion(current);
  final b = _parseVersion(release);
  if (a == null || b == null) return false;
  for (var i = 0; i < 3; i++) {
    if (a[i] != b[i]) return a[i] > b[i];
  }
  return true;
}

LifeReleaseNote? parseBackendReleaseNote(Object? value) {
  if (value is! Map) return null;
  final id = value['id'];
  final title = value['title'];
  final changes = value['changes'];
  final date = value['published_on'];
  final feature = value['feature_key'];
  if (id is! String ||
      !RegExp(r'^backend-[0-9]{8}-[a-z0-9-]+$').hasMatch(id) ||
      title is! String || title.trim().isEmpty || title.length > 80 ||
      date is! String || !RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(date) ||
      changes is! List || changes.isEmpty || changes.length > 3 ||
      changes.any((item) =>
          item is! String || item.trim().isEmpty || item.length > 140) ||
      (feature != null && (feature is! String ||
          !RegExp(r'^[a-z][a-z0-9_]*$').hasMatch(feature)))) {
    return null;
  }
  return LifeReleaseNote(
    id: id,
    title: title,
    changes: changes.cast<String>(),
    publishedOn: date,
    featureKey: feature as String?,
  );
}

/// An API-only fix can be announced when its backend revision goes live.
/// An unreachable API never blocks navigation or bundled release notes.
final backendReleaseNotesProvider = FutureProvider<List<LifeReleaseNote>>((ref) async {
  final payload = await ref.read(platformApiProvider).get('/release-notes');
  final list = payload['notes'];
  if (list is! List) return const <LifeReleaseNote>[];
  return list.map(parseBackendReleaseNote)
      .whereType<LifeReleaseNote>().take(30).toList();
});

List<LifeReleaseNote> releaseNotesFor(
  String version, {
  Map<String, bool>? features,
  List<LifeReleaseNote> backendNotes = const [],
}) {
  final notes = <LifeReleaseNote>[
    ...lifeReleaseNotes.where((note) =>
        note.version != null && isReleaseAtLeast(version, note.version!)),
    ...backendNotes,
  ];
  final seen = <String>{};
  return notes.where((note) =>
      seen.add(note.id) &&
      (note.featureKey == null || features?[note.featureKey] == true)).toList();
}

String get lifeVersionLabel =>
    lifeAppVersion == '開發版' ? '開發版' : 'v$lifeAppVersion';

/// Stable per-visible-content key: if a feature opens after an earlier read,
/// its newly visible entry can still light the unread dot.
String? releaseReadToken(List<LifeReleaseNote> visible) {
  if (visible.isEmpty) return null;
  final ids = visible.map((note) => note.id).toList()..sort();
  return sha256.convert(utf8.encode(ids.join('|'))).toString();
}

String releaseReadStorageKey(String email, {required bool candidate}) {
  final normalized = email.trim().toLowerCase();
  final accountHash = sha256.convert(utf8.encode(normalized)).toString();
  return 'life:release_notes_seen:${candidate ? 'candidate' : 'production'}:$accountHash';
}

bool hasUnreadReleaseNotes(String? email, List<LifeReleaseNote> visible) {
  final token = releaseReadToken(visible);
  if (token == null || email == null || email.trim().isEmpty) return false;
  try {
    return getStoredAppearance(releaseReadStorageKey(
          email, candidate: LifeUiEnvironment.isCandidate)) != token;
  } catch (_) {
    return false;
  }
}

void markReleaseNotesRead(String? email, List<LifeReleaseNote> visible) {
  final token = releaseReadToken(visible);
  if (token == null || email == null || email.trim().isEmpty) return;
  try {
    setStoredAppearance(
      releaseReadStorageKey(email, candidate: LifeUiEnvironment.isCandidate),
      token,
    );
  } catch (_) {
    // Storage restrictions must never block page access.
  }
}

/// Signals that the local unread indicator should rebuild immediately.
final releaseNotesReadRevisionProvider = StateProvider<int>((_) => 0);

