"""Daily job: pull -> fetch -> extract (Claude) -> build JSON -> commit -> push.

    python scraper/run_daily.py                 # normal daily run (skips weekends)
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
from common import ARCHIVE_DIR, MENUS_FILE, ROOT, log, read_json, setup_logging, today

USABLE = {"ok", "no_menu_today"}


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-git", action="store_true", help="skip pull, commit and push")
    ap.add_argument("--no-push", action="store_true", help="commit locally but do not push")
    ap.add_argument("--only", action="append", help="restaurant id to process (repeatable)")
    ap.add_argument("--force", action="store_true", help="run even on Saturday/Sunday")
    ap.add_argument("--skip-fetch", action="store_true", help="reuse fetched content from the last run")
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

    if not args.skip_fetch:
        fetch.run(only)
    extract.run(only)
    result = build.run()

    usable = [rid for rid, e in result["restaurants"].items() if e["status"] in USABLE]
    if not usable:
        log.error("no restaurant produced a usable result; leaving the published data untouched")
        if not args.no_git:
            # restore only the files this run generated; never touch restaurants.json
            git("checkout", "--", "docs/data/menus.json", check=False)
            archived = ARCHIVE_DIR / f"{d.isoformat()}.json"
            if git("ls-files", "--error-unmatch", str(archived), check=False).returncode == 0:
                git("checkout", "--", str(archived), check=False)
            else:
                archived.unlink(missing_ok=True)
        return 1

    if args.no_git:
        log.info("done (no git). wrote %s", MENUS_FILE.relative_to(ROOT))
        return 0

    try:
        git("add", "docs/data")
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            log.info("no changes to commit")
            return 0
        n_items = sum(len(e.get("items", [])) for e in read_json(MENUS_FILE)["restaurants"].values())
        git("commit", "--quiet", "-m", f"Menüs {d.isoformat()} ({len(usable)} Restaurants, {n_items} Gerichte)")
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
