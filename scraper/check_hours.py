"""Weekly job: did a restaurant announce holidays, a closure or new opening hours?

    python scraper/check_hours.py             # what the schedule runs: check, update, commit, push
    python scraper/check_hours.py --no-git    # check and write restaurants.json locally, no pull/commit/push
    python scraper/check_hours.py --dry-run   # only print what would change
    python scraper/check_hours.py --only coop # one restaurant (repeatable)

Works like the daily menu job (runs unattended, pushes to main):
1. For every restaurant with `hours.source`, render the page and keep only the lines about opening
   hours, holidays and closures (+ a little context). Dates of the current week are masked so a page
   doesn't count as changed just because the week moved on.
2. Compare with last week's snippets (dates of the current week masked; Claude sees the original) (scraper/state/hours_snapshots.json, local, gitignored).
   Unchanged → nothing to do, no Claude call. First run → snippets stored as the reference.
3. Changed → `claude -p` (no tools) gets the current `hours` block plus old and new snippets and
   proposes an updated block. The proposal is validated strictly here; invalid proposals are dropped.
4. Accepted changes are written to docs/data/restaurants.json (only the `hours` blocks), committed and
   pushed, with Claude's one-line summaries in the commit message.

Exit codes: 0 ok, 1 problems (fetch/Claude/validation, see log), 2 git problem.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESTAURANTS_FILE, ROOT, read_json, today, write_json  # noqa: E402
from extract import claude_bin, parse_answer  # noqa: E402

log = logging.getLogger("hours")
STATE_FILE = ROOT / "scraper" / "state" / "hours_snapshots.json"
MODEL = "sonnet"

DAY_WORD = r"(montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|\bmo\b|\bdi\b|\bmi\b|\bdo\b|\bfr\b|\bsa\b|\bso\b)"
TIME = r"\d{1,2}[.:]\d{2}"
KEYWORDS = re.compile(
    r"öffnungszeit|öffungszeit|oeffnungszeit|geöffnet|geschlossen|ruhetag|ferien|feiertag|weihnacht|"
    r"silvester|neujahr|ostern|pfingst|auffahrt|neustart|wiedereröffnung|eröffnung|umbau|renovation|"
    r"bis auf weiteres",
    re.I,
)
DAY_AND_TIME = re.compile(rf"{DAY_WORD}.*{TIME}|{TIME}.*{DAY_WORD}", re.I)
TIME_RANGE = re.compile(rf"{TIME}\s*(uhr)?\s*(-|–|bis)\s*{TIME}", re.I)
CONTEXT = 3          # lines around a hit
MAX_CHARS = 5000     # per restaurant

HOURS_KEYS = {"lunch", "open", "open_label", "holidays_closed", "closures", "verified", "source", "checked", "note"}
KEY_ORDER = ["lunch", "open", "open_label", "holidays_closed", "closures", "verified", "source", "checked", "note"]
DAY_RANGE = re.compile(r"^(mo|di|mi|do|fr|sa|so)(-(mo|di|mi|do|fr|sa|so))?$")
SLOT = re.compile(r"^([01]?\d|2[0-4]):[0-5]\d-([01]?\d|2[0-4]):[0-5]\d$")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PROMPT = """You maintain the opening hours of one restaurant in Gümligen (Bern, Switzerland) for a lunch website.

Today is {today}. Restaurant: {name}

Current `hours` block (JSON, this is what the website shows):
{hours}

Format rules for `hours`:
- "lunch": when lunch is served. "open": general opening hours, only if there is no separate lunch time or
  the evening matters. Both map day keys ("mo","di","mi","do","fr","sa","so" or ranges like "mo-fr") to
  lists of "HH:MM-HH:MM". Cafeteria/café hours are deliberately left out, don't add them.
- Use only ONE of "lunch" or "open" when they would overlap (e.g. a restaurant open 11-14 and 18-22 gets only
  "open"); "lunch" + "open" together only if lunch is a separate, shorter service inside longer opening hours
  that matter. Never output the same times twice.
- "holidays_closed": true if the restaurant says it is closed on public holidays.
- "closures": list of {{"from": "YYYY-MM-DD", "to": "YYYY-MM-DD", "label": "Betriebsferien", "sticker": "optional very short text"}}
  for announced closures (holidays, renovation, ...). Drop closures that ended before today.
