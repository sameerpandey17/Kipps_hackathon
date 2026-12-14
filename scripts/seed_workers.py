"""Seed workers from data/seed.csv into Kipps Contacts via bulk_upload_text (§6.3).

Usage:
    python -m scripts.seed_workers
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

from lib.kipps_client import KippsClient

ROOT = Path(__file__).resolve().parent.parent
SEED_CSV = ROOT / "data" / "seed.csv"


def run_seed(client: KippsClient | None = None, csv_path: Path = SEED_CSV) -> dict:
    load_dotenv(ROOT / ".env")
    kc = client or KippsClient()
    csv_text = csv_path.read_text(encoding="utf-8")
    return kc.bulk_upload_csv(csv_text)


if __name__ == "__main__":
    resp = run_seed()
    print(f"Seed workers response: {resp}")
