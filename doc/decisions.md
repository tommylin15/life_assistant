# life_assistant — Current Confirmed Decisions (Updated 2026-12-26)

本文件僅保留現行已核准方向；歷史決策見 [archive](archive/decisions_through_2026-10-10.md)。實作狀態以 GitHub main 和 runtime evidence 為準，最高規則見 [PROJECT_RULES](PROJECT_RULES.md)。

## 2026-12-26｜對外開放、資安與效能基線決策

- **獨立公開 OAuth 專案（保留原網址）**：Life 對外開放改由獨立 GCP 專案 `life-assistant-oauth-2026`（`In Production`）提供 Google 登入，保留 `https://gen-lang-client-0593591102.web.app`；原專案 `gen-lang-client-0593591102` 維持 `Testing`，確保 Janus 不對外開放。Secret Manager `life-assistant-bundle` 採乾淨 JSON 格式（v13 起）並配置獨立 `GOOGLE_TOKEN_ENCRYPTION_KEY`。
- **三層權限分流與免登入直進**：公開唯讀探索（活動、美食優惠、地圖）免登入直接瀏覽，不再於首頁顯示強制登入歡迎頁；個人資料與寫入操作一律需登入並依 `user_sub` 隔離；管理與高敏整合維持 Owner 專屬。
- **全面優先走台灣代理（`TW_PROXY`）**：活動與美食爬蟲統一設定 `TW_PROXY_FORCE_ALL=1`，遇非白名單回傳 `400 target_not_allowed` 時安全退回直連，並維護 `services/tw_activity_proxy` 來源白名單。
- **VM `rclone` 獨立憑證與原生 Google Sheet 寫回守則**：VM 端 `rclone-gdrive.service` 改用原專案獨立 Desktop OAuth Client；所有自動化腳本嚴禁直接透過 FUSE 掛載點讀寫原生 Google Sheet，一律改用 `rclone copy --drive-export-formats xlsx` 與 `rclone copyto --drive-import-formats xlsx` 並做寫後讀回驗證。
- **Forward-Only 發布選項**：當舊版 Secret（如 v11）已停用時，V3 Release 支援 `skip_rollback_drill=true` 執行向前發布，避免因回滾演練引用已停用 Secret 而誤報失敗。
- **Life 獨立行事曆＋雙軌 Google 同步（免紅字優先）**：所有登入用戶預設使用 Life 內建獨立行事曆（`life_calendar_events`，依 `user_sub` 隔離，支援全天／時段與基本重複週期），並提供零 OAuth 紅字同步（專屬可撤銷 `.ics` 訂閱網址、外部 Google iCal 匯入、單筆一鍵加到 Google 行事曆）；既有 Google Calendar OAuth 保留為進階雙向同步選項，確保一般用戶登入僅請求 `openid email profile`、零未驗證紅字。
- **資安與效能基線**：FastAPI 採明確 CORS 來源白名單、全域安全標頭、有界記憶體限流器、匿名 `handoff_details` 公開欄位過濾、GZip 壓縮與 60 秒篩選器 TTL 快取；Firebase Hosting 套用全域安全標頭與靜態資源長效 `immutable` 快取。

## 平台與邊界

- Firebase Hosting → Flutter Web/PWA → Cloud Run FastAPI → PostgreSQL；不破壞已有 SQLite／PostgreSQL 個人資料。
- Life 專案負責 Data、UI、API、Execution、Integration、自己的 Bridge/MCP、權限與 audit；通用 Agent reasoning 由 omniAgent 負責。
- Google 個人資料依帳號獨立 OAuth 與授權；GitHub Actions V3 → public GHCR digest → Cloud Run candidate → gated Firebase Hosting。正式 release 需獨立驗收。

## 活動來源與使用者功能

- **2026-11-01 雙北 41 區美食優惠探索正式納管、Life 獨立功能與 VM 獨立排程決策**：
  使用者明確指示將原位於 Google Drive `life_assistantGPT/美食優惠探索｜試行/` 之雙北 41 區美食優惠探索正式納入 `life_assistant` 主線，並於 Life 建立獨立功能 **「美食優惠」**（feature_key: `food_discounts`、路由 `/more/food-discounts`、PostgreSQL 獨立資料表 `food_discounts`，不與 `curated_activities` 台灣活動探索混用）。於目前 VM 建立獨立的 Linux systemd 系統排程（`tw-food-discount-discovery.timer`，Asia/Taipei 每日 04:45 喚醒，即 UTC 20:45，設定 `After=tw-activity-discovery.service` 緊接在台灣活動探索批次之後執行），每日執行效期維護與 7 日無終日來源追查補正，週一／三／五依《探索輪替計畫》分批搜尋 14/14/13 區 P0 手搖飲與國民美食，寫回試算表（保護 `AG2`/`AI2` 陣列公式錨點且核驗 `C10=0`）後同步匯入 Life PostgreSQL。詳見 [美食優惠探索正式規格](food_discounts_spec.md)。

