# Progress

## Current status
- **Phase:** 1 (accounts, categories, entries: CLI). Started 2026-12-14.
- **Next step:** Phase 1, Part A, step 2: `auth/passwords.py` (bcrypt hash + verify). Explain hashing, encryption vs hashing, and salt first.

## Phase 1: in progress
| Step | Status |
|---|---|
| A1. `auth/rules.py` + `tests/auth/test_rules.py` | ✅ 33/33 tests pass (whole suite), ruff clean |
| A2. `auth/passwords.py` | ⏳ Next |
| A3. `auth/accounts.py` | |
| B4–B6. `templates.py`, `validation.py`, `categories.py` | |
| C7–C8.5. `file_storage.py`, `entries.py`, archiving | |
| C2. Account management | |
| D9. `cli.py` + `main.py` | |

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
