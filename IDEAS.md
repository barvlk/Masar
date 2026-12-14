# Ideas (postponed)

Ideas we'll consider later, so they don't distract from the current phase.
For each one: the idea, which phase it fits, and how complex it is.

## Clean up old login attempts
- **Idea:** Remove `login_attempts` entries whose lock has expired, or that are older than a day. Right now every wrong login for a new name adds an entry to `users.json`, and nothing removes it.
- **Phase:** 3. The `login_attempts` table can delete old rows with one query. Not urgent for a local CLI.
- **Complexity:** Low.

## Per-field min/max for numbers
- **Idea:** Let a custom number field set its own range, e.g. "weight change" from -10 to 10, or "sleep hours" from 0 to 24. Right now every number must be 0 or more, with no upper limit.
- **Phase:** Late Phase 1 (custom categories) or Phase 3 (the `fields` table can hold `min_value` and `max_value` columns).
- **Complexity:** Low to medium. Add optional `min`/`max` to `Field`, and `_parse_number` checks them.