- "note": optional short remark in Swiss Standard German (de-CH, "ss" not "ß").
- Don't output "source", "verified" or "checked"; they are kept automatically.

Text about opening hours on the restaurant's page LAST WEEK:
<<<
{old}
>>>

The same TODAY:
<<<
{new}
>>>

Did the restaurant announce something that changes the `hours` block (new opening hours, holidays, a closure,
a reopening date, ...)? Ignore everything that doesn't affect opening hours (menus, events, prices, the dates
of the current week). Never invent information that is not in TODAY's text. If unsure, change nothing.

Answer with ONLY this JSON object, no prose, no markdown fences:
{{"status": "ok", "changed": true|false, "hours": {{...complete new hours block, only if changed...}}, "summary": "one short sentence in de-CH: what changed, or why nothing changed"}}
"""


# --------------------------------------------------------------------------- fetch

PAGE_TEXT_JS = """() => {
  const c = document.body.cloneNode(true);
  c.querySelectorAll('script,style,noscript,svg,template,iframe').forEach(e => e.remove());
  // keep the text of collapsed sections (e.g. Coop's opening-hours accordion), one block per line
  c.querySelectorAll('br,p,div,li,tr,h1,h2,h3,h4,h5,h6,section,article,dt,dd,table,header,footer')
    .forEach(e => e.append('\\n'));
  c.querySelectorAll('td,th').forEach(e => e.append(' | '));
  return c.textContent;
}"""


def page_text_playwright(browser, url: str) -> str:
    page = browser.new_page(locale="de-CH", timezone_id="Europe/Zurich")
    try:
        page.goto(url, wait_until="load", timeout=45_000)
        page.wait_for_timeout(4_000)
        return page.evaluate(PAGE_TEXT_JS)
    finally:
        page.close()


def page_text_requests(url: str) -> str:
    r = requests.get(url, timeout=20, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
        "Accept-Language": "de-CH,de;q=0.9",
    })
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    return soup.get_text("\n")


def blocked(text: str) -> bool:
    return len(text.strip()) < 200 or bool(re.search(r"you have been blocked|access denied|please enable cookies", text, re.I))


def mask_line(line: str) -> str:
    """Hide dates within ±7 days of today, so a weekly table moving on isn't a change."""
    t = today()
    for n in range(-7, 8):
        d = t.fromordinal(t.toordinal() + n)
        # 07.12.2026 / 7.12.2026 / 07.12. / Mo.07.12. / 07. 12  (not inside longer numbers like 17.12.)
        pat = rf"(?<!\d)(?<!\d\.)0?{d.day}\.\s?0?{d.month}(?:\.(?:\s?{d.year})?)?(?!\d)"
        line = re.sub(pat, "<Datum>", line)
    return line


LIVE_BADGE = re.compile(r"\b(jetzt|gerade|now)\b.*\b(geöffnet|geschlossen|offen|open|closed)\b", re.I)


def snippets(text: str) -> tuple[str, str]:
    """The lines about opening hours (+ context), as (original text for Claude, masked text for comparing).

    Lines are picked on the masked version, so a date like "Mo. 07.12." doesn't look like a time."""
    lines = [re.sub(r"[ \t\u00a0]+", " ", l).strip(" |") for l in text.splitlines()]
    lines = [l for l in lines if l and len(l) < 400 and not LIVE_BADGE.search(l)]
    masked = [mask_line(l) for l in lines]
    keep = set()
    for i, l in enumerate(masked):
        if KEYWORDS.search(l) or DAY_AND_TIME.search(l) or TIME_RANGE.search(l):
            keep.update(range(max(0, i - CONTEXT), min(len(lines), i + CONTEXT + 1)))
    orig, cmp_, last = [], [], None
    for i in sorted(keep):
        if last is not None and i != last + 1:
            orig.append("…")
            cmp_.append("…")
        orig.append(lines[i])
        cmp_.append(masked[i])
        last = i
    return "\n".join(orig)[:MAX_CHARS], "\n".join(cmp_)[:MAX_CHARS]


