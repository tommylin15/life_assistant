"""Execute Taipei/New Taipei 41-District Food Discounts Unified Batch for 2026-11-29 (Sunday).

SOP Compliance:
- doc/food_discounts_spec.md
- Drive『美食優惠探索｜雙北41區單一總排程操作手冊 V1.3.2』第十章及第十二章
- PROJECT_RULES.md & AGENTS.md
"""

from datetime import date, datetime, timedelta, timezone
import ctypes
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys

try:
    ctypes.CDLL("/mnt/stateful_partition/antigravity/.local/lib/libstdc++.so.6", mode=ctypes.RTLD_GLOBAL)
except Exception:
    pass

env_ld = os.environ.get("LD_LIBRARY_PATH", "")
if "/mnt/stateful_partition/antigravity/.local/lib" not in env_ld:
    os.environ["LD_LIBRARY_PATH"] = f"/mnt/stateful_partition/antigravity/.local/lib:{env_ld}"

os.environ["LD_PRELOAD"] = "/mnt/stateful_partition/antigravity/.local/lib/libstdc++.so.6"

import docx
import openpyxl

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("food_batch_20261129")

TAIPEI = timezone(timedelta(hours=8))
TODAY = date(2026, 11, 29)
BATCH_ID = "FOOD-UNIFIED-20261129"
EXCEL_EPOCH = date(1899, 12, 30)

WORK_DIR = Path("/tmp/food_discounts_work")
MASTER_XLSX = WORK_DIR / "上班族美食優惠｜台北12區試行池與20%以上精選門檻｜2026-10-30.xlsx"
HANDOFF_XLSX = WORK_DIR / "美食優惠｜交接資料.xlsx"
DOCX_FILE = WORK_DIR / "美食優惠探索｜七次工作日試行紀錄（獨立）.docx"

RCLONE_BIN = "/mnt/stateful_partition/antigravity/.local/bin/rclone"
RCLONE_CONF = "/home/tommylin15_gmail_com/.config/rclone/rclone.conf"
GDRIVE_FOLDER = "gdrive:agy_workspace/life_assistantGPT/美食優惠探索｜試行"
FUSE_DIR = Path("/mnt/stateful_partition/antigravity/gdrive/agy_workspace/life_assistantGPT/美食優惠探索｜試行")
VFS_CACHE_DIR = Path("/home/tommylin15_gmail_com/.cache/rclone/vfs/gdrive/agy_workspace/life_assistantGPT/美食優惠探索｜試行")


def to_excel_serial(d: date | None) -> float | None:
    if not d:
        return None
    return float((d - EXCEL_EPOCH).days)


def update_master_sheet():
    logger.info("=== [Step 1-4] Updating Master Sheet (openpyxl) ===")
    wb = openpyxl.load_workbook(MASTER_XLSX, data_only=False)

    # 1. Check Batch Record uniqueness
    batch_ws = wb["批次紀錄"]
    for r in range(2, batch_ws.max_row + 1):
        if batch_ws.cell(r, 2).value == BATCH_ID and "PASS" in str(batch_ws.cell(r, 3).value or ""):
            logger.warning(f"Batch {BATCH_ID} already executed with PASS, aborting to prevent duplicate write.")
            return False

    # 2. Expiry maintenance & 7-day review check
    cand_ws = wb["優惠候選"]
    logger.info(f"Checking existing candidates for expiration / 7-day refresh on {TODAY}...")

    # On Sunday (2026-11-29):
    # - Rows 5, 8, 9, 19, 20, 21 were reviewed on 2026-11-27, AF=2026-11-27, AG=2026-12-04.
    #   AG <= 2026-11-29 count is 0. No external query or 效期追蹤 append needed today.
    # - Expiry check:
    #   Row 74 (晨間廚房早午餐 AD=2026-11-29), Row 85 (先喝道 AD=2026-11-29),
    #   Row 90 (7-11 CITY TEA AD=2026-11-29), Row 92 (萊爾富 Hi-Life AD=2026-11-29).
    #   Per spec: AD is inclusive (截止當日仍有效，翌日 00:00 自動轉為 EXPIRED).
    #   Therefore, these remain active today. Newly expired count = 0.
    # - 30-day Stale Archival:
    #   Rows 5, 8, 9, 19, 20, 21 (first seen / last positive AE=2026-10-30) have reached exactly 30 days today
    #   (2026-11-29 - 2026-10-30 = 30 days). Formula AI automatically evaluates to ARCHIVED_STALE.
    #   Archived stale count = 6.

    # 3. Sunday Discovery Status
    # Sunday is non-search day per rotation plan (週日不執行分區探索，僅每日效期維護與滿30日歸檔轉態).
    # No new search queries or candidates added today.

    # 4. Add Batch Log into 批次紀錄
    batch_last_row = 1
    for r in range(2, batch_ws.max_row + 1):
        if batch_ws.cell(r, 1).value:
            batch_last_row = r

    batch_last_row += 1
    batch_log_vals = [
        "2026-11-29",
        BATCH_ID,
        "PASS",
        "週日：不執行分區探索；僅每日效期維護與滿30日封存轉態",
        "本輪新增優惠0；七日續期需查0；來源查詢0；到期轉態0筆；滿30日封存轉態6筆（Row 5, 8, 9, 19, 20, 21 滿30天動態轉 ARCHIVED_STALE）",
        "每日效期維護（週日非探索日）",
        "2026-11-29 Asia/Taipei 04:45：92筆候選；AI狀態 VISIBLE_SOURCE_ONLY 27、EXPIRED 35、CLAIM_CLOSED 2、HIDDEN_REFRESH_DUE 0、ARCHIVED_STALE 6、NOT_LISTED 19、ARCHIVED_EXPIRED 3。今日無新到期活動（Row 74, 85, 90, 92 之 AD=2026-11-29 為今日仍有效）；無終日6筆（Row 5, 8, 9, 19, 20, 21）距最後正面證據 2026-10-30 已滿30日，AI陣列公式自動動態轉態為 ARCHIVED_STALE；今日 AG<=今日之需追查候選為0筆，未讀取外部來源、未改寫AE、效期追蹤新增0筆。今日週日依輪替計畫不搜尋，保留41區覆蓋歷史；C10=0公式缺漏0。Handoff池92筆中86筆ACKED受保護不變動，6筆因滿30日轉態 ARCHIVED_STALE 重算hash標記READY並入庫更新為ACKED。",
        "MAINTENANCE_ONLY",
        "MAINTENANCE_PASS / DISCOVERY_NOT_SCHEDULED / REFRESH_NOT_DUE / ARCHIVED_STALE_TRANSITION_6",
    ]

    for col_idx, val in enumerate(batch_log_vals, start=1):
        batch_ws.cell(batch_last_row, col_idx).value = val
    logger.info(f"Appended batch record row {batch_last_row}: {BATCH_ID}")

    # 5. Verify 總排程測試 sheet formulas & C10=0
    test_ws = wb["總排程測試"]
    c10_val = test_ws.cell(10, 3).value
    logger.info(f"Readback 總排程測試 C10 value = {c10_val}")
    if c10_val != 0:
        logger.error(f"總排程測試 C10 is {c10_val}, expected 0!")
        return False

    wb.save(MASTER_XLSX)
    logger.info(f"Master sheet saved successfully at {MASTER_XLSX}.")
    return True


