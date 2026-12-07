# Zmittag in Gümligen

Die Tagesmenüs der Restaurants in Gümligen auf einer Seite, jeden Werktag frisch.

**Live:** https://nickarlen.github.io/Eat_Guemligen/

The site is fully static (GitHub Pages). A computer at home runs a small job every
weekday morning: it reads the restaurant websites, lets **Claude Code** turn them into
structured menus, writes `docs/data/menus.json` and pushes it. The site reads that JSON.

The job runs at **06:00, 08:30 and 10:30**. The first run fetches everything; the later
ones only retry restaurants that had no menu for today yet (some publish late) and never
overwrite a menu that was already found. A run with nothing new doesn't commit.

```
 06:00 / 08:30 / 10:30 standalone computer                  GitHub
 ┌───────────────────────────────────────────────┐          ┌──────────────────────┐
 │ scraper/run_daily.py                          │          │ main branch          │
 │  1 fetch.py    Playwright + PDF text  ─┐      │   push   │  docs/  (Pages root) │
 │  2 extract.py  claude -p, no tools   ◄─┘      │ ───────► │   data/menus.json    │──► website
 │  3 build.py    validate → menus.json          │          │   data/archive/…     │
 │  4 git commit + push docs/data                │          └──────────────────────┘
 └───────────────────────────────────────────────┘
```

## Repository layout

| Path | What it is |
| --- | --- |
| `docs/` | The website (GitHub Pages serves this folder). Plain HTML/CSS/JS, no build step. |
| `docs/data/restaurants.json` | **The one file to edit** to add, remove or move a restaurant. |
| `docs/data/menus.json` | Generated every weekday. Don't edit by hand. |
| `docs/data/archive/` | One file per day, kept 90 days. |
| `scraper/` | The daily job (Python). |
| `Maskottchen/` | Source sheet of Fino, the mascot. `tools/cut_mascot.py` turns it into the stickers in `docs/assets/fino/`; `tools/make_og.py` renders the social preview `docs/assets/og.png`. |

## Set up the standalone computer

