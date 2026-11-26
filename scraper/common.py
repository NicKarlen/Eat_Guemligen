"""Shared paths, config loading and logging for the daily menu pipeline."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "docs"
DATA_DIR = SITE_DIR / "data"
ARCHIVE_DIR = DATA_DIR / "archive"
RESTAURANTS_FILE = DATA_DIR / "restaurants.json"
MENUS_FILE = DATA_DIR / "menus.json"

SCRAPER_DIR = ROOT / "scraper"
WORK_DIR = SCRAPER_DIR / "work"          # raw fetched content, gitignored
LOG_DIR = SCRAPER_DIR / "logs"           # run logs, gitignored
MANIFEST_FILE = WORK_DIR / "manifest.json"
EXTRACTED_FILE = WORK_DIR / "extracted.json"

TZ = ZoneInfo("Europe/Zurich")

WEEKDAYS_DE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]

log = logging.getLogger("eat")


def now() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    """Today in Zurich. EAT_DATE=YYYY-MM-DD overrides it for testing/backfills."""
    override = os.environ.get("EAT_DATE")
    return date.fromisoformat(override) if override else now().date()


def load_restaurants() -> list[dict]:
    with RESTAURANTS_FILE.open(encoding="utf-8") as f:
        return json.load(f)["restaurants"]


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp.replace(path)


def setup_logging(day: date | None = None) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logfile = LOG_DIR / f"{(day or today()).isoformat()}.log"
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    fh = logging.FileHandler(logfile, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    # Windows consoles default to cp1252; make sure umlauts don't crash logging.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    return logfile