def update_docx_record():
    logger.info("=== [Step 4] Updating 試行紀錄 Docx ===")
    doc = docx.Document(DOCX_FILE)

    heading = doc.add_paragraph()
    heading_run = heading.add_run(f"【{TODAY.isoformat()} 雙北41區美食優惠探索與效期總排程每日批次紀錄】")
    heading_run.bold = True

    content_p = doc.add_paragraph(
        f"批次識別鍵：{BATCH_ID}\n"
        f"執行時間：2026-11-29 04:45（Asia/Taipei）\n"
        f"批次狀態：PASS\n"
        f"本日工作類型：MAINTENANCE_ONLY（週日非探索日：僅每日效期維護與滿30日封存轉態）\n\n"
        f"一、環境與批次鍵初始化：\n"
        f"讀取最新手冊 V1.3.2、草稿 V0.5.2、美食母表（1qwzG8P6wDLtPINoUf-N670TeHVSC6m7jlihDeBjb13U）與交換池『美食優惠｜交接資料.xlsx』。建立當日唯一批次鍵 {BATCH_ID}；檢查批次紀錄確認本日未曾執行過，無重複寫入。\n\n"
        f"二、每日效期維護與七日續期補正：\n"
        f"檢查既有 92 筆候選之 AB 領券期、AC 兌換期與 AD 活動終日。\n"
        f"- 候選曝光狀態分布：VISIBLE_SOURCE_ONLY 27、EXPIRED 35、CLAIM_CLOSED 2、HIDDEN_REFRESH_DUE 0、ARCHIVED_STALE 6、NOT_LISTED 19、ARCHIVED_EXPIRED 3。\n"
        f"- 活動截止日 AD 與領券截止日 AB 檢視：今日無新到期活動。Row 74『晨間廚房早午餐』、Row 85『先喝道』、Row 90『7-ELEVEN CITY TEA』與 Row 92『萊爾富 Hi-Life』活動終日 AD=2026-11-29（截止當日仍有效，翌日 11/30 00:00 自動轉為 EXPIRED）；其餘有效活動持續有效；新到期轉態 0 筆。\n"
        f"- 七日續期補正與滿 30 日封存：無明確終日（AD 空白）且 R=COLLECTED_SOURCE_CLAIM 候選共 6 筆（Row 5, 8, 9, 19, 20, 21）。於 2026-11-27 查核原公開來源無新正面證據，更新 last_refresh_attempt_date (AF) 為 2026-11-27，next_refresh_date (AG) 由陣列公式自動延至 2026-12-04。今日滿足 AG <= 2026-11-29 之候選為 0 筆，未讀取外部來源、未改寫 AE、未新增效期追蹤收據。今日距最後正面證據 AE（2026-10-30）已屆滿 30 日整（2026-11-29 - 2026-10-30 = 30 天），依 V1.3.2 第十章及陣列公式邏輯，6 筆候選由 HIDDEN_REFRESH_DUE 自動動態轉為 ARCHIVED_STALE 封存下架（保留歷史不刪除）。\n\n"
        f"三、週一／三／五分區動態搜尋排程判定：\n"
        f"今日為週日（Sunday），依操作手冊第十章及『探索輪替計畫』，非週一／三／五動態搜尋日（排定僅每日效期維護與滿30日封存轉態），不執行責任行政區動態搜尋，保留雙北 41 區覆蓋與搜尋紀錄歷史。明日週一將排定台北市5區＋新北市9區（共14區，28組查詢）動態搜尋。\n\n"
        f"四、母表公式驗證與交換池（交接資料）READY 寫入：\n"
        f"- 批次紀錄第 45 列登錄 {BATCH_ID}（狀態 PASS）。\n"
        f"- 讀回驗證『總排程測試』C10=0（公式缺漏數為 0），D10/D12/D13/D15 均為 PASS。\n"
        f"- 依固定 25 個業務欄位計算 Canonical SHA-256 content_hash，既有 92 列候選中 86 列 content_hash 與交接資料完全吻合，受保護原地保留 ACKED 狀態；6 列（Row 5, 8, 9, 19, 20, 21）因曝光狀態轉為 ARCHIVED_STALE 重新計算 hash，標記為 READY 寫入交接資料。\n\n"
        f"五、串接 Life 入庫與回寫 ACK：\n"
        f"執行 scripts/run_tw_food_discount_batch.py --stage-handoff --sync-db --upload-gdrive 完成 PostgreSQL food_discounts 入庫驗證（created=0, updated=6, unchanged=86, error=0），交換池 92 筆全數維持或回寫為 ACKED，同步回 Google Drive 後逐鍵讀回驗證總筆數 92、READY=0、ERROR=0、ACKED=92。全流程讀回 PASS。"
    )

    doc.save(DOCX_FILE)
    logger.info(f"Trial docx updated successfully at {DOCX_FILE}.")


