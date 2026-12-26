# Life — Current Approved Product Architecture (Updated 2026-12-26)

**產品方向 APPROVED；部署及使用者功能以 current GitHub source / runtime 為準。** 具體最新證據請看 [CURRENT_STATE](CURRENT_STATE.md)（舊版 2026-10-10 驗收紀錄已歸檔於 [doc/archive](archive/README.md)）。

## 2026-12-26｜對外開放三層權限架構與獨立 OAuth 邊界

- **獨立公開 OAuth 專案**：Life 正式對外使用獨立 GCP 專案 `life-assistant-oauth-2026`（`In Production`，僅 `openid`/`email`/`profile`），同時保留原正式網址 `https://gen-lang-client-0593591102.web.app` 與 Staging `https://life-assistant-v3-stage-tl15.web.app`；原專案 `gen-lang-client-0593591102` 維持 `Testing` 以保護 Janus。
- **三層服務分流**：
  1. **免登入公開唯讀（Guest）**：活動探索（`/more/explore`）、雙北美食優惠（`/more/food-discounts`）、探索地圖（`/more/map`）。未登入直進 `/more/explore`，匿名 API 受每 IP 速率限制（預設 60 req/min，含記憶體上限防護）、公開欄位白名單過濾與 60 秒快取控制。
  2. **一般登入個人空間（Authenticated）**：今日首頁（`/today`）、待辦、專案、筆記、習慣、購物清單、活動收藏/日曆標記、個人化設定。所有個人資料嚴格依 `user_sub` 隔離。
  3. **Owner 專屬管理（Owner Only）**：功能 Rollout 管理、批次報表、地圖座標回補、Drive/Gmail/LINE 整合。
- **每日自動化探索與台灣代理**：本機 VM 以兩個獨立 Linux `systemd` timer 串行執行台灣活動探索（04:00 TPE）與雙北美食優惠探索（04:45 TPE），統一透過台灣出口代理 `TW_PROXY`（Cloud Run `tw-activity-proxy`，白名單含文化部、觀光署、TVBS 食尚玩家、PTT 等）抓取並同步至 PostgreSQL。

## 系統與責任邊界

Firebase Hosting → Flutter Web/PWA → Cloud Run FastAPI → PostgreSQL。Life 負責 Data + UI + API + Execution + Integration，不是通用 Agent reasoning 系統。

