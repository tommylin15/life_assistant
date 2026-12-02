"""批次探索完整 AI 執行指令定義與資料庫設定讀取。"""
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.batch_report import BatchPromptConfig

BatchType = Literal["food_discounts", "tw_events"]
_SOURCES_JSON_PATH = Path(__file__).resolve().parents[1] / "data" / "tw_official_event_sources.json"


def _load_official_sources_summary_block() -> str:
    """從打包進容器的官網來源清單載入指定探索網站與網址明細，嵌入 AI 指令供檢視與執行參考。"""
    if not _SOURCES_JSON_PATH.exists():
        return "（尚未載入官網來源清單，請以中央文化部、觀光署與各縣市政府官網為主）"
    try:
        data = json.loads(_SOURCES_JSON_PATH.read_text(encoding="utf-8"))
        sources = data.get("sources") or []
        lines = []
        for idx, s in enumerate(sources, 1):
            line = (
                f"{idx}. [{s.get('priority', 'P1')}] {s.get('name', '')} ({s.get('category', '')}): {s.get('url', '')}"
            )
            if s.get("search_note"):
                line += f"（{s['search_note']}）"
            lines.append(line)
        return "\n".join(lines)
    except Exception:
        return "（官網來源清單讀取失敗）"

FOOD_DISCOUNT_DEFAULT_PROMPT = """你現在是「雙北 41 區美食優惠探索與效期總排程」的自動化資料蒐集與驗證代理。
請嚴格遵守以下規範，僅回傳合法的 JSON 陣列（不要附加多餘解釋文字）：

【探索範圍與輪替規則】
1. 探索範圍限定台北市 12 區、新北市 29 區（共 41 區），依每日排定責任行政區分區搜尋：
   - 週一：台北市（中正、中山、松山、大安、信義）、新北市（板橋、中和、永和、新莊、三重、新店、汐止、林口、蘆洲），共 14 區。
   - 週三：台北市（大同、萬華、文山、南港）、新北市（土城、樹林、鶯歌、三峽、淡水、五股、泰山、瑞芳、深坑、八里），共 14 區。
   - 週五：台北市（內湖、士林、北投）、新北市（石碇、坪林、三芝、石門、平溪、雙溪、貢寮、金山、萬里、烏來），共 13 區。
   - 週二、週四、週末：不主動探索新區域，僅執行資料庫效期維護。
2. 優先搜尋對象：品牌連鎖門市、百貨美食街、商圈餐飲、超商/咖啡/手搖飲、在地排隊名店之官方公告或公開活動頁。

【精選門檻與資料真實性規範】
1. 優惠幅度門檻：需具備明確實質折扣（原則上為原價 8 折 / 省 20% 以上，或買一送一、第二件半價以上、明確折抵金額 NTD 折價券）。
2. 嚴禁偽造資料：若來源未標註明確截止日，offer_ends_on / claim_deadline_on 必須填 null，不可自行猜測日期；沒有實體地址則填 null 或「雙北指定門市」。
3. 必須附上可公開驗證的 source_url（優先官網、官方 FB/IG、百貨官網或主流新聞稿）。
4. 類別（category）請對應：手搖飲、國民美食、咖啡甜點、餐飲聚餐。

【JSON 輸出格式】
每筆物件必須包含以下欄位（缺值填 null，金額填數字或 null，日期格式 YYYY-MM-DD）：
- candidate_key: 唯一英文識別鍵（格式如 TPE-DA-20261202-01 或 NTPC-BQ-20261202-01，僅限英數字與 _ . : / -）
- city: "台北市" 或 "新北市"
- district: 含縣市之行政區名，例如 "台北市大安區"、"新北市板橋區"
- merchant: 品牌或店家名稱
- category: "手搖飲" | "國民美食" | "咖啡甜點" | "餐飲聚餐"
- offer_summary: 精簡明確的優惠內容摘要
- offer_type: 例如 "買一送一"、"折扣"、"折價券"、"組合優惠"
- nominal_discount: 例如 "50%"、"7折"、"折30元"
- fixed_discount_ntd: 數字或 null
- original_price_ntd: 數字或 null
- offer_price_ntd: 數字或 null
- period_text: 活動期間原文描述
- address: 適用地址或門市範圍
- source_url: 完整 https:// 來源網址
- notes: 限制條件或補充說明
- claim_deadline_on: "YYYY-MM-DD" 或 null
- redemption_ends_on: "YYYY-MM-DD" 或 null
- offer_ends_on: "YYYY-MM-DD" 或 null
- date_basis: 例如 "EXPLICIT_END_DATE" 或 "NO_END_DATE_7D_REFRESH"
"""

