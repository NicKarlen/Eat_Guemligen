"""Step 2: turn raw content into structured menu items with headless Claude Code.

One `claude -p` call per restaurant. The raw content goes in on stdin, the answer
comes back as JSON on stdout. Claude gets no tools at all (--tools ""), so this
step cannot modify files or run commands; it only reads and answers.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

from common import EXTRACTED_FILE, MANIFEST_FILE, WEEKDAYS_DE, WORK_DIR, log, read_json, today, write_json

MODEL = os.environ.get("EAT_CLAUDE_MODEL", "sonnet")
TIMEOUT_S = int(os.environ.get("EAT_CLAUDE_TIMEOUT", "300"))
PARALLEL = int(os.environ.get("EAT_CLAUDE_PARALLEL", "3"))

PROMPT = """You extract today's lunch menu for one restaurant in Gümligen (Bern, Switzerland).

Today is {weekday}, {date_de} ({date_iso}).
Restaurant: {name}
Source type: {type}
Restaurant-specific hints: {hints}

The raw page content ({type}) is provided on stdin. Find the dishes served TODAY ONLY.

Rules:
- Only dishes for today's date/weekday. Ignore other days, the permanent à-la-carte menu, drinks and desserts unless they are part of today's daily menu.
- The date check is strict. If the page visibly shows a DIFFERENT day than today (e.g. the active/selected tab or the heading names another date, because the site already switched to tomorrow), return status "no_menu_today" with an empty items list and say which day was shown in "note". Never return another day's dishes, not even with a warning.
- If the content clearly has no menu for today (closed, holidays, only other weeks, empty), return status "no_menu_today".
- If the page shows no date at all and the menu is obviously the current daily menu, treat it as today's.
- name: short dish title in the original language (German), max ~6 words, sentence/title case as printed, no ALL CAPS. Move side dishes and details into description.
- description: sides and details, cleaned up. Fix obvious PDF extraction artifacts such as words broken by stray spaces ("Erbs enpüree" -> "Erbsenpüree") or line breaks. Empty string if none.
- price: the price in CHF as a number with two decimals as a string, e.g. "14.50". If there are several prices (e.g. internal/external, small/large) use the HIGHER/external one. If no price is shown, use "".
- category: the label the restaurant uses for this dish (e.g. "Menü 1", "Vegetarisch", "Wochenhit", "Tagesmenü"). Empty string if none.
- vegi: true if the dish is vegetarian or vegan. Labels from the restaurant win (e.g. "[vegan]", "[vegetarisch]", a category like "Vegetarisch" or "ohne Fleisch"). Without a label, true only if the dish is obviously free of meat and fish. Otherwise false.
- Ignore sustainability badges such as CO2 values or eco scores.
- Never invent dishes. If unsure whether something is today's, leave it out.

Answer with ONLY this JSON object, no prose, no markdown fences:
{{"status": "ok" | "no_menu_today", "items": [{{"name": "", "description": "", "price": "", "category": "", "vegi": false}}], "note": "optional short remark, e.g. why no menu"}}
"""


def claude_bin() -> str:
    exe = os.environ.get("EAT_CLAUDE_BIN") or shutil.which("claude") or shutil.which("claude.cmd")
    if not exe:
        raise RuntimeError("claude CLI not found on PATH (set EAT_CLAUDE_BIN)")
    return exe


def parse_answer(text: str) -> dict:
    """Pull the JSON object out of Claude's answer, tolerating stray fences or prose."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in answer")
    data = json.loads(text[start : end + 1])
    if data.get("status") not in ("ok", "no_menu_today"):
        raise ValueError(f"bad status {data.get('status')!r}")
    if not isinstance(data.get("items", []), list):
        raise ValueError("items is not a list")
    return data


def extract_one(rid: str, entry: dict) -> dict:
    d = today()
    prompt = PROMPT.format(
        weekday=WEEKDAYS_DE[d.weekday()],
        date_de=d.strftime("%d.%m.%Y"),
        date_iso=d.isoformat(),
        name=entry["name"],
        type=entry["type"],
        hints=entry.get("hints") or "none",
    )
    content = (WORK_DIR / f"{rid}.txt").read_text(encoding="utf-8")
    cmd = [
        claude_bin(), "-p", prompt,
        "--model", MODEL,
        "--output-format", "json",
        "--tools", "",
        "--no-session-persistence",
    ]
    last_err = None
    for attempt in (1, 2):
        try:
            proc = subprocess.run(cmd, input=content, capture_output=True, text=True, encoding="utf-8",
                                  timeout=TIMEOUT_S, cwd=WORK_DIR)
            if proc.returncode != 0:
                raise RuntimeError(f"claude exit {proc.returncode}: {(proc.stderr or proc.stdout)[-400:]}")
            envelope = json.loads(proc.stdout)
            if envelope.get("is_error"):
                raise RuntimeError(f"claude error: {str(envelope.get('result'))[:400]}")
            data = parse_answer(envelope.get("result", ""))
            log.info("extract %-16s %s, %d items", rid, data["status"], len(data.get("items", [])))
            return data
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"[:500]
            log.warning("extract %-16s attempt %d failed: %s", rid, attempt, last_err)
    return {"status": "extract_failed", "items": [], "error": last_err}


def run(only: set[str] | None = None) -> dict:
    manifest = read_json(MANIFEST_FILE, {"restaurants": {}})
    jobs = {rid: e for rid, e in manifest["restaurants"].items()
            if e.get("status") == "ok" and (not only or rid in only)}
    log.info("extracting %d restaurant(s) with model '%s'", len(jobs), MODEL)
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        futures = {rid: pool.submit(extract_one, rid, e) for rid, e in jobs.items()}
        results = {rid: f.result() for rid, f in futures.items()}
    write_json(EXTRACTED_FILE, results)
    return results


if __name__ == "__main__":
    from common import setup_logging

    setup_logging()
    run()
