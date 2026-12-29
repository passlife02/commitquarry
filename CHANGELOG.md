# Changelog

## 1.0.0 — 2026-12-29

- First public release of CommitQuarry: pure terminal / library, no web UI.
- `load_history`: reads `git log --all --numstat` with filters for date, author, path and merge policy; UTF-8 safe parser; chronological output.
- `report`: summary, author leaderboard, weekday/hour rhythm, ranked hotspots, co-change coupling.
- `hotspots`, `coupling`, `authors`, `reviewers --for PATTERN` subcommands.
- terminal / Markdown / JSON renderers; `--output`; JSON `schema: 1`.
- zero runtime dependencies; safe on empty repositories and clean error on non-repositories.
- 11 tests using synthetic Git repositories; CI on Python 3.10–3.13.