Needs: Python 3.11+, Git, and [Claude Code](https://docs.claude.com/en/docs/claude-code) logged in with your account.

### Push access for this repo only (deploy key)

Don't log in to GitHub on that computer. Give it a **deploy key** instead: an SSH key that
belongs to this one repository, so the computer can push here and nowhere else.

1. Create a key in PowerShell. When asked for a passphrase, just press Enter twice
   (no passphrase, because the job runs unattended):

   ```powershell
   ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\eat_guemligen" -C "eat-guemligen-job"
   Get-Content "$env:USERPROFILE\.ssh\eat_guemligen.pub"
   ```

2. On GitHub: repo **Settings → Deploy keys → Add deploy key**, paste the `.pub` line,
   tick **Allow write access**, save.

3. Tell SSH to use this key for a host alias. Add to `%USERPROFILE%\.ssh\config`:

   ```
   Host github-eat
     HostName github.com
     User git
     IdentityFile ~/.ssh/eat_guemligen
     IdentitiesOnly yes
   ```

4. Test once **interactively** (answer `yes` to the host-key question, otherwise the
   scheduled job would hang on it later):

   ```powershell
   ssh -T git@github-eat
   # Hi NicKarlen/Eat_Guemligen! You've successfully authenticated ...
   ```

5. Clone through the alias and set a name for the job's commits:

   ```powershell
   git clone git@github-eat:NicKarlen/Eat_Guemligen.git
   cd Eat_Guemligen
   git config user.name "Fino (Menü-Job)"
   git config user.email "<your GitHub noreply address>"   # Settings → Emails on GitHub
   ```

To revoke access, delete the key under Deploy keys; nothing else is affected.

### Install

```bash
cd Eat_Guemligen
python -m venv .venv
.venv/Scripts/pip install -r scraper/requirements.txt        # macOS/Linux: .venv/bin/pip
.venv/Scripts/python -m playwright install chromium
claude                                                       # log in once, then exit
```

**Test run** (writes the JSON but doesn't commit):

```bash
.venv/Scripts/python scraper/run_daily.py --no-git
```

Then a real run with `--no-push` to check the commit, and finally without flags.

### Schedule it

**Windows:** registers one Task Scheduler task with three triggers (Mon–Fri 06:00, 08:30, 10:30;
other times with `-Times 06:00,09:00`):

```powershell
powershell -ExecutionPolicy Bypass -File scraper\install_windows_task.ps1
```

**macOS / Linux:** `crontab -e`:

```
0  6    * * 1-5  cd /path/to/Eat_Guemligen && .venv/bin/python scraper/run_daily.py --retry-missing >> scraper/logs/cron.log 2>&1
30 8,10 * * 1-5  cd /path/to/Eat_Guemligen && .venv/bin/python scraper/run_daily.py --retry-missing >> scraper/logs/cron.log 2>&1
```

The computer must be on (or able to wake) at these times and the user logged in, because the
Claude login and the Git credentials live in that user's profile. If you change the times,
also update `RUNS` in `docs/app.js` (the site tells visitors when Fino looks again).

## Daily job options

```
python scraper/run_daily.py --retry-missing # what the schedule runs: only what's missing today
                                            # (a full run if today has no data yet)
python scraper/run_daily.py                 # full run of all restaurants (skips Sat/Sun)
python scraper/run_daily.py --no-push       # commit, don't push
python scraper/run_daily.py --no-git        # no pull/commit/push
python scraper/run_daily.py --only coop     # a single restaurant (repeatable)
python scraper/run_daily.py --skip-fetch    # reuse the last fetch, only re-run Claude
python scraper/run_daily.py --force         # also on weekends
```

Environment variables: `EAT_CLAUDE_MODEL` (default `sonnet`), `EAT_CLAUDE_PARALLEL` (3),
`EAT_CLAUDE_TIMEOUT` (300 s), `EAT_CLAUDE_BIN` (path to `claude`), `EAT_DATE` (pretend it's
another day, `YYYY-MM-DD`, for testing).

Logs are in `scraper/logs/<date>.log`; the raw fetched content of the last run is in
`scraper/work/` (both gitignored).

If **no** restaurant yields a usable result (e.g. Claude is logged out), the job publishes
nothing and exits with code 1. The site then shows the last menus and says they aren't from today.

## Weekly opening-hours check

`scraper/check_hours.py` runs once a week (Monday 07:15) and keeps the `hours` blocks in
`docs/data/restaurants.json` up to date, unattended, like the menu job:

1. It renders each `hours.source` page and keeps only the lines about opening hours, holidays and closures.
2. It compares them with last week (`scraper/state/hours_snapshots.json`, local). Unchanged pages cost nothing.
3. Only for changed pages, Claude (`claude -p`, no tools) proposes an updated `hours` block. The proposal is
   validated strictly (day keys, `HH:MM-HH:MM`, ISO dates); anything invalid is dropped and logged.
4. Accepted changes are committed and pushed to main (`Öffnungszeiten aktualisiert: …`).

```
python scraper/check_hours.py             # what the schedule runs
python scraper/check_hours.py --dry-run   # print what would change, write nothing
python scraper/check_hours.py --no-git    # update restaurants.json locally, no pull/commit/push
```

The first run only stores the reference text. To make both jobs never run at the same time, the schedule
wraps them in `flock /tmp/eat-guemligen.lock`. The check refuses to run if the checkout is not on `main`.

## Add a restaurant

Add an entry to `docs/data/restaurants.json`:

```json
{
  "id": "new-place",
  "name": "New Place",
  "website": "https://example.ch/",
  "map": { "x": 42.5, "y": 60 },
  "source": { "type": "html", "url": "https://example.ch/mittag" },
  "hints": "Only the 'Mittagsmenü' section."
}
```

- `map.x` / `map.y`: position in percent on `docs/assets/map.jpg`.
- `pin`: optional short label for the map pin.
- `source.type`: `html` (rendered with Playwright), `pdf` (`strategy: "keyword"` with `page` + `keyword`
  regex, or `strategy: "redirect"` with `urls`), or `none` (listed without menu).
- `hints`: free-text guidance for Claude about this restaurant's page.
- `legacy_id`: only for restaurants from the old site, keeps old `?r=<number>` links working.
- `hours` (optional): opening hours, entered by hand (the job does not touch them). Example:

  ```json
  "hours": {
    "lunch": { "mo-fr": ["11:15-13:30"] },
    "holidays_closed": true,
    "closures": [{ "from": "2026-12-21", "to": "2026-12-31", "label": "Betriebsferien", "sticker": "Ferien" }],
    "verified": true,
    "source": "https://…", "checked": "2026-12-07", "note": "…"
  }
  ```

  Use `lunch` for when lunch is served; `open` (general opening hours, e.g. `{ "mo-sa": ["10:30-22:00"] }`)
  only where there is no separate lunch time or the evening matters. Cafeteria/café hours are left out on
  purpose: the site is about lunch. Day keys are `mo di mi do fr sa so`, single or as a range. The status line (LED, "Heute zu" sticker,
  "Heute offen" filter) uses `lunch` if present, else `open`. Public holidays are those of the canton of Bern
  (`docs/hours.js`); without `holidays_closed` the site says the hours are uncertain on a holiday.

Then test: `python scraper/run_daily.py --no-git --only new-place`.

## Run the website locally

```bash
cd docs && python -m http.server 8000
```
