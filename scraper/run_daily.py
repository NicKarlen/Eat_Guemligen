"""Daily job: pull -> fetch -> extract (Claude) -> build JSON -> commit -> push.

    python scraper/run_daily.py --retry-missing # what the scheduler runs (06:00, 08:30, 10:30):
                                                # only restaurants without a menu for today;
                                                # a full run if today has no data yet
    python scraper/run_daily.py                 # full run (skips weekends)
    python scraper/run_daily.py --no-push       # everything, but don't push
    python scraper/run_daily.py --no-git        # no pull/commit/push at all (local testing)
    python scraper/run_daily.py --only coop     # just one restaurant (repeatable)
    python scraper/run_daily.py --force         # run on a weekend too
    python scraper/run_daily.py --skip-fetch    # reuse scraper/work from the last run

Exit codes: 0 ok, 1 nothing usable extracted (nothing committed), 2 git problem.
"""
from __future__ import annotations

import argparse
import subprocess
import sys

import build
import extract
import fetch
from common import ARCHIVE_DIR, MENUS_FILE, ROOT, load_restaurants, log, read_json, setup_logging, today

USABLE = {"ok", "no_menu_today"}


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc


def content(menus: dict | None):
    """The parts of menus.json that matter to visitors (no run timestamps)."""
    if not menus:
        return None
    strip = lambda e: {k: v for k, v in e.items() if k != "checked_at"}  # noqa: E731
    return menus.get("date"), {rid: strip(e) for rid, e in menus.get("restaurants", {}).items()}


def restore_generated(d) -> None:
    """Undo this run's changes to menus.json and today's archive file; never touches restaurants.json."""
    git("checkout", "--", "docs/data/menus.json", check=False)
    archived = ARCHIVE_DIR / f"{d.isoformat()}.json"
    if git("ls-files", "--error-unmatch", str(archived), check=False).returncode == 0:
        git("checkout", "--", str(archived), check=False)
    else:
        archived.unlink(missing_ok=True)


def missing_today() -> set[str] | None:
    """Restaurants with a source but no menu for today. None if today has no data at all."""
    menus = read_json(MENUS_FILE, None)
    if not menus or menus.get("date") != today().isoformat():
        return None
    with_source = {r["id"] for r in load_restaurants() if (r.get("source") or {}).get("type", "none") != "none"}
    return {rid for rid in with_source if menus["restaurants"].get(rid, {}).get("status") != "ok"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-git", action="store_true", help="skip pull, commit and push")
    ap.add_argument("--no-push", action="store_true", help="commit locally but do not push")
    ap.add_argument("--only", action="append", help="restaurant id to process (repeatable)")
    ap.add_argument("--force", action="store_true", help="run even on Saturday/Sunday")
    ap.add_argument("--skip-fetch", action="store_true", help="reuse fetched content from the last run")
    ap.add_argument("--retry-missing", action="store_true",
                    help="only restaurants that have no menu for today yet (full run if today has no data)")
    args = ap.parse_args()

    logfile = setup_logging()
    d = today()
    log.info("=== EatGümligen daily run %s (log: %s) ===", d.isoformat(), logfile)

    if d.weekday() >= 5 and not args.force:
        log.info("weekend, nothing to do (use --force to run anyway)")
        return 0

    only = set(args.only) if args.only else None

    if not args.no_git:
        try:
            git("pull", "--ff-only", "--quiet")
        except RuntimeError as e:
            log.error("%s", e)
            return 2

    if args.retry_missing:
        # after the pull, so we see what earlier runs today already published
        missing = missing_today()
        if missing is None:
            log.info("retry-missing: no data for today yet, doing a full run")
        elif not missing:
            log.info("retry-missing: every restaurant already has today's menu, nothing to do")
            return 0
        else:
            log.info("retry-missing: %s", ", ".join(sorted(missing)))
            only = (only & missing) if only else missing

    before = read_json(MENUS_FILE, None)
    if not args.skip_fetch:
        fetch.run(only)
    extract.run(only)
    result = build.run(only)

    usable = [rid for rid, e in result["restaurants"].items() if e["status"] in USABLE]
    if not usable:
        log.error("no restaurant produced a usable result; leaving the published data untouched")
        if not args.no_git:
            restore_generated(d)
        return 1

    if content(before) == content(result):
        log.info("nothing new compared to what is already published")
        if not args.no_git:
            restore_generated(d)  # drop timestamp-only changes, no empty commits
        return 0

    if args.no_git:
        log.info("done (no git). wrote %s", MENUS_FILE.relative_to(ROOT))
        return 0

    try:
        git("add", "docs/data")
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            log.info("no changes to commit")
            return 0
        with_menu = sum(1 for e in result["restaurants"].values() if e["status"] == "ok")
        n_items = sum(len(e.get("items", [])) for e in result["restaurants"].values())
        what = "Nachtrag" if args.retry_missing and before and before.get("date") == d.isoformat() else "Menüs"
        git("commit", "--quiet", "-m", f"{what} {d.isoformat()} ({with_menu} Restaurants mit Menü, {n_items} Gerichte)")
        if args.no_push:
            log.info("committed, not pushed (--no-push)")
        else:
            git("push", "--quiet")
            log.info("pushed")
    except RuntimeError as e:
        log.error("%s", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
