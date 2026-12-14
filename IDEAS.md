# Ideas (postponed)

Ideas we'll consider later, so they don't distract from the current phase.
For each one: the idea, which phase it fits, and how complex it is.

## Clean up old login attempts
- **Idea:** Remove `login_attempts` entries whose lock has expired, or that are older than a day. Right now every wrong login for a new name adds an entry to `users.json`, and nothing removes it.
- **Phase:** 3. The `login_attempts` table can delete old rows with one query. Not urgent for a local CLI.
- **Complexity:** Low.
