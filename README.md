# Meeting Transcripts Processing (`mtp`)

Turns raw Microsoft Teams transcript exports (`.md` / `.txt`) into a searchable SQLite database,
then uses an LLM to extract **summaries, decisions and action items** and to track how those action
items evolve across meetings (new → repeated → in progress → done/dropped).

Python 3.12. The core (parse, DB, Gemini extraction) is standard library only; the MOM generator needs `pip install -r requirements.txt` (pyyaml, openpyxl).

## Quick start

```bash
# 1. Parse transcripts in data/meeting_transcripts/ into meetings.db (idempotent)
python -m mtp ingest

# 2. See an overview
python -m mtp stats

# 3. Read one cleaned transcript
python -m mtp show 22

# 4. Extract summary/decisions/actions with Gemini (needs GEMINI_API_KEY in .env)
python -m mtp.gemini 22 27 50

# 5. Review what's open
python -m mtp open-actions
```

## Web viewer

`web/` is a read-only Next.js viewer over `meetings.db` (meetings, summaries, decisions, action items). Run `ingest` (and extraction) first so the DB has data.

```bash
cd web
npm install            # first time only
npm run dev            # dev server at http://localhost:3000

# or a production build
npm run build && npm start
```

- Filter by person: `http://localhost:3000/?person=Full Name`
- Text search (FTS5): `http://localhost:3000/?q=your+terms`
- Use a different database: `MTP_DB=/path/to/other.db npm run dev` (default is `../meetings.db`)

## Generate a MOM (Excel)

Put the sources for one meeting in a git-ignored folder under `moms/` and let the tool do the rest:

```bash
pip install -r requirements.txt
python -m mtp mom --new mike-msa-visit --client Mike   # creates moms/<date>_mike-msa-visit/ with meeting.yml
# drop transcript(s) .md/.txt (and optional notes.txt) into that folder, edit meeting.yml
python -m mtp mom 2026-12-17_mike-msa-visit            # Gemini + Claude drafts (mom.<engine>.json) -> MOM.<engine>.xlsx
# edit a mom.<engine>.json if needed, then:
python -m mtp mom 2026-12-17_mike-msa-visit --export-only
python -m mtp mom --all                                 # every folder without a MOM.*.xlsx
```

See [docs/mom.md](docs/mom.md).

## Configuration

Copy `.env.example` to `.env` and fill it in (`.env` is git-ignored; it is read by `mtp.cli` and `mtp.gemini`).

| Setting | Where | Default |
|---|---|---|
| `GEMINI_API_KEY` | `.env` in project root | required for `mtp.gemini` |
| `MTP_ME` | `.env` or env var | `Your Name`; the transcript owner's full name (marks `people.is_me`) |
| `MTP_ROLE` | `.env` or env var | `manager`; role shown to the LLM |
| `GEMINI_MODEL` | env var | `gemini-3.5-flash` (pass 1) |
| `GEMINI_MODEL_2` | env var | same as `GEMINI_MODEL` (passes 2-3) |
| `MTP_DB` | env var | `meetings.db` in project root |
| `MTP_EXTRACT_DIR` | env var | `extractions_gemini` |

`.env` holds a secret. Keep it out of version control and never share it.

## Project layout

```
mtp/                 Python package (parse, titles, cli, gemini, compare, score)
schema.sql           SQLite schema, applied automatically on every connect
meetings.db          The database (generated, git-ignored)
moms/                MOM folders: sources in, mom.<engine>.json + MOM.<engine>.xlsx out (git-ignored)
data/                Git-ignored working data; all paths in the docs below (CLI defaults, MTP_EXTRACT_DIR) are relative to it:
  meeting_transcripts/   Input transcripts (renamed to date_time_title); duplicates/ holds dupes
  extractions*/          Per-meeting extraction JSON (Claude baseline + Gemini runs)
  compare_report*.html   Generated side-by-side comparison reports
  compare_verdicts.json  Manual verdicts exported from the comparison report
  rename_plan.csv        Generated rename plan (reviewed before applying)
docs/                Documentation
```

## Documentation

- [docs/architecture.md](docs/architecture.md): how the pieces fit together
- [docs/data-model.md](docs/data-model.md): database tables and conventions
- [docs/cli-reference.md](docs/cli-reference.md): every command and option
- [docs/extraction-pipeline.md](docs/extraction-pipeline.md): the 3-pass LLM extraction and the extraction JSON format
- [docs/evaluation.md](docs/evaluation.md): comparing and scoring extraction runs
- [docs/workflows.md](docs/workflows.md): common end-to-end tasks and troubleshooting

See [CLAUDE.md](CLAUDE.md) for guidance when working on this repo with Claude Code.
