# Progress

## Current status
- **Phase:** 0 (project setup). All steps are done. **Waiting for approval to start Phase 1.**
- **Next step:** Phase 1, Part A, step 1: `auth/rules.py`. Only after the explicit "انتقل للمرحلة 1".

## Phase 0: done
| Step | Status |
|---|---|
| 1. Python 3.13.17 installed (user scope, via winget) + `venv` created | ✅ |
| 1.5 `git init -b main` (local only) | ✅ GitHub repo + remote **not created yet**. Waiting for the user. |
| 2. Folder structure + `__init__.py` files | ✅ |
| 3. `.gitignore` | ✅ |
| 4. `requirements.txt` (bcrypt, pytest, ruff) installed in venv | ✅ |
| 5. `README.md`, `IDEAS.md`, `PROGRESS.md`, `.env.example` | ✅ |
| 5.5 ruff configured in `pyproject.toml` | ✅ `ruff check` and `ruff format` both clean |
| 6. `src/tracker/config.py` + `tests/test_config.py` | ✅ 5/5 tests pass |
| First commit | ⏳ Not done. The user runs it (CLAUDE.md rule 8). |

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
