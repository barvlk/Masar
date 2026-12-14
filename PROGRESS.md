# Progress

## Current status
- **Phase:** 3 (web app + database). Started 2026-12-14 after "انتقل للمرحلة 3".
- **Done:** decision FastAPI + Jinja2 + HTMX instead of Streamlit; CLAUDE.md updated (tools, folders, security, visual identity, Phase 3 plan).
- **Now:** Part A, step 1 built: design system + demo page at http://127.0.0.1:8000/design (747/747 tests pass, ruff clean). User review of /design (2026-12-14), 4 notes, one per step: (1) Masar's own signature element instead of copying "مدوّني": 3 ideas shown, the user picked **A, "خط الأسبوع"** (B and C deleted). ✅ (2) Quote: **cancelled by the user (2026-12-14): keep the quote card as it is**, no setting needed. (3) Quick log ✅ built on /design (shown to the user, no changes asked; confirm at the start of the next session): `<dialog>` window (bottom sheet on phones), main field as preset buttons + "رقم آخر", the rest under "تفاصيل أكثر", last text values pre-filled, save = card swapped + toast + window closed. Logic in `core/quick_log.py` (23 tests). (4) ⏭️ **NEXT:** one number formatter for the whole site, Latin digits (1 2 3) by default, Arabic digits (١ ٢ ٣) as a setting, input accepts both (already true in validation). Replace `design._display` and the mixed digits (e.g. "التركيز (١-٥)" in old text). Kept as is (user liked them): the font, the sidebar, the colors (light mode is the main reference).
- **Session paused (2026-12-14):** the user will continue shortly. Uncommitted work = 3 commits (Phase 3 docs, design system, week path + quick log); the commands were given and the user runs them.
- **Resume with:** confirm the quick log is approved, then review note 4 (numbers), then the final look approval of A1, then B2 (login / sign-up / logout pages).
- **Dev server:** `WATCHFILES_FORCE_POLLING=true venv/Scripts/python -m uvicorn tracker.ui.web.app:app --reload --reload-dir src`, then open http://127.0.0.1:8000/design
- **Overall progress:** 50% (Phase 0 + Phase 1 + Phase 2 complete) (see "How progress % is counted" below).

## Phase 3: in progress
| Step | Status |
|---|---|
| 0. Decision: FastAPI + Jinja2 + HTMX, CLAUDE.md rewritten for Phase 3 | ✅ |
| A1. Design system: `theme.css` + components + demo page + `algorithms/contrast.py` | 🟡 built, 710/710 pass, ruff clean; waiting for approval of the look |
| B2. Login / sign-up / logout pages, signed cookie session, CSRF, rate limiting | ⬜ |
| C3. Database table design (explain, wait for approval) | ⬜ |
| C4. `storage/database.py` (SQLAlchemy) | ⬜ |
| C5. Move CSV/JSON data into the database | ⬜ |
| D6. "Today" page | ⬜ |
| D7. Settings + backgrounds + `algorithms/palette.py` (K-Means) | ⬜ |
| D8. My categories, library, reports, friends pages | ⬜ |
| E9. Link a resource to an entry | ⬜ |
| E10. Weekly goals | ⬜ |
| E11. Share a resource list | ⬜ |
| F12. Postgres (Supabase) | ⬜ |
| F13. Deploy (a host that runs FastAPI, e.g. Render) | ⬜ |

## Phase 2: done
| Step | Status |
|---|---|
| A1. `algorithms/streaks.py` + `tests/algorithms/test_streaks.py`, pandas + matplotlib added | ✅ 369/369 tests pass, ruff clean |
| A2. `algorithms/stats.py` + `tests/algorithms/test_stats.py` + `config.WEEK_START` | ✅ 404/404 tests pass, ruff clean |
| A3. `algorithms/correlation.py` + tests, `config.CORRELATION_MIN_DAYS`, fix: `daily_table(average=...)` | ✅ 435/435 tests pass, ruff clean |
| A4. `algorithms/ranking.py` + `tests/algorithms/test_ranking.py` | ✅ 447/447 tests pass, ruff clean |
| B5. `core/resources.py` + tests, library added to the export ZIP | ✅ 510/510 tests pass, ruff clean |
| C6. `analysis/reports.py` + `tests/analysis/test_reports.py`; `stats.compare_weeks` removed | ✅ 525/525 tests pass, ruff clean |
| C7. `analysis/charts.py` + `tests/analysis/test_charts.py` | ✅ 557/557 tests pass, ruff clean, charts rendered and checked by eye |
| C8a. Split `ui/cli.py` into `prompts.py`, `entries_menu.py`, `categories_menu.py`, `account_menu.py` (no behavior change) | ✅ the 16 CLI tests pass with `tests/` untouched (`git diff tests/` empty), 557/557 |
| C8b. Reports menu (`ui/reports_menu.py`), `file_storage.write_bytes`, `reports.field_correlation`, shared test helpers in `tests/support/` | ✅ 582/582 tests pass, ruff clean |
| C8c. Library menu (`ui/library_menu.py`), resource checks made public | ✅ 597/597 tests pass, ruff clean |
| End-of-phase review (tests, code review, security review) | ✅ See "Phase 2 review" below |