- **2026-10-30 台灣活動探索納入 Google Search 智慧語意補漏決策**：
  使用者指示為解決 A/B 類固定站點改版、反爬阻擋或特定縣市/主題盲區導致活動遺漏的問題，正式將 Google Search（`search_web`）納入每日探索批次 SOP。由 Agent 自行根據滾動 7 日「五區九主題」與滾動 14 日「22 縣市」最新缺口統計，自適應推導高品質自然語言搜尋語意（涵蓋親子、農遊、展演、市集、地方節慶與特定弱勢縣市），並定位至具名官方公告或報名單頁（如 BeClass 單頁、ACCUPASS、KKTIX 等）。搜尋結果仍須經 03 完整主辦與日期核證、04 穩定鍵去重入池，嚴禁以搜尋摘要直接作為最終證據。

- **2026-10-26 台灣活動探索排程整併為 Linux systemd 系統排程決策**：
  使用者確認將原本分散在 GAS 快照 (04:30)、外部 AI 探索 (06:00) 與 GAS 觸發 Cloud Run 入庫 (07:30) 的三段分離式排程，整合為由目前 VM 的 Linux 系統級排程（`systemd timer: tw-activity-discovery.timer`，Asia/Taipei 每日 04:00 喚醒，即 UTC 20:00）單一入口啟動，非互動調用 Antigravity CLI (`agy`) 搭載 `Gemini 3.8 Flash (Medium)` 模型。排程獨立於任何對話視窗，依 SOP 循序完成：01快照驗證 → 02全面探索與二輪補漏 → 03候選核證 → 04精選池入池與交接表 READY 輸出 → 04.5 串行觸發 Life 匯入器完成 PostgreSQL 入庫與 ACKED 回寫 → 05回寫統計表與 YYYY-MM-DD.log 結報。停用外部舊 06:00 探索排程與 GAS 07:30 定時觸發器，維持交接表與精選池單一寫入者（Single-Writer）原則。

- **2026-10-12 交接缺值規則（現行，優先於早期『已核證才交接』的敘述）**：`verified_at_tpe` 一律選填，來源未能提供可靠核證時間時保留空白；Life Pydantic 接收為 `None`／持久化 JSON `null`，不可由發現日、交接更新時間或匯入時間補造。來源網址、穩定 `event_key/content_hash`、具名活動與有據活動日／開報節點仍必須具備，待核證據須寫 `evidence_summary`；成功入庫與版本回執門檻不放寬。只有提供核證時間時才驗證 ISO 8601 台北 +08:00 時區。

- 唯一預設交接：ChatGPT 探索／核證 → Drive 精選池 → 獨立交接 Sheet → Life 每日 GCP Job 依永久 event_key/content_hash PostgreSQL 去重、DB commit 後版本一致 ACKED/ERROR。Life 不重啟 crawler、舊 Queue/claim/lease、第二輪 AI；既有 direct API/舊資料留相容。Job／正式 E2E 狀態仍需驗證。[資料契約](curated_sheet_job_ingestion.md)
- **2026-10-16 活動 UX 決策，取代雙入口**：使用者只保留「活動探索」一個導覽／首頁入口，內含「全部活動／限時機會／已收藏」三模式；後端兩種原有 query entry 及 rollout 保留、每主活動僅一張卡片、穩定 parent key 與跨分頁去重。舊 URL 和個人偏好 events/opportunities 相容轉入 explore，不搬移或刪除使用者資料。星等仍全部隱藏。
- 進頁 server-side 依各入口時間接近程度載入 **5 個主活動群組**，再看 **10 筆**；提供「最新收錄」（首次入庫時間）、符合時間語意的一鍵速查、中文一般搜尋（標題／主辦／地點／現有活動摘要）、地區固定映射及精簡篩選；不做 GPS／AI 搜尋。未核實資訊仍顯示未知，不自行推論名額與日期。
- **只保留三個個人操作**：收藏（兩入口共用已收藏篩選）、建立待辦、日曆日期標記。兩者要與現有 Task／Google Calendar 相容並把可靠活動網址帶入；在待辦頁和 Life 日曆頁都能點「前往網址」開活動。日曆資訊標記是全天 transparent、不占 busy、不自動提醒；不能把未知報名或活動日期寫成假時間。
- 活動權限由既有 admin rollout 管理；個人收藏／待辦／日曆依帳號隔離，使用者自行選擇，不自動建立行事曆／待辦、通知／代報名；早期追蹤、預警、確定參與和旅遊候選不再是本期 UI 要求，舊資料/API 先留兼容。**唯一詳細且具待辦與日曆相容性差異的規格**：[活動 UX V3](curated_activity_user_features.md)。

## 管理與現況

- 管理員只管共用精選活動、功能 rollout、Life 內部 Drive AI Provider，不代替使用者操作私人 Google 資料；使用者可設定導覽與首頁卡片。
- 上述 UX V3 為**產品規格**而非已完成程式；工作清單看 [TODO](todo.md)，實際 release/runtime 看 [CURRENT_STATE](CURRENT_STATE.md)。不因文件完成宣稱產品驗收 PASS。