TW_EVENTS_DEFAULT_PROMPT = (
    """你現在是「台灣活動探索與免費／高價值優惠精選」的自動化資料蒐集與驗證代理。
請根據程式抓取之指定網站（含 HTML 網頁與自動下載解析之 ZIP / JSON / CSV / XLSX 開放資料檔案）摘要與 Google 搜尋結果，僅回傳合法的 JSON 陣列（不要附加多餘解釋文字）：

【指定探索網站與開放資料來源清單（每日依此清單透過台灣 Proxy 抓取與下載解析）】
"""
    + _load_official_sources_summary_block()
    + """

【來源阻擋與異常處理規範】
- 若清單中任一網站或開放資料 API 回傳 HTTP 403（如 cloud.culture.tw、media.taiwan.net.tw、ezgo.ardswc.gov.tw 等），請改用 Google 搜尋（例如搭配 site: 語法或搜尋該機關最新活動名稱與『2026 活動』）或改由 data.gov.tw、opendata.culture.tw 頁面摘要擷取活動資訊，不得因單一來源被擋而略過該機關之活動探索。
- 當指定活動專站（如 www.designexpo.org.tw）回傳 HTTP 502 等伺服器暫時性錯誤時，請直接從 Google 搜尋結果中擷取該活動之官方公告、展期與免費入場／優惠資訊，並照常產出結構化活動資料。

【探索範圍、檔案下載解析與篩選標準】
1. 對象：上述指定清單中之中央／地方政府、農會、文化局、觀光署與公開平台活動（展覽、市集、講座、親子體驗、音樂會、贈品兌換、限額報名活動）。
2. 檔案下載與解析：程式已支援自動從上述官網與開放資料入口下載 ZIP / JSON / CSV / XLSX 檔案並於記憶體解析摘要；請優先採信上述官方檔案與原頁擷取結果，並視需要搭配 Google Search 補充主辦方具名活動細節。
3. 嚴禁偽造：沒有明確活動日期、地點、報名截止時間或費用的資訊，必須維持 null 或誠實標註 "unknown"，不可自行推算或編造名額與費用。
4. 重要度（importance_star）僅允許 1、3、5：
   - 5：高價值／大型官方指標活動、免費高價值體驗或明確限額贈禮。
   - 3：一般優質縣市藝文活動、市集、講座。
   - 1：例行性或資訊較精簡之區域活動。
5. 機會類型（opportunity_type）僅允許："一般活動"、"報名"、"限額優惠"。
6. 驗證狀態（verification_status）：若直接來自官網公告且欄位齊全可標註 "pending_review" 或 "verified"，不確定則標註 "unknown"。

【JSON 輸出格式】
每筆物件必須包含以下欄位（日期時間為 ISO8601 +08:00 或 YYYY-MM-DD，缺值填 null）：
- event_key: 唯一英文識別鍵（例如 "TW-TPE-20261202-001"，僅限英數字與 _ . : / -）
- parent_event_key: 同上或主活動鍵
- record_type: "main" | "offer" | "session"
- title: 活動名稱（2~400字）
- city: 縣市名稱（例如 "台北市"、"新北市"、"台中市"）
- district: 行政區或 null
- category: 活動分類（例如 "展覽"、"市集"、"講座"、"親子"、"音樂"、"旅遊觀光"）
- organizer: 主辦單位
- start_at_tpe: "YYYY-MM-DD" 或 "YYYY-MM-DDTHH:MM:SS+08:00" 或 null
- end_at_tpe: "YYYY-MM-DD" 或 "YYYY-MM-DDTHH:MM:SS+08:00" 或 null
- venue: 活動地點
- official_url: 官方活動網址（https://）
- registration_url: 報名網址或 null
- source_url: 資料來源網址或 null
- importance_star: 1 | 3 | 5
- opportunity_type: "一般活動" | "報名" | "限額優惠"
- registration_open_at_tpe: ISO 日期時間或 null
- registration_deadline_at_tpe: ISO 日期時間或 null
- nonrefundable_cost_ntd: 數字或 null（免費填 0）
- refundable_deposit_ntd: 數字或 null
- verified_benefit_ntd: 數字或 null
- eligibility_limit: 資格限制說明或 null
- evidence_summary: 一句話精簡摘要與來源依據（不可為空）
- verification_status: "unknown" | "pending_review" | "verified"
"""
)

BATCH_PROMPT_TITLES: dict[str, str] = {
    "food_discounts": "雙北 41 區美食優惠探索",
    "tw_events": "台灣官方活動探索",
}

DEFAULT_PROMPTS: dict[str, str] = {
    "food_discounts": FOOD_DISCOUNT_DEFAULT_PROMPT,
    "tw_events": TW_EVENTS_DEFAULT_PROMPT,
}


@dataclass(frozen=True)
class ActiveBatchPrompt:
    batch_type: str
    title: str
    version: str
    system_prompt: str
    is_custom: bool
    updated_at: datetime | None
    updated_by: str | None
    ai_model: str | None = None


async def get_active_prompt(db: AsyncSession, batch_type: str) -> ActiveBatchPrompt:
    """讀取資料庫中目前生效的 AI 執行指令與指定模型，若無自訂紀錄則使用內建預設。"""
    if batch_type not in DEFAULT_PROMPTS:
        raise ValueError(f"unsupported_batch_type:{batch_type}")

    row = await db.scalar(
        select(BatchPromptConfig).where(BatchPromptConfig.batch_type == batch_type)
    )
    if row is not None and row.system_prompt.strip():
        chosen_model = (row.ai_model or "").strip() or None
        return ActiveBatchPrompt(
            batch_type=batch_type,
            title=BATCH_PROMPT_TITLES[batch_type],
            version=row.version,
            system_prompt=row.system_prompt,
            is_custom=True,
            updated_at=row.updated_at,
            updated_by=row.updated_by,
            ai_model=chosen_model,
        )

    return ActiveBatchPrompt(
        batch_type=batch_type,
        title=BATCH_PROMPT_TITLES[batch_type],
        version="default-v1",
        system_prompt=DEFAULT_PROMPTS[batch_type],
        is_custom=False,
        updated_at=None,
        updated_by=None,
        ai_model=None,
    )