## External review fixes (2026-12-14)
An outside review found 5 bugs that the 600 tests didn't catch. Each was reproduced first. The fix for each: explain, add a test that fails because of the bug, fix, then run all tests and ruff.
| # | Bug | Status |
|---|---|---|
| 1 | Template menu crashed when a custom category had a template's name in another case (`study` vs `Study`) | ✅ Fixed. The menu compares with `casefold()` like core's `_find`, and `add_template` is wrapped in `try/except CategoryError` as a safety net. 6 tests in `tests/ui/test_categories_menu.py` (4 failed before the fix). 606/606 pass. |
| 2 | Export crashes on a folder it can't write to (`OSError` not caught) | ✅ Fixed. `account_menu.export_data` catches `OSError` and shows `texts.SAVE_FAILED` with `strerror` (same message as chart saving). 2 tests in `test_cli.py`: a faked `PermissionError`, and a real one (the "folder" is a file). |
| 3 | Huge numbers (`1e308`) make report totals `inf`; scientific notation and `_` accepted | ✅ Fixed. `_parse_number` uses an allowlist regex first (digits, optional `.`/`٫`, optional `-` for its own message), so `1e3`, `1_000`, `0x10`, `+5`, `nan`, `inf` are refused. New `config.NUMBER_MAX = 1_000_000` with `NUMBER_TOO_BIG_ERROR`, so sums can never overflow. Old data is not re-checked (reading never re-validates). 627/627 pass, ruff clean. |
| 4 | `longest_streak` counts future-dated entries, `current_streak` doesn't (possible after a time zone change) | ✅ Fixed (the user chose "filter"). `longest_streak(dates, today)` now takes `today` (required, like `current_streak`) and ignores later days. `reports.py` passes it. 2 new tests, incl. "longest is never shorter than current". |
| 5 | `login_attempts` grows forever (one record per wrong name) | ✅ Fixed. Each record now has `last_failed`. On every failure, `_remove_stale_attempts` deletes records that are not locked and whose last failure is `LOCKOUT_MINUTES` old (records with no `last_failed`, from older files, count as old). Side effect, on purpose: failures older than the window are forgotten (still max 5 tries per 15 min). 5 new tests (3 failed before the fix). IDEAS.md entry removed. 634/634 pass. |

## Phase 2 review (2026-12-14)
- **Tests:** 600 pass in about 20 s, also with `-W error` (no pandas or matplotlib warnings). ruff check and format are clean.
- **Boundaries hold** (checked with grep):
  - No `print`/`input` outside `ui/` and `main.py`.
  - No file writes outside `storage/` (the only other hit is a read-only `is_dir()` for the Downloads folder).
  - No `random` module.
  - `algorithms/` imports nothing from core, analysis, ui or storage.
  - `core/`, `auth/` and `storage/` never import `ui/` or `analysis/`.
  - `analysis/` never imports `ui/`.
  - pandas and matplotlib only appear in `algorithms/` and `analysis/` (after the fix below).
- **No unused functions** (every `def` is referenced outside its definition).
- **Security rules for Phase 2:**
  - Library links are http(s) only (an allowlist), with hidden tabs, control characters and broken URLs refused, and re-checked in core even after the UI checks.
  - Chart file names never contain user text (tested with a category named `../../evil`).
  - Data isolation holds for resources, reports, charts and correlation (all take the username and go through `file_storage.user_file`).
  - The export now includes `resources.csv`, neutralized against CSV injection.
  - Account deletion removes the library too.
- **Found and fixed in this review:**
  1. **Bug (crash):** matplotlib reads text between two `$` signs as a math formula, so a category named `$x^$` crashed chart drawing (confirmed with a script). Now all user text in charts (title, unit, bar names) uses `parse_math=False`. Three tests added, and they were proved to fail on a copy of the code without the fix.
  2. The UI imported matplotlib just for a type hint. `charts.Chart` is now the name the UI uses, so only `analysis/` knows about matplotlib.
  3. Two display strings were built outside `texts.py` (`FIELD_LABEL`, `RESOURCE_OPTION`). They were moved there.
- **Known limitations (accepted for now):**
  1. Chart titles ("Time per category, last N days") are English text inside `analysis/charts.py`, not `ui/texts.py`. To revisit with the Arabic web charts in Phase 3 (IDEAS.md: Arabic text in charts).
  2. `time_split_chart` calls `list_entries` once per category, re-reading the CSV each time. This is fine for one person's data, and a single database query replaces it in Phase 3.
  3. User text (titles, notes, category names) is still printed raw in the terminal. It is only the user's own data, and the web app uses `html.escape` in Phase 3.
  4. Phase 1 limitations still apply (lockout DoS, users.json race, no encryption at rest). login_attempts growth was fixed later (external review bug 5).
- **Process note:** a `git stash` command (to test without the fix) was blocked. Correctly so, because CLAUDE.md forbids any git command that changes something. The same check was done on a scratchpad copy of `src/` instead.