最新核准入口：**ChatGPT 探索／核證 → Drive 精選池 → [獨立交接 Sheet](https://docs.google.com/spreadsheets/d/1OZdQPmypZ1zwB65K4oQOr3VBGP2GAFMmBnZsqAW5ob4/edit) → Life 每日 GCP Job → 單一 PostgreSQL curated pool**；Life 不做來源爬蟲、舊 Queue 或第二次 AI。既有 direct batch API 尚是相容 source 實作，不能冒充新 Job 已部署。唯一輸入規格：[Sheet Job 交接契約](curated_sheet_job_ingestion.md)；[現有 API](free_events_candidate_ingestion_contract.md) 作相容對照。

## 使用者產品（活動 UX V3，2026-10-11）

**唯一正式細節規格：[活動 UX V3](curated_activity_user_features.md)**。前端統一只有「活動探索」一個活動導覽入口，內有「全部活動／限時機會／已收藏」三種視角，單一精選池，舊入口及個人偏好保留相容並去重；無使用者星等顯示／排序／篩選。各入口預設從 PostgreSQL 查 5 個主活動群組，續看 10 個，支援最新收錄、時間速查、一般搜尋與少量篩選。使用者僅能自行選擇收藏、建立既有 Task、Google Calendar 活動日期標記。**Task 與 Life 日曆都要可從既有項目直接點「前往網址」**；日曆標記是全天 transparent、不占 busy。這些是核准 UX，不等於已實作或部署，現況見 [CURRENT_STATE](CURRENT_STATE.md)，工項見 [TODO](todo.md)。

## 管理端與個人化

- Life admin：精選資料與錯誤、系統健康、內部 Life Drive AI Provider 策略、feature rollout。不可閱讀他人 Google Drive 文件、OAuth secret 或替他人建立私人物件。
- 個人：Google OAuth / Drive AI consent、手機底部／桌面左側導覽及排序、首頁卡片與提醒偏好；個人記錄依帳號隔離。保持 Material 3 responsive UI。
- ChatGPT 的活動探索和獨立 Google Drive 優惠研究不屬 Life 內部 Drive AI Provider；互不改動。
- **2026-11-01 雙北 41 區美食優惠探索正式納管**：在 Life 建立獨立功能「美食優惠」（`food_discounts`，路由 `/more/food-discounts`、PostgreSQL `food_discounts` 資料表），並於 VM 設立獨立排程 `tw-food-discount-discovery.timer`（每日 04:45 Asia/Taipei，緊接於台灣活動探索批次之後），詳見 [美食優惠正式規格](food_discounts_spec.md)。

## Implementation ≠ release

現有 GitHub main 已有 curated API/資料模型、帳號隔離 action、活動探索統一入口及 Task/Google Calendar 來源寫入；2026-10-16 的整合 UI 源碼已提交但新 SHA 的 CI、正式 staging 與 runtime 仍須逐層驗證。源碼、CI、staging 與 production E2E 各自判定，不以本文件宣稱完成。

## 導覽與筆記 UX（2026-10-12，main source；實際部署另驗）

- App 全寬度均保留固定 4 格底部捷徑：首頁固定，另外 3 格按個人 pin 順序選擇；獨立左側全部功能列表透過抽屜選單開啟，桌面亦可固定 Rail，兩者與底部捷徑同時存在，不再互斥。左側功能排序沿用個人 `more_order`，不足部分保留現有可用功能；版面設定與 pin 持續保存在原有帳號偏好。
- 筆記未輸入標題可儲存，後端與 Flutter 顯示以第一句（合理長度）或前 10 字產生標題；無內容以「未命名筆記」代替。標題若明確輸入則優先採用。
- 筆記分類使用獨立 nullable `notes.category` 與無破壞性 Alembic `20261012_0017`，既有未指定分類視作「未分類」，不混用現有專案或標籤。寬螢幕分類顯示於筆記左欄；窄螢幕由分類按鈕開啟；編輯或筆記選單均可重分類。
- 筆記卡片辨識 https/http URL 並供外開，Markdown 預覽中的外部連結亦可點擊。限定安全 URL scheme；不自動抓取目標網頁。
- 這是**已提交 source** 的產品約定，不能推定新版已部署或資料庫已升級；CI、固定 staging、正式流量、實際 PostgreSQL readback 依各次 SHA 分別標 PASS／FAIL／NOT VERIFIED。


## 2026-10-12｜最新導覽／五風格決策

本節取代上節中「左側仍含首頁／更多」的舊描述；完整規格唯一入口：[導覽與個人化 V2](life_navigation_personalization_v2.md)。新版左側僅三種用途群組，首頁只留底部四快捷第一格，個人化固定側欄底部；Google 授權在個人化「服務連結」，Drive 智能整理仍是業務功能入口。「自訂首頁」按鈕、More 重複列表、手動導覽模式選項取消。兩款新增風格：動畫風格（不用日系動漫人物或外部插畫）與粉紅泡泡，合計五款；Drive AI 個人同意設定暫不開放，不代表自動同意文件 AI 分析。舊路由及 `more_order` 個人偏好保留相容。

新 SHA 應分別通過 Flutter、CI、固定 staging 和 runtime readback，未完成不得自稱 DONE。

## 2026-10-16｜規劃中：生活收件匣＋快速新增（非已實作）

獨立核准的產品設計入口：[Life Inbox V1](life_inbox_quick_capture_spec.md) 和 [Life Inbox AI 工程指示](life_inbox_ai_developer_instructions.md)。對應 Firebase Hosting → Flutter → FastAPI → PostgreSQL，沿用既有 Notes/Task/Shopping/Google Calendar，結構化 AI 理解只經 Life → omniAgent Gateway → Gemini；Python 規則優先，明確確認後才寫入。筆記網址只提示可選擇文章擷取摘要，沒有點選不發出網頁擷取／摘要請求。

管理端將沿用 FeatureRollout，新增 life_inbox 旗標，必須預設 beta/owner，後台可選是否 enabled/all 開放一般使用者；搭配 auth route allowlist、所有新 API 的 server-side gate、目的 API 的 ownership／Google scopes。此為**設計要求而非目前已上線功能**；目前實作／測試／CI／部署／runtime 均 NOT VERIFIED／NOT STARTED。其餘產品候選仍在 Drive「好點子」暫緩區，不混入本規格。