def fetch_all(restaurants: list[dict]) -> dict[str, dict]:
    from playwright.sync_api import sync_playwright

    out = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            for r in restaurants:
                url = r["hours"]["source"]
                text = ""
                try:
                    text = page_text_playwright(browser, url)
                except Exception as e:
                    log.warning("%-15s browser failed: %s", r["id"], str(e)[:150])
                if blocked(text):  # some sites block headless browsers but answer plain requests
                    try:
                        text = page_text_requests(url)
                    except Exception as e:
                        log.warning("%-15s plain request failed: %s", r["id"], str(e)[:150])
                if blocked(text):
                    out[r["id"]] = {"error": "page not readable"}
                    log.error("%-15s FETCH FAILED %s", r["id"], url)
                    continue
                snip, cmp_ = snippets(text)
                out[r["id"]] = {"snippets": snip, "hash": hashlib.sha256(cmp_.encode()).hexdigest()}
                log.info("%-15s %4d chars of hours text", r["id"], len(snip))
        finally:
            browser.close()
    return out


# --------------------------------------------------------------------------- claude + validation

def validate_hours(h, old: dict) -> dict:
    """Strict check of Claude's proposal; returns the cleaned block or raises."""
    if not isinstance(h, dict):
        raise ValueError("hours is not an object")
    unknown = set(h) - HOURS_KEYS
    if unknown:
        raise ValueError(f"unknown keys {sorted(unknown)}")
    for key in ("lunch", "open"):
        if key in h:
            if not isinstance(h[key], dict) or not h[key]:
                raise ValueError(f"{key} is empty or not an object")
            for rng, slots in h[key].items():
                if not DAY_RANGE.match(rng) or not isinstance(slots, list) or not slots \
                        or not all(isinstance(s, str) and SLOT.match(s) for s in slots):
                    raise ValueError(f"bad {key} entry {rng}: {slots}")
    if ("lunch" in old or "open" in old) and "lunch" not in h and "open" not in h:
        raise ValueError("proposal drops all opening hours")
    for c in h.get("closures", []) or []:
        if not (isinstance(c, dict) and ISO.match(str(c.get("from"))) and ISO.match(str(c.get("to")))
                and c["from"] <= c["to"] and isinstance(c.get("label"), str) and c["label"].strip()
                and set(c) <= {"from", "to", "label", "sticker"}):
            raise ValueError(f"bad closure {c}")
        if c["to"] > today().replace(year=today().year + 2).isoformat():
            raise ValueError(f"closure too far in the future {c}")
    if "holidays_closed" in h and not isinstance(h["holidays_closed"], bool):
        raise ValueError("holidays_closed is not a bool")
    if "note" in h and (not isinstance(h["note"], str) or len(h["note"]) > 300):
        raise ValueError("bad note")
    clean = {k: v for k, v in h.items() if k not in ("source", "verified", "checked")}
    if not clean.get("closures"):
        clean.pop("closures", None)
    for k in ("verified", "source"):
        if k in old:
            clean[k] = old[k]
    clean["checked"] = today().isoformat()
    return {k: clean[k] for k in KEY_ORDER if k in clean}


def ask_claude(r: dict, old_snip: str, new_snip: str) -> dict:
    prompt = PROMPT.format(today=today().isoformat(), name=r["name"],
                           hours=json.dumps(r["hours"], ensure_ascii=False, indent=2),
                           old=old_snip or "(none)", new=new_snip)
    cmd = [claude_bin(), "-p", "Follow the instructions on stdin exactly.", "--model", MODEL,
           "--output-format", "json", "--tools", "", "--no-session-persistence",
           "--system-prompt", "You are a careful data maintenance function. Output only JSON.", "--effort", "low"]
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=300,
                          cwd=tempfile.gettempdir())
    if proc.returncode != 0:
        raise RuntimeError(f"claude exit {proc.returncode}: {(proc.stderr or proc.stdout)[-300:]}")
    env = json.loads(proc.stdout)
    if env.get("is_error"):
        raise RuntimeError(f"claude error: {str(env.get('result'))[:300]}")
    return parse_answer(env.get("result", ""))


# --------------------------------------------------------------------------- git

def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {(p.stderr or p.stdout).strip()[-300:]}")
    return p


