"""Cloud Run Job CLI 入口：雙北 41 區美食優惠 DB-First 每日批次。"""
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.food_discount_gcp_batch import run_food_discount_gcp_batch  # noqa: E402
from scripts._gcp_batch_cli import run_batch_entrypoint  # noqa: E402


def main() -> int:
    return run_batch_entrypoint(
        "執行雙北 41 區美食優惠 GCP DB-First 批次",
        run_food_discount_gcp_batch,
    )


if __name__ == "__main__":
    raise SystemExit(main())
