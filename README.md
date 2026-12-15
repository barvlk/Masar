# مسار (Masar)

A flexible personal tracker for daily life: study, gym, sleep, courses, gaming, outings, or any category you define yourself. You can see your progress in reports and charts.

> 🚧 **Work in progress.** Phases 1 and 2 (accounts, categories, daily entries, reports, charts and a resource library, all in the terminal) are done. See [PROGRESS.md](PROGRESS.md).

## What works today (Phases 1 and 2)
- **Accounts:** sign up, log in, change your password, and delete your account with all its data. Passwords are bcrypt-hashed, and 5 wrong tries lock the account for 15 minutes.
- **Email (web, Phase 3):** every account has a confirmed email. Forgot your password? A one-time link (30 minutes) lets you choose a new one, logs out every device, and emails you a notice. (This replaced the earlier recovery codes.)
- **Categories:** ready-made templates (Study, Gym, Sleep, Courses, Gaming, Outings), or your own with `number`, `text`, `yes/no` and `scale` (1–5) fields. Archive a category without losing its history.
- **Daily entries:** log, list, edit and delete entries. "Today" follows your time zone.
- **Weekly report:** for each category, the days logged, current and best streak, and each field's total or average compared with the week before.
- **Charts:** any number or 1–5 field over time, and how your time is split between categories, saved as PNG.
- **Correlation:** are two fields linked (for example sleep and focus)? Shown with how many days it's based on, and whether it's clear enough not to be luck.
- **Library:** save resources (videos, courses, books, people) per category, with a rating and a note, best rated first. Only `http://` and `https://` links are accepted.
- **Export:** all your data (entries and library) in one ZIP, Excel-ready.

## Planned features
- Accounts with a username and password (bcrypt-hashed). Each user sees only their own data.
- Ready-made category templates, or custom categories with `number`, `text`, `yes/no` and `scale` (1–5) fields.
- A web app (FastAPI + Jinja2 + HTMX) with an Arabic RTL interface and a database (Phase 3).
- Linking entries to resources, weekly goals, and sharing a resource list.
- AI weekly reviews and progress predictions.

## Getting started
Requires **Python 3.11+**.

```powershell
git clone <repo-url>
cd masar
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .    # installs the `masar` command
```

Then start the app:
```powershell
masar
```

## Development
```powershell
pytest              # run the tests
ruff check .        # find style problems and likely bugs
ruff format .       # auto-format the code
```

### Database changes (migrations)
The app creates and updates its database by itself on start (Alembic migrations in
`src/tracker/storage/migrations/versions/`). After changing a table in
`src/tracker/storage/database.py`, write the matching migration:
```powershell
python -m alembic revision --autogenerate -m "what changed"   # first draft, then review it
python -m alembic upgrade head                                 # apply it
```
`tests/storage/test_migrations.py` fails if the migrations and `database.py` disagree.

Migration `0002` makes an email required. A database with accounts from before it needs
an address for each, given on the command line (so no real address is ever in the code):
```powershell
python -m alembic -x email.<username>=<address> upgrade head
```

### Email
With `MASAR_DEV=1`, emails (confirmation and reset links) are printed in the terminal
running the server, not sent: copy the link into the browser. On a real server, set
`MASAR_BASE_URL` and the `MASAR_SMTP_*` / `MASAR_MAIL_FROM` settings (see `.env.example`).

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
