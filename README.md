# مسار (Masar)

A flexible personal tracker for daily life: study, gym, sleep, courses, gaming, outings, or any category you define yourself. You can see your progress in reports and charts.

> 🚧 **Work in progress.** Phase 0 (project setup) is done. See [PROGRESS.md](PROGRESS.md).

## Planned features
- Accounts with a username and password (bcrypt-hashed). Each user sees only their own data.
- Ready-made category templates, or custom categories with `number`, `text`, `yes/no` and `scale` (1–5) fields.
- Daily entries, streaks, weekly stats and correlations between categories.
- A resource library for each category (tutorials, exercises, people who explain things well), with ratings.
- A command-line interface first, then a Streamlit web app with an Arabic RTL interface.
- AI weekly reviews and progress predictions.

## Getting started
Requires **Python 3.11+**.

```powershell
git clone <repo-url>
cd masar
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Development
```powershell
pytest              # run the tests
ruff check .        # find style problems and likely bugs
ruff format .       # auto-format the code
```

## Project structure
```
src/tracker/
├── config.py     # paths and constants
├── auth/         # accounts and password security
├── core/         # categories, entries, resources
├── storage/      # the only layer that reads and writes files or the database
├── algorithms/   # streaks, stats, correlation, ranking
├── analysis/     # reports and charts
├── ai/           # AI weekly summary
└── ui/           # CLI and web interfaces
tests/            # pytest tests
data/             # user data (git-ignored, never uploaded)
```

Each folder has one job. Because of that, switching from the CLI to the web app, or from CSV files to a database, means changing only one folder.
