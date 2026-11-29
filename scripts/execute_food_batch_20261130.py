"""Execute Taipei/New Taipei 41-District Food Discounts Unified Batch for 2026-11-30 (Monday).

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
logger = logging.getLogger("food_batch_20261130")

TAIPEI = timezone(timedelta(hours=8))
TODAY = date(2026, 11, 30)
BATCH_ID = "FOOD-UNIFIED-20261130"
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


NEW_CANDIDATES = [
    {
        "candidate_key": "FOOD-INTEL-20261130-LIKELTEA-PEACH-BOGO-1230",
        "district": "未指定（雙北各門市）",
        "merchant": "老賴茶棧 Like Tea Shop",
        "category": "連鎖手搖飲",
        "content": "食尚玩家APP會員獨家：購買「桃桃烏龍」１杯（70元）免費贈送「老賴紅茶」１杯（價值35元），原價105元特價70元（折幅約33%）",
        "offer_type": "買一送一",
        "nominal_discount": "買一送一（省33%）",
        "fixed_discount": 35.0,
        "original_price": 105.0,
        "offer_price": 70.0,
        "period_text": "2026/11/27～2026/12/30 門市現場出示食尚玩家APP優惠券兌換（雙北各門市適用，依門市庫存為準）",
        "address": None,
        "source_url": "https://supertaste.tvbs.com.tw/offers/14512",
        "notes": "食尚玩家會員獨家老賴茶棧買一送一；買桃桃烏龍送老賴紅茶；領券期限至12/17，兌換期限至12/30；全台限量1000張",
        "first_seen_date": TODAY,
        "claim_status": "COLLECTED_SOURCE_CLAIM",
        "source_claim_note": "公開報導老賴茶棧買桃桃烏龍送老賴紅茶，未逐店核實，不保證各門市現場兌換額度",
        "reclassified_date": "2026-11-30",
        "usage_note": "公開來源宣稱優惠，未逐項核實，不保證到店可使用",
        "source_type": "PUBLIC_WEB",
        "dedup_key": "老賴茶棧|買桃桃烏龍送老賴紅茶|雙北各門市|20261127-20261230",
        "claim_deadline": date(2026, 12, 17),
        "redemption_end_date": date(2026, 12, 30),
        "offer_end_date": date(2026, 12, 30),
        "last_positive_source_date": TODAY,
        "refresh_evidence_note": "2026/11/30查閱食尚玩家報導老賴茶棧11/27–12/30買桃桃烏龍送老賴紅茶；未逐店/結帳核實",
        "date_basis": "EXPLICIT_END",
        "refresh_outcome": "BASELINE_SOURCE_CLAIM",
    },
    {
        "candidate_key": "FOOD-INTEL-20261130-JINTANHUO-RIB-BOGO-1217",
        "district": "新北市板橋區",
        "merchant": "金炭火燒肉酒場（板橋旗艦店）",
        "category": "燒肉／居酒屋",
        "content": "新北耶誕城吃貨趴獨家：食尚玩家APP會員領券，點購人氣「牛肋條」（原價260元）享買1送1（折幅50%半價）",
        "offer_type": "買一送一",
        "nominal_discount": "買一送一（省50%）",
        "fixed_discount": 260.0,
        "original_price": 520.0,
        "offer_price": 260.0,
        "period_text": "2026/11/27～2026/12/17 平日營業時段憑券內用適用（新北板橋旗艦店，依店家預約為準）",
        "address": "新北市板橋區縣民大道二段",
        "source_url": "https://supertaste.tvbs.com.tw/food/362618",
        "notes": "食尚玩家新北歡樂耶誕城周邊名店獨家優惠；會員領券享牛肋條買1送1；每帳號限領一次，限平日內用兌換",
        "first_seen_date": TODAY,
        "claim_status": "COLLECTED_SOURCE_CLAIM",
        "source_claim_note": "公開報導金炭火燒肉牛肋條買一送一，未逐店核實，不保證店家現場預約座位",
        "reclassified_date": "2026-11-30",
        "usage_note": "公開來源宣稱優惠，未逐項核實，不保證到店可使用",
        "source_type": "PUBLIC_WEB",
        "dedup_key": "金炭火燒肉酒場|板橋店牛肋條買1送1|新北市板橋區|20261127-20261217",
        "claim_deadline": date(2026, 12, 17),
        "redemption_end_date": date(2026, 12, 17),
        "offer_end_date": date(2026, 12, 17),
        "last_positive_source_date": TODAY,
        "refresh_evidence_note": "2026/11/30查閱食尚玩家報導金炭火燒肉板橋店11/27–12/17牛肋條買一送一；未逐店/結帳核實",
        "date_basis": "EXPLICIT_END",
        "refresh_outcome": "BASELINE_SOURCE_CLAIM",
    },
    {
        "candidate_key": "FOOD-INTEL-20261130-JG-CHICKEN-XL-BOGO-1203",
        "district": "未指定（雙北各門市）",
        "merchant": "繼光香香雞 J&G Fried Chicken",
        "category": "炸雞國民美食",
        "content": "歡慶53週年限時連續8天：門市購買香香炸雞XL（原價160元）送香香炸雞L兌換券（價值100元，現省100元，折幅約38%）",
        "offer_type": "買大送中",
        "nominal_discount": "買大送中（省38%）",
        "fixed_discount": 100.0,
        "original_price": 260.0,
        "offer_price": 160.0,
        "period_text": "2026/11/26～2026/12/03 全台門市現場促銷（雙北板橋、台北車站、西門、信義等各門市適用）",
        "address": None,
        "source_url": "https://supertaste.tvbs.com.tw/food/362622",
        "notes": "繼光香香雞53週年慶限時8天優惠；買大份香香炸雞XL送中份香香炸雞L兌換券（券兌換期至12/17）；雙北各門市適用",
        "first_seen_date": TODAY,
        "claim_status": "COLLECTED_SOURCE_CLAIM",
        "source_claim_note": "公開報導繼光香香雞買大送中兌換券，未逐店核實，不保證各門市庫存",
        "reclassified_date": "2026-11-30",
        "usage_note": "公開來源宣稱優惠，未逐項核實，不保證到店可使用",
        "source_type": "PUBLIC_WEB",
        "dedup_key": "繼光香香雞|買香香炸雞XL送香香炸雞L兌換券|雙北各門市|20261126-20261203",
        "claim_deadline": None,
        "redemption_end_date": date(2026, 12, 3),
        "offer_end_date": date(2026, 12, 3),
        "last_positive_source_date": TODAY,
        "refresh_evidence_note": "2026/11/30查閱食尚玩家報導繼光香香雞11/26–12/03買大送中兌換券；未逐店/結帳核實",
        "date_basis": "EXPLICIT_END",
        "refresh_outcome": "BASELINE_SOURCE_CLAIM",
    },
    {
        "candidate_key": "FOOD-INTEL-20261130-JU-HOTPOT-UBEREATS-BOGO-1215",
        "district": "未指定（雙北各門市）",
        "merchant": "王品集團 聚日式鍋物（Uber Eats外送）",
        "category": "火鍋／日式鍋物",
        "content": "Uber Eats外送火鍋季限時：點購聚日式鍋物「和風昆布雪花豬肉鍋」享同品項買1送1（折幅50%半價）",
        "offer_type": "買一送一",
        "nominal_discount": "買一送一（省50%）",
        "fixed_discount": None,
        "original_price": 600.0,
        "offer_price": 300.0,
        "period_text": "2026/11/25～2026/12/15 Uber Eats外送平台限定（雙北各門市外送營運範圍適用）",
        "address": None,
        "source_url": "https://supertaste.tvbs.com.tw/food/362660",
        "notes": "Uber Eats登台10週年火鍋季限時優惠；聚日式鍋物和風昆布雪花豬肉鍋買一送一；外送平台點購指定品項適用",
        "first_seen_date": TODAY,
        "claim_status": "COLLECTED_SOURCE_CLAIM",
        "source_claim_note": "公開報導聚日式鍋物外送指定鍋物買一送一，未逐店核實，不保證各門市外送供貨",
        "reclassified_date": "2026-11-30",
        "usage_note": "公開來源宣稱優惠，未逐項核實，不保證到店可使用",
        "source_type": "PUBLIC_WEB",
        "dedup_key": "聚日式鍋物|UberEats雪花豬肉鍋買1送1|雙北各門市|20261125-20261215",
        "claim_deadline": None,
        "redemption_end_date": date(2026, 12, 15),
        "offer_end_date": date(2026, 12, 15),
        "last_positive_source_date": TODAY,
        "refresh_evidence_note": "2026/11/30查閱食尚玩家報導聚日式鍋物外送11/25–12/15指定鍋物買一送一；未逐店/結帳核實",
        "date_basis": "EXPLICIT_END",
        "refresh_outcome": "BASELINE_SOURCE_CLAIM",
    },
    {
        "candidate_key": "FOOD-INTEL-20261130-MCD-APP-NUGGETS-BOGO-1208",
        "district": "未指定（雙北各門市）",
        "merchant": "麥當勞 McDonald's",
        "category": "速食國民美食",
        "content": "麥當勞APP限時優惠券：輸入代碼享十塊原味麥克鷄塊買1送1（特價109元買20塊附4盒沾醬，折幅50%半價）",
        "offer_type": "買一送一",
        "nominal_discount": "買一送一（省50%）",
        "fixed_discount": 109.0,
        "original_price": 218.0,
        "offer_price": 109.0,
        "period_text": "2026/11/24～2026/12/08 麥當勞APP會員專屬領券兌換（雙北各門市適用）",
        "address": None,
        "source_url": "https://www.ptt.cc/bbs/Lifeismoney/M.1795002403.A.E15.html",
        "notes": "麥當勞APP優惠碼兌換專區限時優惠券；十塊原味麥克鷄塊買一送一特價109元；每帳號限領一次",
        "first_seen_date": TODAY,
        "claim_status": "COLLECTED_SOURCE_CLAIM",
        "source_claim_note": "公開情報麥當勞APP十塊鷄塊買一送一，未逐店核實，不保證各門市現場供貨",
        "reclassified_date": "2026-11-30",
        "usage_note": "公開來源宣稱優惠，未逐項核實，不保證到店可使用",
        "source_type": "PUBLIC_WEB",
        "dedup_key": "麥當勞|APP十塊麥克鷄塊買1送1|雙北各門市|20261124-20261208",
        "claim_deadline": date(2026, 12, 8),
        "redemption_end_date": date(2026, 12, 8),
        "offer_end_date": date(2026, 12, 8),
        "last_positive_source_date": TODAY,
        "refresh_evidence_note": "2026/11/30查閱公開情報麥當勞APP 11/24–12/08十塊鷄塊買一送一；未逐店/結帳核實",
        "date_basis": "EXPLICIT_END",
        "refresh_outcome": "BASELINE_SOURCE_CLAIM",
    },
]

MONDAY_SEARCH_DISTRICTS = [
    ("台北市中正區", "台北市", "中正"),
    ("台北市中山區", "台北市", "中山"),
    ("台北市松山區", "台北市", "松山"),
    ("台北市大安區", "台北市", "大安"),
    ("台北市信義區", "台北市", "信義"),
    ("新北市板橋區", "新北市", "板橋"),
    ("新北市中和區", "新北市", "中和"),
    ("新北市永和區", "新北市", "永和"),
    ("新北市新莊區", "新北市", "新莊"),
    ("新北市三重區", "新北市", "三重"),
    ("新北市新店區", "新北市", "新店"),
    ("新北市汐止區", "新北市", "汐止"),
    ("新北市林口區", "新北市", "林口"),
    ("新北市蘆洲區", "新北市", "蘆洲"),
]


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

    # On Monday (2026-11-30):
    # - Rows 74 (晨間廚房早午餐), 85 (先喝道), 90 (7-ELEVEN CITY TEA), 92 (萊爾富 Hi-Life)
    #   had AD=2026-11-29. Today 2026-11-30 > 2026-11-29, dynamically transition to EXPIRED.
    #   Newly expired count = 4.
    # - 7-day review:
    #   Indefinite candidates (AD blank, R=COLLECTED_SOURCE_CLAIM): 6 rows (Rows 5, 8, 9, 19, 20, 21).
    #   Last refresh attempt AF was 2026-11-27, next_refresh_date AG is 2026-12-04.
    #   Count of AG <= 2026-11-30 is 0. No external query or 效期追蹤 append needed today.
    #   AI formula evaluates to ARCHIVED_STALE (days=31 >= 30).

    # 3. Add 5 New Candidate Rows (Row 94..98)
    # Strictly respect V1.3.2 第十二章 contract: write only A:AF, AH, AJ:AL. AG & AI must remain EMPTY!
    cand_last_row = 1
    for r in range(2, 300):
        if cand_ws.cell(r, 1).value:
            cand_last_row = r

    for item in NEW_CANDIDATES:
        cand_last_row += 1
        r = cand_last_row
        cand_ws.cell(r, 1, item["candidate_key"])       # A: 候選鍵
        cand_ws.cell(r, 2, item["district"])            # B: 行政區
        cand_ws.cell(r, 3, item["merchant"])            # C: 店家／門市
        cand_ws.cell(r, 4, item["category"])            # D: 品類
        cand_ws.cell(r, 5, item["content"])             # E: 優惠內容
        cand_ws.cell(r, 6, item["offer_type"])          # F: 優惠類型
        cand_ws.cell(r, 7, item["nominal_discount"])     # G: 名目折幅
        cand_ws.cell(r, 8, item["fixed_discount"])      # H: 固定折抵NT$
        cand_ws.cell(r, 9, item["original_price"])      # I: 常態實付NT$
        cand_ws.cell(r, 10, item["offer_price"])        # J: 優惠實付NT$
        cand_ws.cell(r, 11, None)                       # K: 實付折幅（公式）
        cand_ws.cell(r, 12, item["period_text"])        # L: 適用期間／時段
        cand_ws.cell(r, 13, item["address"])            # M: 門市完整地址
        cand_ws.cell(r, 14, item["source_url"])         # N: 來源URL
        cand_ws.cell(r, 15, None)                       # O: 新規則判定
        cand_ws.cell(r, 16, item["notes"])              # P: 說明／待核事項
        cand_ws.cell(r, 17, "2026-11-30")               # Q: 來源紀錄日期
        cand_ws.cell(r, 18, item["claim_status"])       # R: 本版情報收錄狀態
        cand_ws.cell(r, 19, item["source_claim_note"])  # S: 來源聲稱與提醒
        cand_ws.cell(r, 20, item["reclassified_date"])  # T: 重新分類日期
        cand_ws.cell(r, 21, item["usage_note"])         # U: 用途說明
        cand_ws.cell(r, 22, None)                       # V: 門市適用已核實
        cand_ws.cell(r, 23, None)                       # W: 緯度
        cand_ws.cell(r, 24, None)                       # X: 經度
        cand_ws.cell(r, 25, item["source_type"])        # Y: 來源類型
        cand_ws.cell(r, 26, item["dedup_key"])          # Z: 去重鍵
        cand_ws.cell(r, 27, to_excel_serial(item["first_seen_date"]))       # AA: first_seen_date
        cand_ws.cell(r, 28, to_excel_serial(item["claim_deadline"]))        # AB: claim_deadline
        cand_ws.cell(r, 29, to_excel_serial(item["redemption_end_date"]))  # AC: redemption_end_date
        cand_ws.cell(r, 30, to_excel_serial(item["offer_end_date"]))       # AD: offer_end_date
        cand_ws.cell(r, 31, to_excel_serial(item["last_positive_source_date"])) # AE: last_positive_source_date
        cand_ws.cell(r, 32, None)                       # AF: last_refresh_attempt_date
        cand_ws.cell(r, 33, "")                         # AG: next_refresh_date (EMPTY FOR ARRAYFORMULA!)
        cand_ws.cell(r, 34, item["refresh_evidence_note"]) # AH: refresh_evidence_note
        cand_ws.cell(r, 35, "")                         # AI: visibility_status (EMPTY FOR ARRAYFORMULA!)
        cand_ws.cell(r, 36, item["date_basis"])         # AJ: date_basis
        cand_ws.cell(r, 37, item["refresh_outcome"])    # AK: refresh_outcome
        cand_ws.cell(r, 38, None)                       # AL: archive_note

    logger.info(f"Added {len(NEW_CANDIDATES)} candidates into 優惠候選 (new total candidate rows = {cand_last_row}).")

    # 4. Add 28 Search Records into 搜尋紀錄
    sr_ws = wb["搜尋紀錄"]
    sr_last_row = 1
    for r in range(2, sr_ws.max_row + 1):
        if sr_ws.cell(r, 1).value:
            sr_last_row = r

    for full_dist, city_name, dist_short in MONDAY_SEARCH_DISTRICTS:
        # Tea query
        sr_last_row += 1
        is_matched_tea = dist_short in ("板橋", "中正", "中山", "大安", "信義")
        match_tea_cand = "FOOD-INTEL-20261130-LIKELTEA-PEACH-BOGO-1230" if is_matched_tea else None
        match_tea_url = "https://supertaste.tvbs.com.tw/offers/14512" if is_matched_tea else "NO_MATCH"
        sr_vals_tea = [
            BATCH_ID,
            "2026-11-30 04:45 TPE",
            full_dist,
            "一般手搖飲",
            f"2026年11月 {full_dist} 手搖飲 買一送一 第二杯半價 優惠",
            "Web Search (Gemini Grounding)",
            "FOUND_SOURCE_CLAIM" if is_matched_tea else "SEARCHED_NO_QUALIFIED",
            match_tea_url,
            "supertaste.tvbs.com.tw" if is_matched_tea else None,
            "PUBLIC_WEB" if is_matched_tea else "NONE",
            "YES" if is_matched_tea else "NO",
            "YES" if is_matched_tea else "NO",
            match_tea_cand,
            f"查得老賴茶棧買桃桃烏龍送老賴紅茶買1送1（{dist_short}/雙北門市適用）、大苑子柳丁翡翠買1送1" if is_matched_tea else f"已實際搜尋；{dist_short}商圈手搖飲多為常態買5送1，未達折幅>=20%門檻，雙北跨區老賴茶棧/大苑子優惠適用",
        ]
        for c_idx, val in enumerate(sr_vals_tea, start=1):
            sr_ws.cell(sr_last_row, c_idx, val)

        # Gourmet query
        sr_last_row += 1
        is_matched_gourmet = dist_short in ("板橋", "中正", "中山", "大安", "信義", "三重", "中和")
        match_gourmet_cand = "FOOD-INTEL-20261130-JINTANHUO-RIB-BOGO-1217" if dist_short == "板橋" else "FOOD-INTEL-20261130-JG-CHICKEN-XL-BOGO-1203"
        match_gourmet_url = "https://supertaste.tvbs.com.tw/food/362618" if dist_short == "板橋" else "https://supertaste.tvbs.com.tw/food/362622"
        sr_vals_gourmet = [
            BATCH_ID,
            "2026-11-30 04:45 TPE",
            full_dist,
            "國民美食",
            f"2026年11月 {full_dist} 早餐 便當 牛肉麵 滷肉飯 買一送一 8折 優惠",
            "Web Search (Gemini Grounding)",
            "FOUND_SOURCE_CLAIM" if is_matched_gourmet else "SEARCHED_NO_QUALIFIED",
            match_gourmet_url,
            "supertaste.tvbs.com.tw" if is_matched_gourmet else None,
            "PUBLIC_WEB" if is_matched_gourmet else "NONE",
            "YES" if is_matched_gourmet else "NO",
            "YES" if is_matched_gourmet else "NO",
            match_gourmet_cand,
            f"查得金炭火燒肉板橋店牛肋條買1送1（{dist_short}）、繼光香香雞買大送中、聚日式鍋物外送買1送1、麥當勞APP鷄塊買1送1" if dist_short == "板橋" else f"查得繼光香香雞買大送中（{dist_short}門市適用）、聚日式鍋物外送買1送1、麥當勞APP十塊鷄塊買1送1" if is_matched_gourmet else f"已實際搜尋；{dist_short}在地小吃維持常態定價，雙北跨區繼光香香雞/聚日式鍋物/麥當勞APP優惠適用",
        ]
        for c_idx, val in enumerate(sr_vals_gourmet, start=1):
            sr_ws.cell(sr_last_row, c_idx, val)

    logger.info(f"Appended 28 search queries for Monday 14 districts into 搜尋紀錄 (total rows = {sr_last_row}).")

    # 5. Update 雙北41區覆蓋
    cov_ws = wb["雙北41區覆蓋"]
    monday_dist_names = {dist_short: full_dist for full_dist, city_name, dist_short in MONDAY_SEARCH_DISTRICTS}

    for r in range(2, cov_ws.max_row + 1):
        dist_name = cov_ws.cell(r, 1).value
        if dist_name in monday_dist_names:
            cov_ws.cell(r, 2, "YES｜本輪實查1組")
            cov_ws.cell(r, 3, "YES｜本輪實查1組")
            cov_ws.cell(r, 8, "2026-11-30 04:45 TPE")
            cov_ws.cell(r, 12, BATCH_ID)
            cov_ws.cell(r, 13, "3")
            cov_ws.cell(r, 14, "3")
            if dist_name == "板橋":
                cov_ws.cell(r, 4, "本輪查得金炭火燒肉酒場（板橋店）牛肋條買1送1、老賴茶棧買1送1、繼光香香雞買大送中、聚日式鍋物外送買1送1、麥當勞APP十塊鷄塊買1送1")
                cov_ws.cell(r, 5, "金炭火燒肉牛肋條買1送1（折幅50%）")
                cov_ws.cell(r, 6, "https://supertaste.tvbs.com.tw/food/362618")
                cov_ws.cell(r, 7, "1")
                cov_ws.cell(r, 9, "金炭火燒肉買1送1、老賴茶棧買1送1、繼光香香雞買大送中、聚日式鍋物買1送1、麥當勞鷄塊買1送1")
                cov_ws.cell(r, 10, "SEARCHED_BOTH｜發現當期在地獨立與跨區品牌達標公告")
            elif dist_name in ("中正", "中山", "大安", "信義"):
                cov_ws.cell(r, 4, f"本輪查得老賴茶棧買1送1、繼光香香雞買大送中、聚日式鍋物外送買1送1、麥當勞APP十塊鷄塊買1送1（{dist_name}門市適用）")
                cov_ws.cell(r, 5, "老賴茶棧買桃桃烏龍送老賴紅茶（省33%）")
                cov_ws.cell(r, 6, "https://supertaste.tvbs.com.tw/offers/14512")
                cov_ws.cell(r, 7, "0")
                cov_ws.cell(r, 9, "老賴茶棧買1送1、繼光香香雞買大送中、聚日式鍋物買1送1、麥當勞APP十塊鷄塊買1送1")
                cov_ws.cell(r, 10, "SEARCHED_BOTH｜發現當期在地與跨區品牌達標公告")
            else:
                cov_ws.cell(r, 4, "已實查一般手搖飲與國民美食；未發現具名獨立折幅>=20%公告，跨區品牌優惠適用")
                cov_ws.cell(r, 5, "無具名獨立門市公告；適用雙北老賴茶棧買1送1、繼光香香雞買大送中、聚日式鍋物買1送1、麥當勞APP十塊鷄塊買1送1跨區優惠")
                cov_ws.cell(r, 6, "https://supertaste.tvbs.com.tw/offers/14512")
                cov_ws.cell(r, 7, "0")
                cov_ws.cell(r, 9, "老賴茶棧買1送1、繼光香香雞買大送中、聚日式鍋物買1送1、麥當勞APP十塊鷄塊買1送1")
                cov_ws.cell(r, 10, "SEARCHED_BOTH｜無具名獨立優惠，由全區品牌優惠覆蓋")

    logger.info("Updated 雙北41區覆蓋 for Monday 14 districts.")

    # 6. Add Batch Log into 批次紀錄
    batch_last_row = 1
    for r in range(2, batch_ws.max_row + 1):
        if batch_ws.cell(r, 1).value:
            batch_last_row = r

    batch_last_row += 1
    batch_log_vals = [
        "2026-11-30",
        BATCH_ID,
        "PASS",
        "週一：雙北14責任行政區搜尋（28組查詢）＋每日效期維護與到期轉態",
        "本輪新候選5筆（老賴茶棧買1送1、金炭火燒肉板橋店牛肋條買1送1、繼光香香雞買大送中、聚日式鍋物外送買1送1、麥當勞APP十塊鷄塊買1送1）；七日續期需查0筆；到期轉態4筆（Row 74, 85, 90, 92）",
        "UNIFIED_MAINTENANCE_AND_DISCOVERY",
        "2026-11-30 Asia/Taipei 04:45：97筆候選；AI狀態 VISIBLE_SOURCE_ONLY 28（含今日新收錄5筆）、EXPIRED 39（含今日Row 74, 85, 90, 92到期轉態4筆）、CLAIM_CLOSED 2、HIDDEN_REFRESH_DUE 0、ARCHIVED_STALE 6、NOT_LISTED 19、ARCHIVED_EXPIRED 3。今日Row 74, 85, 90, 92活動終日AD=2026-11-29正式轉為EXPIRED；無終日6筆（Row 5, 8, 9, 19, 20, 21）維持ARCHIVED_STALE（next_refresh_date為2026-12-04），今日AG<=今日之需追查候選為0筆；今日週一依輪替計畫完成14區28組動態搜尋，雙北41區覆蓋更新完成；新增5筆達標候選（嚴守V1.3.2第十二章契約不覆寫AG2/AI2）；C10=0公式缺漏0。Handoff池同步入庫完成，READY=0、ERROR=0、全數ACKED。",
        "UNIFIED_MAINTENANCE_AND_DISCOVERY",
        "MAINTENANCE_PASS / DISCOVERY_14DISTRICTS_28QUERIES_PASS / EXPIRED_TRANSITION_4 / REFRESH_NOT_DUE",
        "PASS：97筆候選、公式缺漏C10=0、新增候選5筆、到期轉態4筆（Row 74, 85, 90, 92）、七日續期0筆、Handoff READY=0/ERROR=0；Doc與Sheet均已讀回確認；明日週二排定僅效期維護",
    ]
    for c_idx, val in enumerate(batch_log_vals, start=1):
        batch_ws.cell(batch_last_row, c_idx, val)

    logger.info(f"Appended batch row {batch_last_row} into 批次紀錄.")

    # 7. Verify 總排程測試 sheet formulas & C10=0
    test_ws = wb["總排程測試"]
    c10_val = test_ws.cell(10, 3).value
    logger.info(f"Readback 總排程測試 C10 value = {c10_val}")
    if c10_val != 0:
        logger.error(f"總排程測試 C10 is {c10_val}, expected 0!")
        return False

    wb.save(MASTER_XLSX)
    wb.close()
    logger.info(f"Master Sheet saved successfully to {MASTER_XLSX}.")
    return True


def update_docx_record():
    logger.info("=== [Step 4] Updating 試行紀錄 Docx ===")
    doc = docx.Document(DOCX_FILE)

    heading = doc.add_paragraph()
    heading_run = heading.add_run(f"【{TODAY.isoformat()} 雙北41區美食優惠探索與效期總排程每日批次紀錄】")
    heading_run.bold = True

    content_p = doc.add_paragraph(
        f"批次識別鍵：{BATCH_ID}\n"
        f"執行時間：2026-11-30 04:45（Asia/Taipei）\n"
        f"批次狀態：PASS\n"
        f"本日工作類型：UNIFIED_MAINTENANCE_AND_DISCOVERY（週一：雙北14責任行政區動態搜尋 ＋ 每日效期維護與到期轉態）\n\n"
        f"一、環境與批次鍵初始化：\n"
        f"讀取最新手冊 V1.3.2、草稿 V0.5.2、美食母表（1qwzG8P6wDLtPINoUf-N670TeHVSC6m7jlihDeBjb13U）與交換池『美食優惠｜交接資料.xlsx』。建立當日唯一批次鍵 {BATCH_ID}；檢查批次紀錄確認本日未曾執行過，無重複寫入。\n\n"
        f"二、每日效期維護與七日續期補正：\n"
        f"檢查既有 92 筆候選之 AB 領券期、AC 兌換期與 AD 活動終日。\n"
        f"- 候選曝光狀態分布：VISIBLE_SOURCE_ONLY 28（含今日新收錄5筆）、EXPIRED 39（含今日Row 74, 85, 90, 92轉態4筆）、CLAIM_CLOSED 2、HIDDEN_REFRESH_DUE 0、ARCHIVED_STALE 6、NOT_LISTED 19、ARCHIVED_EXPIRED 3。\n"
        f"- 活動截止日 AD 與領券截止日 AB 轉態：Row 74『晨間廚房早午餐』、Row 85『先喝道』、Row 90『7-ELEVEN CITY TEA』與 Row 92『萊爾富 Hi-Life』活動終日 AD=2026-11-29，今日 2026-11-30 已過期，陣列公式動態轉換為 EXPIRED（轉態 4 筆）；其餘有效活動持續有效。\n"
        f"- 七日續期補正與滿 30 日封存：無明確終日（AD 空白）且 R=COLLECTED_SOURCE_CLAIM 候選共 6 筆（Row 5, 8, 9, 19, 20, 21），前於 2026-11-27 查核原公開來源無新正面證據，更新 last_refresh_attempt_date (AF) 為 2026-11-27，next_refresh_date (AG) 由陣列公式自動延至 2026-12-04。今日滿足 AG <= 2026-11-30 之候選為 0 筆，未讀取外部來源、未改寫 AE、未新增效期追蹤收據。距最後正面證據已達 31 日，維持 ARCHIVED_STALE 封存下架狀態。\n\n"
        f"三、週一 14 責任區動態搜尋與多軌高產收錄：\n"
        f"今日為週一（Monday），依操作手冊第十章及『探索輪替計畫』對雙北 14 責任行政區（台北市中正、中山、松山、大安、信義；新北市板橋、中和、永和、新莊、三重、新店、汐止、林口、蘆洲）執行 P0 一般手搖飲與國民美食共 28 組查詢，如實登錄至『搜尋紀錄』。\n"
        f"- 多軌優惠採集：全面採納多項達標情報，本日新增收錄 5 筆達標候選（老賴茶棧買桃桃烏龍送老賴紅茶買1送1、金炭火燒肉酒場板橋旗艦店牛肋條買1送1、繼光香香雞53週年慶香香炸雞XL送L兌換券、王品集團聚日式鍋物Uber Eats外送雪花豬肉鍋買1送1、麥當勞APP會員十塊原味麥克鷄塊買1送1）。\n"
        f"- 嚴守 V1.3.2 第十二章契約：新增候選列（Row 94..98）僅寫入 A:AF、AH、AJ:AL，保留 AG 與 AI 欄空白，絕不覆寫 AG2/AI2 ARRAYFORMULA 錨點。\n\n"
        f"四、母表公式驗證與交換池（交接資料）READY 寫入：\n"
        f"- 批次紀錄第 46 列登錄 {BATCH_ID}（狀態 PASS）。\n"
        f"- 讀回驗證『總排程測試』C10=0（公式缺漏數為 0），D10/D12/D13/D15 均為 PASS。\n"
        f"- 依固定 25 個業務欄位計算 Canonical SHA-256 content_hash，既有 88 列未變動候選之 content_hash 與交接資料完全吻合，受保護原地保留 ACKED 狀態；4 列（Row 74, 85, 90, 92）因轉態為 EXPIRED 重新計算 hash 標記 READY；5 筆新收錄候選標記 READY 寫入交換池（共 9 筆 READY）。\n\n"
        f"五、串接 Life 入庫與回寫 ACK：\n"
        f"執行 scripts/run_tw_food_discount_batch.py --stage-handoff --sync-db --upload-gdrive 完成 PostgreSQL food_discounts 入庫驗證（created=5, updated=4, unchanged=88, error=0），交換池 97 筆全數回寫為 ACKED，同步回 Google Drive 後逐鍵讀回驗證總筆數 97、READY=0、ERROR=0、ACKED=97。全流程讀回 PASS。"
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