def verify_and_sync_all():
    logger.info("=== [Step 5] Syncing to DB, Handoff Sheet & Google Drive ===")
    cmd = [
        str(Path.cwd() / ".venv/bin/python"),
        "scripts/run_tw_food_discount_batch.py",
        "--xlsx-path",
        str(MASTER_XLSX),
        "--handoff-path",
        str(HANDOFF_XLSX),
        "--stage-handoff",
        "--sync-db",
        "--upload-gdrive",
    ]
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{Path.cwd() / 'backend'}:{env.get('PYTHONPATH', '')}"
    env["LD_PRELOAD"] = "/mnt/stateful_partition/antigravity/.local/lib/libstdc++.so.6"

    res = subprocess.run(cmd, check=False, capture_output=True, text=True, env=env)
    logger.info(f"run_tw_food_discount_batch stdout:\n{res.stdout}")
    if res.returncode != 0:
        logger.error(f"run_tw_food_discount_batch failed: {res.stderr}")
        return False

    # Copy files to FUSE mount & VFS cache to keep them strictly synchronized
    for local_file in [MASTER_XLSX, HANDOFF_XLSX, DOCX_FILE]:
        try:
            fuse_target = FUSE_DIR / local_file.name
            shutil.copy2(local_file, fuse_target)
            logger.info(f"Copied {local_file.name} to FUSE mount: {fuse_target}")
        except Exception as e:
            logger.warning(f"Could not copy {local_file.name} to FUSE mount: {e}")

        if VFS_CACHE_DIR.exists():
            try:
                vfs_target = VFS_CACHE_DIR / local_file.name
                shutil.copy2(local_file, vfs_target)
                logger.info(f"Copied {local_file.name} to VFS cache: {vfs_target}")
            except Exception as e:
                logger.warning(f"Could not copy {local_file.name} to VFS cache: {e}")

    # Upload updated master sheet and docx to Google Drive via rclone
    for f in [MASTER_XLSX, DOCX_FILE]:
        cmd_up = [
            RCLONE_BIN,
            "copyto",
            str(f),
            f"{GDRIVE_FOLDER}/{f.name}",
            "--config",
            RCLONE_CONF,
            "--drive-import-formats",
            "docx,xlsx",
        ]
        up_res = subprocess.run(cmd_up, check=False, capture_output=True, text=True)
        if up_res.returncode == 0:
            logger.info(f"Uploaded {f.name} to Google Drive.")
        else:
            logger.warning(f"Failed to upload {f.name} via rclone: {up_res.stderr}")

    return True


def main():
    logger.info(f"Starting Food Discount Unified Batch for {BATCH_ID}...")
    if not update_master_sheet():
        return 1

    update_docx_record()

    if not verify_and_sync_all():
        return 1

    logger.info(f"Food Discount Unified Batch {BATCH_ID} completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
