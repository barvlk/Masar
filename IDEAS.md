# Ideas (postponed)

Ideas we'll consider later, so they don't distract from the current phase.
For each one: the idea, which phase it fits, and how complex it is.

## Connect other apps (steps and more)
- **Idea:** Let steps (and similar numbers) come in automatically instead of being typed. Ways, easiest first:
  1. **A phone shortcut** (Apple Shortcuts on iPhone, an automation app such as Tasker on Android) reads today's steps from the phone's health app every night and posts them to Masar with a personal token. Recommended: no mobile app needed, works on both phones.
  2. **File import:** upload an export from a health app.
  3. **Direct web APIs** with OAuth (Fitbit, Garmin, Strava...), synced by the server.
  4. Apple Health / Android Health Connect store data ON the phone, with no web API: reaching them directly needs a real mobile app.
- **What it needs:** a public HTTPS server (after deploy, F13). A personal API token per user, stored hashed like a password, that the user can revoke. It may only ADD entries (no read, no delete), so a leaked token does little harm. Rate limits. Token auth instead of the cookie, so no CSRF on that endpoint. The saving itself is unchanged: it calls `entries.add_entry`, like the quick log (the "Walking" template already has a `steps` field).
- **Privacy:** steps are health data: opt-in only, clearly explained, and the token can be revoked at any time.
- **Phase:** after deployment (end of Phase 3, or Phase 5).
- **Complexity:** medium for the shortcut route; high for direct OAuth integrations.

## More templates, suggested by profile and name
- **Idea:** Add templates such as period tracking, reading, fasting and water. Order the suggestions by the profile's age and gender (e.g. period tracking is suggested to women, but anyone can find it by search). Typing a name like "دورة" or "قراءة" offers the matching template before building a custom one.
- **Phase:** 3, with the categories page (D8), or right after it.
- **Complexity:** Low. A keyword table + a filter on the profile. Nothing leaves the server.

## AI-suggested fields for a custom category
- **Idea:** The user types any category name, Claude suggests fields (name, type, unit), and the user edits them before saving.
- **Phase:** 4 (with the Claude API).
- **Complexity:** Medium.
- **⚠️ Privacy:** Category names can be health data ("دورتي الشهرية"). Send only the name, never entries, and only after the user agrees, the first time.

## A "date" field type
- **Idea:** Today a field is number, text, yes/no or scale. Some categories need dates (the start of the next period, a deadline). Add a `date` type (validation, CSV storage, UI picker), plus things like "days since the last one" and "expected next".
- **Phase:** 3 or later.
- **Complexity:** Medium. It touches validation, entries and the reports.

## Server-side sessions
- **Idea:** Keep a `sessions` table (random id, user, created, last seen). The cookie then holds only the id. Logout deletes the row, so a copied cookie dies at once. "Log out everywhere" becomes possible, and an absolute lifetime (e.g. 7 days) on top of the 30-minute idle timeout.
- **Phase:** 3, with the database (C3/C4).
- **Complexity:** Low to medium.
- **Status:** ✅ Done in C4b-2 (2026-12-15): `auth/sessions.py`, idle 30 days + total 90 days, and a password change logs out everywhere. Still open: a "log out everywhere" button and a list of open sessions in Settings.

## Hide the /design demo page in production
- **Idea:** `/design` is a workbench with no login. Mount it only when a `DEBUG` setting is on, or delete it once all pages exist.
- **Phase:** 3, step F13 (deploy) at the latest.
- **Complexity:** Low.

## Per-field min/max for numbers
- **Idea:** Let a custom number field set its own range, e.g. "weight change" from -10 to 10, or "sleep hours" from 0 to 24. Right now every number must be 0 or more, with no upper limit.
- **Phase:** Late Phase 1 (custom categories) or Phase 3 (the `fields` table can hold `min_value` and `max_value` columns).
- **Complexity:** Low to medium. Add optional `min`/`max` to `Field`, and `_parse_number` checks them.

## Rename a category, edit its fields, archive a single field
- **Idea:** Let the user rename a category, add a field to it later, or archive one field. Archiving keeps the field's definition so its old values still read correctly, the same way category archiving works.
- **Why it waits:** In Phase 1, `entries.csv` stores the category **name**, so a rename would split old entries from new ones. Adding a field is safe. Removing one should archive it, not delete it.
- **Phase:** 3. The `categories` table gives each category a stable `category_id`, and entries point to that, so a rename becomes a one-row update.
- **Complexity:** Low in Phase 3. Medium if done in Phase 1, because every row in `entries.csv` would need rewriting.