## Phase 1: done
| Step | Status |
|---|---|
| A1. `auth/rules.py` + `tests/auth/test_rules.py` | ✅ 33/33 tests pass (whole suite), ruff clean |
| A2. `auth/passwords.py` + `tests/auth/test_passwords.py` | ✅ 45/45 tests pass (whole suite), ruff clean |
| A3a. `storage/file_storage.py` (JSON part only, pulled forward from step 7) + tests | ✅ 53/53 tests pass (whole suite), ruff clean |
| A3. `auth/accounts.py` + `tests/auth/test_accounts.py` + `tests/conftest.py` | ✅ 71/71 tests pass in ~4 s, ruff clean |
| B4. `core/templates.py` + `tests/core/test_templates.py` | ✅ 98/98 tests pass, ruff clean |
| B5. `core/validation.py` + `tests/core/test_validation.py` | ✅ 155/155 tests pass, ruff clean |
| B6. `core/categories.py` + `file_storage.user_file` + `tests/core/test_categories.py` | ✅ 201/201 tests pass, ruff clean |
| C7. `file_storage.py` CSV part (`read_csv`, `write_csv`, shared `_atomic_write`) + tests | ✅ 218/218 tests pass, ruff clean |
| C8. `core/entries.py` + `tests/core/test_entries.py` + `tzdata` | ✅ 244/244 tests pass, ruff clean |
| C8.5. Archive / restore a category (in `categories.py`) + tests | ✅ 256/256 tests pass, ruff clean |
| C2a. Change password (`accounts.change_password`) + tests | ✅ 266/266 tests pass, ruff clean |
| C2b. Recovery codes (`auth/recovery.py` + `accounts.recover_account` / `regenerate_recovery_codes`) + tests | ✅ 287/287 tests pass, ruff clean |
| C2c. Export data (`core/export.py` + `file_storage.write_zip` + `accounts.account_summary`) + tests | ✅ 313/313 tests pass, ruff clean |
| C2d. Delete account (`accounts.delete_account` + `file_storage.delete_user_folder`) + tests | ✅ 332/332 tests pass, ruff clean |
| D9. `ui/cli.py` + `ui/texts.py` + `ui/console.py` + `main.py` + `tests/ui/test_cli.py`, `masar` command | ✅ 348/348 tests pass, ruff clean |
| End-of-phase review (tests, code review, security review) | ✅ See "Phase 1 review" below |

## Phase 1 review (2026-12-14)
- **Tests:** 348 pass in ~9 s. ruff check and format are clean.
- **Boundaries hold** (checked with grep): no `print`/`input` outside `ui/` and `main.py`, no file access outside `storage/file_storage.py`, no `random` module anywhere (only `secrets`).
- **Security rules from CLAUDE.md that apply to Phase 1:** all are met. bcrypt only, `checkpw` via `verify_password`, generic login message, password 8-64 characters + letter + digit + ≤72 bytes, username rules + lowercase, lockout after 5 (shared by login, recovery, change password, new codes, delete), data isolation + two-layer path guard, `.env` and `data/` git-ignored, change password needs the old one, export + delete, recovery codes shown once and hashed, `getpass`. (SQL, html.escape, URLs, web sessions and uploads belong to later phases.)
- **Known limitations, accepted for a local CLI:**
  1. Anyone can lock any account by failing 5 times (lockout denial of service). In Phase 3 (web), add limits per IP or device.
  2. `users.json` is read-modify-write. Two app windows writing at the same moment could lose one change. A database transaction fixes this in Phase 3.
  3. Data on disk is not encrypted. Anyone with access to this computer account can read `data/` (password hashes are still safe).
  4. User text is printed raw in the terminal. Only your own data is shown in Phase 1, and the web uses `html.escape` in Phase 3.
  5. ~~`login_attempts` only grows~~ Fixed 2026-12-14 (external review bug 5).
- **Code review notes for later:**
  1. `ui/cli.py` is the biggest file (~490 lines). Split it per menu when Phase 2 adds reports and the library.
  2. `categories.py` and `entries.py` both read the user's `config.json` (categories and time zone). A small `core/settings.py` could own that file.
  3. Messages live in two places: `ui/texts.py` (CLI) and constants next to the rules (auth/core errors). Both need translating later.
- **Fixed during review:** A CLI test used `... or True` (always passing). It now checks the real prompt.

## How progress % is counted
Each phase gets a weight based on its size: Phase 0 = 5%, 1 = 25%, 2 = 20%, 3 = 35%, 4 = 10%, 5 = 5%.
Inside a phase, every step in its table counts equally. Phase 1 has 15 steps, so each one is worth 25/15 ≈ 1.7%. Phase 2 has 8 steps, so each one is worth 20/8 = 2.5%. Phase 3 has 13 steps (A1 to F13), so each one is worth 35/13 ≈ 2.7%.
Report the % to the user after every finished step.

## Phase 0: done
| Step | Status |
|---|---|
| 1. Python 3.13.17 installed (user scope, via winget) + `venv` created | ✅ |
| 1.5 `git init -b main` + GitHub repo + remote | ✅ Repo: https://github.com/barvlk/masar (public, `origin`, SHA-1) |
| 2. Folder structure + `__init__.py` files | ✅ |
| 3. `.gitignore` | ✅ |
| 4. `requirements.txt` (bcrypt, pytest, ruff) installed in venv | ✅ |
| 5. `README.md`, `IDEAS.md`, `PROGRESS.md`, `.env.example` | ✅ |
| 5.5 ruff configured in `pyproject.toml` | ✅ `ruff check` and `ruff format` both clean |
| 6. `src/tracker/config.py` + `tests/test_config.py` | ✅ 5/5 tests pass |
| First commit + push | ✅ `7b3d309 chore: initial project setup for Masar` pushed to `origin/main` (2026-12-14) |

