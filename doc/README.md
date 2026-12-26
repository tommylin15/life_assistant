## 2026-10-28｜原版 LINE 方案 B 已恢復為優先基線

依 Owner 最新指示，以本對話工作副本的 `api/line.py` 與 `web/line/` 為準。原版 manifest、patch 與 153/15 測試收據已保存於 doc/evidence、doc/archive。保留舊 0023 資料表，以 0024 向前遷移；舊 bridge router 不註冊。現行規格：[LINE B](line_integration_b.md)，設定與真人驗收：[WI](line_integration_b_wi.md)。下方舊「原版未找到／停止線」是歷史查核，已由本次找回證據及 Owner 指示取代。CI／部署／真人整合依當次證據分別判定。

# life_assistant — Documentation index
Updated 2026-12-26 (Asia/Taipei). **GitHub main and runtime evidence govern implementation state; Drive-approved discovery specifications govern exploration design.** Historical documents and older dates never supersede current code/evidence.

| Question | Canonical current reference |
| --- | --- |
| How to develop safely? | [PROJECT_RULES](PROJECT_RULES.md), [AGENTS](../AGENTS.md), [project_boundary](project_boundary.md) |
| What is running/verified? | **[CURRENT_STATE](CURRENT_STATE.md)** |
| What should be worked on next? | **[todo](todo.md)** |
| What could go wrong? | **[Risk register](RISK_REGISTER.md)** |
| What are the product and account rules? | [CURRENT_PRODUCT_ARCHITECTURE](CURRENT_PRODUCT_ARCHITECTURE.md), [decisions](decisions.md), [spec](spec.md) |
| Where is the activity importer contract? | [curated_sheet_job_ingestion](curated_sheet_job_ingestion.md); [exploration/Life boundary](taiwan_free_events_discovery_plan.md) |
| Where is the food discount discovery spec? | **[美食優惠探索正式規格](food_discounts_spec.md)** |
| How will the proposed omniAgent activity explorer integrate? | [Taiwan activity agent integration](taiwan_activity_agent_integration.md) — **design only**, preserves Drive exploration specs and Life importer |
| What do users see/do with activities? | [curated_activity_user_features](curated_activity_user_features.md) |
| How are UI and personal settings designed? | [life_navigation_personalization_v2](life_navigation_personalization_v2.md), [ui_visual_system](ui_visual_system.md), [design_system](design_system.md) |
| How will Life capture free-form text, classify and optionally summarize a URL? | **[Life Inbox / Quick Capture V1 design](life_inbox_quick_capture_spec.md)** and **[AI developer instructions](life_inbox_ai_developer_instructions.md)** — implementation/acceptance status in [CURRENT_STATE](CURRENT_STATE.md). |
| How is LINE Official Account + LIFF Option B integrated? | **[LINE Option B + WI](line_integration_b.md)** — original baseline restored (`api/line.py` + `web/line/`); see [WI](line_integration_b_wi.md). |
| How will manual-only Gmail radar quick scan work? | **[Gmail Smart Radar spec](gmail_smart_radar_spec.md)** / **[Gmail V2 Delivery](gmail_local_v2_delivery.md)** |
| How will full Drive file browsing, preview, editing and moving work? | **[Google Drive File Manager V1](google_drive_file_manager_spec.md)** |
| How is V3 released? | [ci_cd_ghcr_release_policy](ci_cd_ghcr_release_policy.md), [deployment_runbook](deployment_runbook.md), [release_checklist](release_checklist.md) |
| How to test/secure data? | [testing_strategy](testing_strategy.md), [security](security.md), [permissions](permissions.md), [migration_spec](migration_spec.md) |
| Where are prior decisions/acceptances/archived docs? | [archive](archive/README.md), [acceptance](acceptance.md) |

Other domain-specific references remain in this directory and should be opened only for work affecting that domain. Obsolete point-in-time reviews, checkpoints, and legacy pointers (`progress.md`, `phase1_delivery_order.md`, `P0_P1_CONSOLIDATED_ACCEPTANCE_2026-10-10.md`, etc.) have been moved to [archive](archive/README.md). The [direct curated API contract](free_events_candidate_ingestion_contract.md) documents an existing **legacy compatibility path**, not the approved Sheet importer.

**Drive boundary:** only `life_assistantGPT` (`/mnt/stateful_partition/antigravity/gdrive/agy_workspace/life_assistantGPT`) is the approved Drive work area; preserve the six current exploration Markdown specs (README + 01–05), operational sheets, snapshots and append-only daily logs. Historic duplicates are not active instructions.