def save_hours(changes: list[dict]) -> None:
    """Replace only the `hours` blocks, keep everything else in restaurants.json as it is."""
    data = json.loads(RESTAURANTS_FILE.read_text(encoding="utf-8"))
    by_id = {c["id"]: c["hours"] for c in changes}
    for r in data["restaurants"]:
        if r["id"] in by_id:
            r["hours"] = by_id[r["id"]]
    write_json(RESTAURANTS_FILE, data)


# --------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-git", action="store_true", help="no pull/commit/push")
    ap.add_argument("--dry-run", action="store_true", help="only print proposals, write nothing (also no state)")
    ap.add_argument("--only", action="append", help="restaurant id (repeatable)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S",
                        stream=sys.stdout)
    use_git = not (args.no_git or args.dry_run)

    if use_git:
        try:
            branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
            if branch != "main":
                log.error("checkout is on '%s', not main: not touching it", branch)
                return 2
            git("pull", "--ff-only", "--quiet")
        except RuntimeError as e:
            log.error("%s", e)
            return 2

    data = read_json(RESTAURANTS_FILE, {"restaurants": []})
    restaurants = [r for r in data["restaurants"] if (r.get("hours") or {}).get("source")
                   and (not args.only or r["id"] in args.only)]
    log.info("=== Öffnungszeiten-Check %s: %d Restaurants ===", today().isoformat(), len(restaurants))
    if not restaurants:
        log.info("keine Restaurants mit Öffnungszeiten-Quelle, nichts zu tun")
        return 0

    state = read_json(STATE_FILE, {}) or {}
    fetched = fetch_all(restaurants)
    problems = sum(1 for f in fetched.values() if "error" in f)
    changes, new_state = [], dict(state)

    for r in restaurants:
        f = fetched.get(r["id"]) or {}
        if "hash" not in f:
            continue
        prev = state.get(r["id"])
        entry = {"hash": f["hash"], "snippets": f["snippets"], "since": today().isoformat()}
        if prev and prev["hash"] == f["hash"]:
            log.info("%-15s unverändert", r["id"])
            continue
        if not prev:
            log.info("%-15s erster Lauf, als Referenz gespeichert", r["id"])
            new_state[r["id"]] = entry
            continue
        log.info("%-15s Text hat sich geändert, frage Claude", r["id"])
        try:
            ans = ask_claude(r, prev["snippets"], f["snippets"])
            summary = str(ans.get("summary", "")).strip()[:300]
            if ans.get("changed"):
                hours = validate_hours(ans.get("hours"), r["hours"])
                if {k: v for k, v in hours.items() if k != "checked"} == {k: v for k, v in r["hours"].items() if k != "checked"}:
                    log.info("%-15s Vorschlag gleich wie bisher: %s", r["id"], summary)
                else:
                    changes.append({"id": r["id"], "name": r["name"], "hours": hours, "summary": summary})
                    log.info("%-15s ÄNDERUNG: %s", r["id"], summary)
                    log.info("%-15s neu: %s", r["id"], json.dumps(hours, ensure_ascii=False))
            else:
                log.info("%-15s nichts Relevantes: %s", r["id"], summary)
            new_state[r["id"]] = entry
        except Exception as e:  # keep the old reference so next week tries again
            problems += 1
            log.error("%-15s Claude/Prüfung fehlgeschlagen: %s", r["id"], str(e)[:300])

    if args.dry_run:
        log.info("dry run: %d Änderung(en), nichts geschrieben", len(changes))
        return 1 if problems else 0

    if changes:
        save_hours(changes)
        if use_git:
            try:
                git("add", str(RESTAURANTS_FILE.relative_to(ROOT)))
                names = ", ".join(c["name"] for c in changes)
                body = "\n".join(f"- {c['name']}: {c['summary']}" for c in changes)
                git("commit", "--quiet", "-m", f"Öffnungszeiten aktualisiert: {names}\n\n{body}")
                git("push", "--quiet")
                log.info("gepusht: %s", names)
            except RuntimeError as e:
                log.error("%s", e)
                git("checkout", "--", str(RESTAURANTS_FILE.relative_to(ROOT)), check=False)
                return 2  # state not saved: next run tries again
    write_json(STATE_FILE, new_state)
    log.info("fertig: %d Änderung(en), %d Problem(e)", len(changes), problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