## Design decisions
- **Quick log (review note 3, 2026-12-14):** `core/quick_log.py` decides, the web only draws. **Main field** = the first field of the best type in the category's own order: number, then scale, then yes/no, then text. So Study gives duration, Sleep gives hours, Courses gives lessons, and a custom "Reading (title, pages)" gives pages. Users control it by ordering their fields, with no extra setting. **Presets:** minutes 15/30/45/60/90, hours 5-9, any other number 1/2/3/5/10, scale 1-5, yes/no; text has none. **Remembered:** only text fields (a subject or place repeats; a duration or score is a new answer each time), newest date wins, and for the same day the last saved wins (`sorted` is stable). Numbers are not pre-selected, on purpose: a pre-selected 45 could be saved by mistake. Web: native `<dialog>` + `showModal()` (focus trap, Esc, backdrop for free). It is a bottom sheet under 760px. HTMX: GET fills the window. POST returns the new card (same id, `outerHTML`), the toast via `hx-swap-oob`, and `HX-Trigger: log-saved` (app.js closes the window). On an error it returns `HX-Retarget` + `HX-Reswap`, so the window comes back with the message and what was typed. "رقم آخر" uses CSS `:has()` to show its box. Arabic UI text lives in `ui/web/labels.py` (a Jinja global). `python-multipart` added (FastAPI needs it to read forms). The demo keeps entries in memory only, and its POST has no CSRF yet (B2). The dev server needs `WATCHFILES_FORCE_POLLING=true`, because file events are missed on this machine.
- **Design system (A1, 2026-12-14):** `static/css/theme.css` holds every token (colors, font, sizes, spacing, radius, motion, overlay, blur). `components.css` uses `var(--...)` only, and a test forbids raw `#hex` there. Dark is the default (`:root`), light overrides the same names under `[data-theme="light"]`. `theme-init.js` picks the theme before the first paint (saved choice, else the system setting). Light mode has two peaches: `--accent` (button fill, dark text on it, 7.35:1) and `--accent-text` (text and selected icon, 5.7:1), because the light peach is only 1.9:1 on beige. `algorithms/contrast.py` = WCAG relative luminance + ratio, and `tests/ui/web/test_theme.py` reads theme.css and checks 16 pairs per theme. Font: IBM Plex Sans Arabic (OFL), Arabic + Latin subsets, 400/500/600, split by `unicode-range`. Icons: Lucide 0.468.0 (ISC), put inline by the `icon()` Jinja helper (only inline SVG can take `currentColor` and a CSS stroke width), whose name is checked by a regex so it can't leave `static/icons/`. htmx 2.0.4 is served locally. Jinja2 is built by hand with `autoescape=True` and `StrictUndefined`. FastAPI's `/docs`, `/redoc` and `/openapi.json` are off. Static links use `url_for(...).path` (path only), because full `http://` links break behind HTTPS. No inline `style=` or `on...=` attributes, so a strict CSP can be added in B2. Reduced motion: speeds set to 0 and animations end at once (the toast delay is kept). The reference image "مدوّني" added a page header (title + date, one small accent button). The `/design` page has no login and no data. It must be removed or hidden in production (IDEAS.md).
- **Web stack = FastAPI + Jinja2 + HTMX, not Streamlit (user's decision, 2026-12-14):** Streamlit re-runs the whole script on every click and limits the design. The server returns HTML, and HTMX swaps only the part that changed. Phase 3 order changed: design system first, then accounts, then the database, then the pages. Deployment moves from Streamlit Cloud (Streamlit apps only) to a host that runs FastAPI, such as Render. New web security rules in CLAUDE.md: signed cookie (HttpOnly, Secure, SameSite=Lax) with an idle timeout, CSRF on every changing request, Jinja2 autoescape always (no `|safe` on user text), rate limiting per IP on login and sign-up, and front-end files (htmx, fonts, icons) served locally with fixed versions.
- **Library menu (2026-12-14):** Main menu: Log, Recent, Reports, Library, Categories, Account. Menu numbers live only in `tests/support/cli_session.py`, so adding Library didn't touch `test_cli.py`. Add asks each detail and re-asks only the wrong one, using `resources.clean_title`, `validate_url`, `parse_rating` and `clean_note` (made public, like `parse_value` for entries). `add_resource` checks everything again anyway, because the UI check is for comfort, not safety. Browse: all categories or one, best rated first, with link and note lines only when present. Archived categories' resources stay hidden. Rate: Enter removes the rating. Delete needs a clear yes.
- **Reports menu (2026-12-14):** Main menu is now Log, Recent, Reports, Categories, Account (Library comes in 8c). `reports_menu.py` only asks and formats. `format_report` and `format_correlation` are pure functions returning lines, so they are tested without a session. Output is ASCII only. yes/no changes are shown in points ("+25 pts"). A week that isn't over says "(so far)". Charts: field list = number/scale fields of active categories, days 1–365 (Enter = 30), folder asked with Enter = Downloads. The file name is `masar-chart-<time>-<6 random hex>.png`: never user text (path traversal; tested with a category named `../../evil`), and unique even within the same second. Saved via the new `file_storage.write_bytes`, and an `OSError` is shown, not raised. Correlation: two fields from number/scale/yes-no, the second list leaves out the first, `analysis/reports.field_correlation` builds the daily table over all history with scale and yes/no averaged, and messages explain missing days, a constant field, direction, clarity, and "linked is not cause". Shared prompts: `ask_past_date` (now also used by entries) and `ask_folder` (now also used by export). Tests: `FakeConsole`, `run_session`, `LOGIN` and named menu numbers moved to `tests/support/cli_session.py` (pyproject `pythonpath` adds `tests`). The `ali` fixture moved to `tests/ui/conftest.py`. test_cli only changed its menu numbers to the named constants, because the main menu really changed.
- **Step 8 split into 8a/8b/8c (2026-12-14):** the step counts once for % when 8c is done. 8a is a pure refactor: code moved, not changed, with the old CLI tests as the safety net, and the test files not edited at all. `cli.py` keeps the start and main menus. Shared helpers go in `prompts.py`, each main-menu part in its own `*_menu.py` (the suffix avoids confusion with `core/entries.py` and `core/categories.py`). `texts.py` stays one file. `FakeConsole` moves to `tests/ui/conftest.py` in 8b, when a second UI test file needs it. 8b decisions: ASCII-only output (no arrows), yes/no change shown in points, chart file names never contain user text (path traversal), PNG saved via `file_storage.write_bytes` to Downloads by default, correlation table built in `analysis/reports.field_correlation` over the whole history.
- **Charts (2026-12-14):** `field_chart` and `time_split_chart` return a matplotlib `Figure`, or None when there is nothing to draw. They never call `plt.show()` and never save files. `to_png` makes PNG bytes in memory, and the UI saves them through `file_storage` (step 8). Built with the object style (`Figure()`), not `pyplot`: no hidden global figure, no window, no backend. Field chart: one line in one hue over the last `days` days (default 30). Every day is reindexed, so missing days are NaN and break the line. There is a dot on every value. Same-day scale values are averaged, numbers summed. The y axis is 1–5 for scale and starts at 0 for number. yes/no and text are refused (`ChartError`). Time split: ranked horizontal bars, largest on top, one hue, with an `Xh Ym` label at the end of each bar and no x axis. Not a pie, because angles are hard to compare. "Time" means any number field with unit `minutes`, so Sleep (hours) and lessons are left out. Only active categories, and categories with 0 minutes are hidden. Colors are module constants. Tests check the numbers inside the figure (line data, bar widths, labels, axis limits, PNG signature), and the images were also rendered and checked by eye. That caught `date - timedelta(hours=12)` doing nothing (a date has no hours), now fixed with `datetime.combine`. Arabic labels can't render in matplotlib yet (IDEAS.md, Phase 3).
- **Weekly report (2026-12-14):** `analysis/reports.build_weekly_report(username, week=None, now=None)` returns data (`WeeklyReport` → `CategorySummary` → `FieldSummary`, all frozen), not sentences. The English text is written in the UI (step 8), the Arabic one in the web app (Phase 3), and the same summed-up numbers go to Claude in Phase 4. By default it covers the last complete week (Sun–Sat) and compares it with the week before. Any date picks its whole week. The main number depends on the field type: number = total (plus `per_day` = total / days with a value), scale = average, yes/no = share of yes (0–1). Text fields are left out. Missing data is None, never 0. A % change needs both weeks. Streaks count up to today. Only active categories are included, in the user's order, and empty ones are shown too (0 days logged). `days_logged` counts distinct days, text-only entries included. Values are plain Python floats.
- **Library (2026-12-14):** `data/users/<name>/resources.csv` with `config.RESOURCE_COLUMNS`. Only the title is required. The URL is optional, but if given it must be http(s) with a host. Refused: any other scheme (javascript:, data:, file:, ...), any space or control character inside the URL (browsers drop tabs and new lines, so `java\tscript:` would still run), links that `urlsplit` can't parse, and links over 500 characters. The rating is optional (None = not rated yet, saved as an empty cell) and parsed with the same rules as a scale field. `rate_resource` exists because a resource is often rated after it is tried. Delete is a real delete, like entries. The category must exist and be active. Resources of archived categories are hidden unless `include_archived=True`, and they come back on restore. The list is ordered by `algorithms.ranking.rank`. Text is stored as typed: escaping happens on output (CSV at export now, `html.escape` in Phase 3). The export ZIP now includes `resources.csv` (neutralized), so "export all my data" stays true. Account deletion removes it with the user folder.
- **Ranking (2026-12-14):** `rank` works on any object with `title` and `rating` (a `typing.Protocol` with read-only properties), so `algorithms/` does not import `core/resources.py`. Sort key `(unrated, -rating, title.casefold())`: highest rating first, ties A to Z ignoring case, unrated (`rating = None`) last. No `reverse=True`, because it would flip the titles too. `rank` returns a new list, has no category filter and no limit (`[:3]` is enough). Rating is optional, because a resource is often added before it is tried, so step 5 allows None. The Bayesian average waits for Phase 3 (IDEAS.md).
- **Correlation (2026-12-14):** Pearson's r via pandas `Series.corr`, checked in tests against a hand-worked example (r = 0.6). Only days where both fields have a value are used. At least `config.CORRELATION_MIN_DAYS = 14` shared days are needed, or r is None. A field that never changes also gives None. `Correlation(r, days)` is a frozen dataclass, and `strength` (none <0.1, weak <0.3, moderate <0.5, strong) and `is_clear` are properties computed from r and days, so they can never disagree. `is_clear` uses the rule of thumb |r| ≥ 2/√(days+2), close to the 95% test without scipy. Any two different fields can be compared, even from the same category (the user chose this over CLAUDE.md's "two different categories"). A field with no data gives 0 days, not an error. We say "linked", never "because of". Lag and auto-discovery are in IDEAS.md.
- **Fix to `daily_table` (2026-12-14):** summing same-day values was wrong for scale and yes/no (focus 4 + 5 = 9). `daily_table(frame, average=[...])` now averages the listed columns. The caller knows the field types and passes the scale and yes/no fields.
- **Weekly stats (2026-12-14):** `stats.py` takes plain `(date, category, field, value)` tuples, not `Entry`, so `algorithms/` never depends on `core/`. number and scale are kept. yes/no becomes 1/0, so the weekly average is the success rate, and `bool` is checked before `int` because `True` is an int in Python. text is dropped. Weeks start on Sunday (`config.WEEK_START = 6`) and are named by that day. In the wide daily table, a day without a value is NaN, not 0 ("not logged" is not "zero"), and values on the same day are added up. `percent_change` returns None when the old value is 0. (`compare_weeks` was removed in step 6: it compared totals only and filled missing weeks with 0, which the report couldn't use. Lesson: design a function once its caller is known.) Empty data returns empty tables with the right columns, never a crash.
- **Streaks (2026-12-14):** any entry in a category makes the day count, even `goal_met = no`, because a streak measures the logging habit. Grace day: no entry today but one yesterday keeps the streak alive. Dates after today are ignored. The functions are pure (dates in, number out), and the reports step feeds them dates. `today` is passed in, from `entries.today(username)`. Plain loops, no pandas.
- **Phase 2: Claude writes the code, including `streaks.py` (2026-12-14).** CLAUDE.md says the user writes the simple algorithms himself. The user chose to supervise and learn from the explanations instead, as in Phase 1. Each algorithm is still explained step by step before it is written, and line by line after.
- **Working arrangement (2026-12-14):** The user supervises and Claude runs the commands. Claude still stops after each goal/phase. Git commit/push stays with the user unless they say otherwise.
- **`pyproject.toml`:** Holds the pytest and ruff settings in one standard file instead of several config files.
- **pytest `pythonpath = ["src"]`:** Lets tests import `tracker` without installing the package.
- **`--import-mode=importlib`:** Lets test files in different folders share a name (for example `tests/auth/test_x.py` and `tests/core/test_x.py`).
- **ruff in `requirements.txt`:** Not in a separate dev file. Simpler for now, and anyone who clones the repo gets the same style tool.
- **config paths come from `__file__`:** The app finds `data/` no matter which folder it is run from.
- **Empty module files (`rules.py`, `entries.py`, ...) were NOT created yet.** Each one is created in its own Phase 1+ step, with an explanation first.
- **Lockout length = 15 minutes:** CLAUDE.md says "temporary lock" without a number. This can be changed in `config.py`.
- **Project name = "مسار" / Masar (2026-12-14):** The display name is Arabic. The GitHub repo and `pyproject.toml` use the Latin form `masar`, because GitHub repo names only accept English letters, digits, `-`, `_` and `.`. The Python package stays `tracker`, because it describes what the code does and renaming it would change every import for no gain.
- **Validators return a list of error messages (2026-12-14):** An empty list means valid. The user sees every problem at once instead of fixing them one by one.
- **`re.fullmatch` for usernames:** `$` in a regex also accepts a trailing `\n`, so `re.match` would let `"ali\n"` through.
- **Extra 72-byte password check (`PASSWORD_MAX_BYTES`):** bcrypt reads only the first 72 bytes. An Arabic letter is 2 bytes, so 64 characters can be up to 128 bytes. We keep the 8-64 character rule and also reject anything over 72 bytes.
- **User-facing messages are constants at the top of `rules.py`:** One place to find and translate them later. Tests compare against these constants, not copied text.
- **`verify_password` returns False on a damaged hash:** bcrypt raises `ValueError` for a non-bcrypt hash. Catching it means a broken `users.json` fails the login instead of crashing the app.
- **Hashes are stored as `str`:** bcrypt returns bytes, but JSON can only hold text, so `hash_password` decodes the hash to UTF-8.
- **Test fixture with `scope="module"`:** bcrypt takes about 0.25 s per hash on purpose, so the test file hashes the shared password once instead of in every test.
- **`file_storage.py` JSON part written early (approved 2026-12-14):** `accounts.py` needs JSON now, and CLAUDE.md says `file_storage.py` is the only module that touches files. Step 7 will add the CSV functions.
- **Atomic JSON writes:** `write_json` writes to a temp file in the same folder, then `os.replace` swaps it in. A crash mid-write never leaves a half-written `users.json`.
- **`read_json` raises on a damaged file:** Returning `{}` would make the next save erase every account. A missing file returns `{}`, because that is the normal first run.
- **`users.json` holds more than username + hash (approved 2026-12-14):** `{"users": {name: {password_hash, created_at}}, "login_attempts": {name: {failed, locked_until}}}`. The lockout must survive an app restart, and none of these fields are secret.
- **Accounts design (approved 2026-12-14):** One generic login error. A dummy-hash check for unknown usernames, so response time doesn't reveal whether a name exists. Failed attempts are counted for ANY well-formed username, so the lock message doesn't reveal it either. Locked accounts reject even the correct password. Times are stored in UTC. Functions take an optional `users_file` path (tests use `tmp_path`) and `login` takes an optional `now` (tests skip ahead 15 minutes). Errors are raised as `AccountError` / `LoginError`.
- **`BCRYPT_ROUNDS` lives in `config.py` (12):** `tests/conftest.py` lowers it to 4 for every test with `monkeypatch`. This took the test suite from 35 s down to about 4 s. The real app always uses 12.
- **The dummy hash is built on first use (`@cache`), not at import:** It uses the same `BCRYPT_ROUNDS` as real hashes, so the timing protection stays accurate. It is also not computed when nobody needs it.
- **The 5th wrong password shows the "locked" message straight away:** The user doesn't have to try a 6th time to find out.
- **Templates are frozen dataclasses (`Field`, `Category`) (2026-12-14):** Typos in attribute names show up straight away. `frozen=True` and tuples mean a shared template can't be changed by accident. `dataclasses.asdict` turns one into plain data for JSON. Note: `asdict` keeps tuples as tuples, and `json.dump` writes them as lists.
- **Every activity uses the same `duration` field (number, minutes):** Phase 2 can then compare time across categories. Sleep uses `hours` instead.
- **Field names are stable English snake_case keys:** They are saved in `entries.csv`, so renaming one would split old entries from new ones. Translated labels for the UI come later.
- **`parse_value(field_type, raw)` checks and converts in one step (2026-12-14):** number → float, scale → int, yes/no → bool, text → str. It raises `ValidationError` for user mistakes, and a plain `ValueError` for an unknown field type (that is a bug in our code). It uses a dispatch table (`_PARSERS`) instead of an if/elif chain.
- **Number rules (approved):** Negatives are rejected. `nan` and `inf` are rejected, because `float()` accepts them and they would turn every average into nan. Arabic digits work, and the Arabic decimal separator `٫` is converted to `.`.
- **Text max 200 characters (`TEXT_MAX_LENGTH`, approved).**
- **Validate on input, escape on output:** Text is stored exactly as typed (e.g. `=1+2`). ⚠️ **When we build data export (C2c),** cells starting with `=`, `+`, `-` or `@` must be neutralized (CSV/formula injection in Excel). The same idea applies to `html.escape` in Phase 3.
- **Tests: wrap message constants in `re.escape` when using `pytest.raises(match=...)`:** `match` is a regex, so `(y/n)` in a message broke the match.
- **`file_storage.user_file(username, filename)` builds every per-user path (approved 2026-12-14):** It is a defense-in-depth guard against path traversal. Layer 1: the username must match `USERNAME_PATTERN`. Layer 2: the resolved path must sit inside `data/users/<username>/`. Every later per-user file (entries, resources, export) must use it.
- **`conftest.py` redirects `DATA_DIR` / `USERS_DIR` / `USERS_FILE` to `tmp_path` in every test (approved):** Tests can never touch the real `data/`. To make this work, `accounts.py` defaults changed from `users_file=config.USERS_FILE` to `None`, resolved inside the function. Python computes default arguments once, when the module loads.
- **Category rules (approved):** Names are 1-30 characters, Arabic allowed (they never become paths), and unique ignoring case (`casefold`). Field keys are English snake_case, 30 characters max, auto-normalized (`"Pages Read"` → `pages_read`). 1-10 fields per category. A unit is only allowed on number fields. No renaming categories in Phase 1, because entries store the category name.
- **`config.json` shape:** `{"categories": [asdict(Category), ...]}`. Code outside `categories.py` only ever sees `Category` / `Field` objects.
- **CSV is always rewritten in full, never appended (approved 2026-12-14):** An interrupted append leaves half a row and damages the file. About 9,000 rows a year rewrite in milliseconds, so safety wins (YAGNI).
- **Strict CSV columns (approved):** `read_csv` raises if the header or a row's cell count is wrong. `write_csv` raises if a row's keys aren't exactly the columns, or a value isn't `str`. It checks before touching the disk.
- **CSV encoding (approved):** Write `utf-8`, read `utf-8-sig`, so a file re-saved by Excel (with a BOM) still loads. Files are opened with `newline=""` so Windows doesn't add blank lines.
- **`_atomic_write(path, write_contents, newline)` (approved):** Shared by `write_json` and `write_csv` (DRY), so there is one place to fix the safe-write logic.
- **Storage only handles text:** Turning `True`/`45.0` into `"yes"`/`"45"` and back is `entries.py`'s job, because it knows each field's type.
- **Entries design (approved 2026-12-14):** `entry_id` = `uuid4().hex`, so we never read the file to find the next number and deleted ids are never reused. Past dates are allowed and future dates refused, where "today" is in the user's time zone. Any field may be skipped, but at least one must be filled. Several entries per category per day are allowed. Deleting an entry is a real delete (it's a typo fix); categories get archived instead.
- **`tzdata` added to requirements:** Windows has no time zone database, so `ZoneInfo("Asia/Riyadh")` failed without it.
- **The time zone lives in the user's `config.json` (`"timezone"` key, default `Asia/Riyadh`):** `entries.set_timezone` rewrites only that key and keeps the categories.
- **Values in the CSV:** `True`/`False` → `"yes"`/`"no"`, and whole floats → `"45"` (not `"45.0"`). Reading back uses the field type from the user's categories. Reading does not re-apply validation rules, so old data stays readable if a rule changes later. An unknown field type falls back to text.
- **`update_entry`:** Empty answers keep the old value. The date and category don't change. The new rows go where the old ones were, so the file order is kept.
- **`PROJECT_MAP.md` (2026-12-14):** An Arabic map of every file with status marks, requested by the user. **Update its marks after every finished step**, together with this file.
- **Archiving = an `archived: bool = False` field on `Category` (approved 2026-12-14):** One source of truth, not a separate list. Files saved earlier have no key, so `item.get("archived", False)` keeps them working (backward compatibility). `_set_archived` changes the flag in place, so a restored category keeps its position.
- **Archived categories:** `list_categories` returns active ones only, unless `include_archived=True`. `get_category` refuses archived ones unless `include_archived=True`. Adding a name that is in the archive is refused, with a hint to restore it. No new entries in an archived category, but its old entries can still be edited or deleted. ⚠️ `entries._field_types` must include archived categories, or old values come back as text.
- **Archiving single fields is postponed** to Phase 3, together with editing fields (see IDEAS.md).
- **`change_password` checks the current password through `login()` (2026-12-14):** Wrong guesses on the change screen are counted and locked exactly like on the login screen, so someone at an unlocked computer can't guess the password without limit. The new password is checked first (rules, and it must differ from the old one), so a weak request never runs bcrypt or counts an attempt. The "Current password is wrong" message is specific, because the user is already logged in.
- **`AccountLockedError(LoginError)`:** A subclass, so code can tell "locked" from "wrong password" without comparing message text. Old code catching `LoginError` still works.
- **Recovery codes (2026-12-14):** 8 codes of 8 characters, generated with `secrets` (not `random`, which is predictable). The alphabet has 31 symbols, with no 0/O/1/I/L. Only bcrypt hashes are stored, in `users[name]["recovery_codes"]`. Input is forgiving (case, spaces and dashes are ignored). A used code is deleted. `create_account` now returns `NewAccount(username, recovery_codes)`, the only time the codes exist in plain text.
- **One shared lockout for passwords and recovery codes:** `_check_with_lockout(username, check, failed_message, ...)` holds the generic message, dummy-work timing protection and lockout in one place. `login` and `recover_account` both use it. Without the shared counter, attackers would guess codes instead of passwords.
- **`find_matching_code` always does `RECOVERY_CODE_COUNT` bcrypt checks:** It pads with the dummy hash and never stops early, so timing reveals neither whether the user exists nor how many codes are left. Cost: about 2 s per recovery, and sign-up is about 2 s slower (8 hashes). Acceptable for rare operations.
- **`regenerate_recovery_codes` needs the current password:** It goes through `_confirm_password`, i.e. `login()` with the lockout, shared with `change_password`. Old codes stop working.
- **`recover_account` checks the new password first,** so a weak password never spends or even checks a code.
- **Export = one ZIP (2026-12-14):** It holds `entries.csv`, `settings.json` (time zone + all categories, archived too), `account.json` (username, created_at, recovery_codes_left, exported_at) and `README.txt`. The name is `masar-export-<user>-<YYYYmmdd-HHMMSS>.zip`, written to a folder the caller chooses (the CLI picks it in step 9). It lives in a new `core/export.py`, because it combines auth + categories + entries, and `auth/` must not know about entries.
- **No hashes in the export:** They are useless to the user, and a leaked export would allow offline cracking. `accounts.account_summary` returns safe fields only.
- **CSV injection handled at export (output), as planned:** `neutralize_cell` prefixes `'` to cells starting with `= + - @ \t \r` (OWASP). The stored data is unchanged. The exported CSV starts with a BOM so Excel shows Arabic correctly.
- **`_atomic_write(..., binary=True)`:** Supports `write_zip`. ZIP files are bytes, not text.
- **Export needs no password in the CLI** (the user is logged in and nothing changes). ⚠️ Revisit in Phase 3 (web): consider re-authentication before export.
- **`delete_account(username, password, confirmation)` (2026-12-14):** Two confirmations. Typing the username stops accidents, and is checked first (no bcrypt, no attempt counted). The password goes through `_confirm_password` with the lockout, which stops someone else at an unlocked computer.
- **Deletion order: data folder FIRST, then the account entry:** A failure in between leaves an account with no data, which is safe and can be retried. The reverse order could leave an orphan folder that a future sign-up with the same name would inherit (a privacy leak). This is tested by breaking `shutil.rmtree`.
- **`file_storage.delete_user_folder` and the shared `_user_dir` guard:** The resolved folder must sit directly inside `USERS_DIR` (never `USERS_DIR` itself, never elsewhere, links followed). `user_file` uses the same guard. Exports saved outside `data/` are the user's own copies and are not touched.
- **CLI split into 3 files (2026-12-14):** `ui/texts.py` (all CLI text, for easy translation, as CLAUDE.md asks), `ui/console.py` (`Console` with `ask` / `ask_secret` / `show`, so tests inject a `FakeConsole` with scripted answers), `ui/cli.py` (menus only, no app rules). Values are checked field by field as they are typed (re-ask on error), and the core functions re-check them anyway. New passwords are typed twice. Recovery codes stay on screen until Enter is pressed.
- **`entries.value_to_text` is public:** It is used by both the CSV and the CLI display (DRY).
- **Installable package:** `pyproject.toml` has `[build-system]` (setuptools, `src/` layout), `dependencies`, and `[project.scripts] masar = "tracker.main:main"`. `pip install -e .` gives the `masar` command, and code edits show without reinstalling.