## Correlation with a one-day lag
- **Idea:** Compare one field with another field on the **next** day, e.g. last night's sleep with today's study, instead of the same day.
- **Phase:** Late Phase 2 or Phase 3. `correlate` would shift one column by a day (`Series.shift`) before pairing.
- **Complexity:** Low in code. The harder part is explaining the result clearly in the report.

## Find all correlations automatically
- **Idea:** Instead of the user picking two fields, check every pair and show the strongest links.
- **Watch out (multiple comparisons):** With 20 pairs at 95% confidence, about one will look "clear" by pure luck. A fix is a stricter limit when many pairs are checked (e.g. divide the 5% by the number of pairs), and wording like "worth watching", not "found".
- **Phase:** 4 (fits the AI weekly review), or Phase 3 as a page.
- **Complexity:** Medium. The loop is easy; being honest about luck is the hard part.

## Rank resources by how much they were used (Bayesian average)
- **Idea:** Once entries link to resources (Phase 3, step 7), a resource can get a rating per use. Rank by a Bayesian average: `(C * m + sum of ratings) / (C + number of ratings)`, where `m` is the average rating over all resources and `C` is how many ratings we "trust" (e.g. 5). One 5-star rating is pulled toward the average, and ten 4.5 ratings mostly keep their own value.
- **Why it waits:** In Phase 2 each resource has a single rating, so there is nothing to average.
- **Phase:** 3 (with `entry_resources`).
- **Complexity:** Low. Only `_sort_key` in `ranking.py` changes.

## Let each number field choose "total" or "average" in reports
- **Idea:** The weekly report shows a number field's total (right for study minutes) and its per-day value. For fields like sleep hours, the per-day value is the one that matters, but the field type alone can't tell us that. Add an optional `summary: "total" | "average"` to `Field`, set to "average" for Sleep's hours in the templates, and let custom fields pick.
- **Phase:** 3 (a column in the `fields` table), or late Phase 2 if the report feels wrong in daily use.
- **Complexity:** Low. `Field` gets one optional attribute, and `reports._main_number` reads it.

## Arabic text in charts
- **Problem:** matplotlib doesn't join Arabic letters or write right-to-left, and its default font has no Arabic letters. A custom category named "قراءة" shows as boxes or separate letters in `analysis/charts.py`.
- **Options:** (a) add `arabic-reshaper` + `python-bidi` and an Arabic font (e.g. IBM Plex Sans Arabic, the web font we picked) and pass every label through them; (b) in the web app, draw charts with a web tool that handles Arabic natively and keep matplotlib for the CLI.
- **Phase:** 3, when the Arabic web interface is built. The CLI and the templates are in English, so it only shows with Arabic custom names today.
- **Complexity:** Low to medium.

## Picture backgrounds (dropped 2026-12-16, kept here in case)
- **Idea:** a background picture behind the pages (gallery, own upload, daily), with the accent color taken from it by K-Means.
- **Status:** built (upload, K-Means, accent from the picture) and then removed at the user's request: he didn't like it. The page keeps the theme's plain ink/beige background; the accent is amber or one of 8 calm colors.
- **If it comes back:** the code is in git history: K-Means `4e5d831`, accent from a picture `f0bdae6`, upload `62e8d4c`, accent modes `a58c93d`.
- **Complexity:** Medium (mostly restoring and reviewing old code).


## Streaks with friends, at the top of Today (asked for 2026-12-22)
- **Idea:** A small row at the top of Today: each friend and the streak the two of you keep. A day counts only if BOTH logged that day.
- **Recommended rule:** per path, by invitation. One invites the other to a streak on a path (e.g. Gym), the other accepts and picks their own matching path. A day counts when both logged in that path.
- **The other rule:** any entry in any path counts. Simpler, but "together" means little (one studied, the other slept).
- **Privacy:** a shared streak tells a friend on which days you logged, so it needs both people's yes, and either can stop it. Only the count and "logged today or not" are shown, never the entry.
- **How:** the days both logged (`set_a & set_b`) go into the existing `algorithms/streaks.current_streak`: no new algorithm. A new table keeps the two people, their two paths and the status (a migration that only adds a table).
- **Phase:** 3 (after friends P1-P4). **Complexity:** Medium: the counting is easy; inviting, accepting and stopping is most of the work.
- **Status:** the user picked per path, by invitation (2026-12-22). S1 (table + rules) built; S2 (friend's page) and S3 (Today) left.
