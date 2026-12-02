"""Cloud Run Job CLI 入口：台灣官方活動 DB-First 每日批次。"""
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.tw_events_gcp_batch import run_tw_events_gcp_batch  # noqa: E402
from scripts._gcp_batch_cli import run_batch_entrypoint  # noqa: E402


def main() -> int:
    return run_batch_entrypoint(
        "執行台灣官方活動 GCP DB-First 批次",
        run_tw_events_gcp_batch,
    )


if __name__ == "__main__":
    raise SystemExit(main())
