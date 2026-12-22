# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this project is

`mtp` ingests noisy Teams transcripts for the user (an engineering/delivery manager; name set via `MTP_ME`) into SQLite,
extracts summaries/decisions/action items with an LLM, and tracks action items across meetings.
Full docs live in [docs/](docs/); start with [docs/architecture.md](docs/architecture.md).

## Commands

```bash
python -m mtp ingest [--rebuild]   # parse data/meeting_transcripts/ -> meetings.db (idempotent)
python -m mtp rename-plan          # dry run: writes data/rename_plan.csv
python -m mtp rename-apply         # executes data/rename_plan.csv, logs to rename_log
python -m mtp stats | show <id> | open-actions [name] | load <extraction.json>
python -m mtp.gemini <id>...       # 3-pass extraction, writes data/extractions_gemini/mNNN.json and loads it
python -m mtp.compare [--a ... --b ... --labels A B --out ...]   # HTML comparison report
python -m mtp.score [--dir ... --verdicts ...]                    # recall vs manual verdicts
python -m mtp mom <folder>|--all|--new <slug>   # folder of sources under moms/ -> mom.json + MOM.xlsx (see docs/mom.md)
```

No build step, no test suite. Core is stdlib only (Python 3.12+); `mtp/mom.py` additionally needs `pyyaml` and `openpyxl` (`requirements.txt`).

## Code map

- `mtp/parse.py`: transcript parsing, caption de-duplication, content hashing. No LLM.
- `mtp/titles.py`: rule-based titles and filenames. No LLM.
- `mtp/cli.py`: DB connection, ingest, rename, show, open-actions, `load` (extraction JSON -> DB).
- `mtp/gemini.py`: Gemini REST client + 3-pass extraction + merge.
- `mtp/compare.py`, `mtp/score.py`: evaluation of extraction runs.
- `mtp/mom.py`: folder-based MOM generator (Gemini draft -> `mom.json` -> Excel). Independent of `meetings.db`.
- `schema.sql`: schema; `cli.connect()` re-applies it (`IF NOT EXISTS`) on every connection.

## Conventions and gotchas

- **Secrets:** `.env` contains `GEMINI_API_KEY`. Never print, log, commit or paste it. Redact when inspecting.
- **Git repo, public-safe:** `.gitignore` excludes `.env`, `meetings.db`, `data/` (transcripts, extraction runs, reports, rename plan; CLI paths like `--a extractions` are relative to `cli.DATA`) and `moms/` (they contain real names/transcript content). Copy `.env.example` to `.env` and fill it in.
- **Idempotency matters.** `ingest` skips files already known (by original/current/renamed filename). `load` skips meetings whose `processed_at` is set. To re-extract a meeting, clear `processed_at` and delete its decisions/action_mentions first, or rebuild.
- **`ingest --rebuild` deletes `meetings.db`.** That also destroys all LLM-derived data (summaries, actions, statuses, user-confirmed mentions). Confirm with the user first.
- **`rename-apply` moves real files** in `data/meeting_transcripts/`. Always run `rename-plan` first and let the user review the CSV. `original_filename` is never changed; renames are logged in `rename_log`.
- **Duplicates** are kept as `meetings` rows with `duplicate_of` set but their utterances are not stored; files go in `data/meeting_transcripts/duplicates/`.
- **The user is whoever `MTP_ME` names in `.env`** (`cli.ME`); `people.is_me = 1`. Titles exclude "me" when naming 1on1s.
- **Timestamps:** `captured_at` looks like UTC, utterance clock times look like US Eastern. Do not mix them up when computing durations (duration uses utterance clocks, handles midnight wrap).
- **LLM output is unconfirmed:** `action_mentions.confirmed = 0` until the user approves. Do not flip it automatically.
- **Extraction quotes must be verbatim** from the transcript; `compare.py` flags those that are not.
- Meeting ids in filenames of extraction JSON are zero-padded (`m009.json`) but DB ids are plain ints.
- Matching action items across meetings uses `compare.sim` (Jaccard + SequenceMatcher + owner bonus); thresholds are 0.3 (pairing), 0.4 (linking/scoring), 0.5 (merge dedupe).

## Style

- Keep the core (`parse`, `cli`, `gemini`, `titles`, `compare`, `score`) stdlib-only; third-party packages are allowed only for the MOM generator and must be listed in `requirements.txt`.
- Short docstrings at the top of each module describe usage; keep them current when changing CLI behaviour.
- Update the matching file in `docs/` when changing behaviour, schema or CLI.

## Web UI

`web/` is a read-only Next.js viewer over `meetings.db` (`cd web && npm run dev`, http://localhost:3000). It uses `better-sqlite3` with `readonly: true`; data access is in `web/lib/db.ts`. Filter by person via `?person=Full Name`, text search via `?q=` (FTS5).
