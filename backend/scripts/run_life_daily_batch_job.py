"""Cloud Run Job 單一統一 CLI 入口：依序執行台灣官方活動與雙北美食優惠每日批次。"""
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.food_discount_gcp_batch import run_food_discount_gcp_batch  # noqa: E402
from app.services.tw_events_gcp_batch import run_tw_events_gcp_batch  # noqa: E402
from scripts._gcp_batch_cli import run_combined_batch_entrypoint  # noqa: E402


def main() -> int:
    return run_combined_batch_entrypoint(
        "執行 Life Assistant 單一每日批次（台灣活動 + 雙北美食優惠）",
        [
            ("tw_events", run_tw_events_gcp_batch),
            ("food_discounts", run_food_discount_gcp_batch),
        ],
    )


if __name__ == "__main__":
    raise SystemExit(main())
