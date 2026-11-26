"""Step 3: validate extracted data and write docs/data/menus.json (+ daily archive).

This is the trust boundary: whatever Claude returned is checked and normalised
here, so the website only ever sees clean, predictable JSON.

Several runs per day are merged: restaurants not processed in a run keep today's
earlier entry, and a menu found earlier today is never replaced by a worse result.
"""
from __future__ import annotations

import re
from datetime import timedelta

from common import (ARCHIVE_DIR, EXTRACTED_FILE, MANIFEST_FILE, MENUS_FILE, WEEKDAYS_DE, load_restaurants, log,
                    now, read_json, today, write_json)

ARCHIVE_DAYS = 90
SCHEMA_VERSION = 2


def clean_text(value, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def clean_price(value) -> str:
    """'CHF 14.5' / '14,50' / '14.–' -> '14.50'. Unknown -> ''."""
    s = str(value or "").replace(",", ".").replace("–", "").replace("—", "")
    m = re.search(r"\d+(?:\.\d{1,2})?", s)
    if not m:
        return ""
    num = float(m.group())
    if not 0 < num < 200:  # guard against nonsense like years or phone numbers
        return ""
    return f"{num:.2f}"


def clean_items(raw_items) -> list[dict]:
    items = []
    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        name = clean_text(raw.get("name"), 120)
        if not name:
            continue
        if name.isupper():  # some sources shout; the design relies on sentence case
            name = name.capitalize()
        desc = clean_text(raw.get("description"), 400)
        if desc:
            desc = desc[0].upper() + desc[1:]
        items.append({
            "name": name,
            "description": desc,
            "price": clean_price(raw.get("price")),
            "category": clean_text(raw.get("category"), 60),
            "vegi": bool(raw.get("vegi")),
        })
    return items


def previous_today() -> dict:
    """Entries already published for today (from an earlier run), else {}."""
    prev = read_json(MENUS_FILE, None)
    if prev and prev.get("date") == today().isoformat():
        return prev.get("restaurants", {})
    return {}


def run(only: set[str] | None = None) -> dict:
    """only: restaurants processed in this run; all others keep today's earlier entry."""
    d = today()
    stamp = now().isoformat(timespec="seconds")
    manifest = read_json(MANIFEST_FILE, {"restaurants": {}})["restaurants"]
    extracted = read_json(EXTRACTED_FILE, {})
    previous = previous_today()

    out = {
        "schema": SCHEMA_VERSION,
        "date": d.isoformat(),
        "weekday": WEEKDAYS_DE[d.weekday()],
        "generated_at": stamp,
        "restaurants": {},
    }
    for r in load_restaurants():
        rid = r["id"]
        if (r.get("source") or {}).get("type", "none") == "none":
            out["restaurants"][rid] = {"status": "no_source"}
            continue
        prev = previous.get(rid)
        m = manifest.get(rid) if (only is None or rid in only) else None
        if not m:
            # not processed in this run (--only / --retry-missing): keep what today already has
            out["restaurants"][rid] = prev or {"status": "fetch_failed", "error": "not fetched today"}
            continue
        if m["status"] != "ok":
            entry = {"status": "fetch_failed", "error": m.get("error", "")}
        else:
            x = extracted.get(rid) or {"status": "extract_failed", "error": "no extraction result"}
            entry = {"status": x["status"], "source_urls": m.get("source_urls", [])}
            if x["status"] == "ok":
                entry["items"] = clean_items(x.get("items"))
                if not entry["items"]:
                    entry["status"] = "no_menu_today"
            if x.get("note"):
                entry["note"] = clean_text(x["note"], 200)
            if x.get("error"):
                entry["error"] = clean_text(x["error"], 300)
        entry["checked_at"] = stamp

        # Never replace a menu found earlier today with a worse result from a later run
        # (site hiccup, Claude timeout, page already switched to tomorrow, ...).
        if prev and prev.get("status") == "ok" and entry["status"] != "ok":
            log.info("keep %-16s earlier result from today (this run: %s)", rid, entry["status"])
            entry = prev
        out["restaurants"][rid] = entry

    counts = {}
    for e in out["restaurants"].values():
        counts[e["status"]] = counts.get(e["status"], 0) + 1
    log.info("build: %s", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))

    write_json(MENUS_FILE, out)
    write_json(ARCHIVE_DIR / f"{d.isoformat()}.json", out)
    prune_archive()
    return out


def prune_archive() -> None:
    cutoff = (today() - timedelta(days=ARCHIVE_DAYS)).isoformat()
    for f in ARCHIVE_DIR.glob("*.json"):
        if f.stem < cutoff:
            f.unlink()
            log.info("pruned archive %s", f.name)


if __name__ == "__main__":
    from common import setup_logging

    setup_logging()
    run()
