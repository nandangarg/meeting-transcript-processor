# CLI reference

Run from the project root. All commands use `meetings.db` (override with `MTP_DB`).

## `python -m mtp <command>`

| Command | Description |
|---|---|
| `ingest [--rebuild]` | Parse every `.md`/`.txt` in `meeting_transcripts/` not already known, flag duplicates, compute durations, assign titles, rebuild FTS. `--rebuild` **deletes the DB first**. Prints stats. |
| `rename-plan` | Writes `rename_plan.csv` (dry run; touches no transcripts). Edit `new_name` as desired. |
| `rename-apply` | Renames files per `rename_plan.csv`, moves duplicates into `duplicates/`, logs to `rename_log`. Skips missing sources and existing targets. |
| `stats` | Meeting/duplicate/tiny counts, people, utterances, words raw → clean, title confidence breakdown. |
| `show <meeting_id>` | Prints the cleaned transcript with consecutive same-speaker utterances merged. |
| `open-actions [person]` | Lists `open`/`in_progress` action items, optionally filtered to a person (owner or counterpart; exact name). |
| `load <file.json>` | Loads one extraction JSON into the DB. Skips meetings already processed. |

With no/unknown command the usage text is printed.

## `python -m mtp.gemini <meeting_id> [...]`

Runs the 3-pass extraction for each meeting, writes `extractions_gemini/mNNN.json` (or `$MTP_EXTRACT_DIR`) and loads it. Needs `GEMINI_API_KEY` in `.env`. Note `load` skips meetings that already have `processed_at`, so re-runs rewrite the JSON but do not reload the DB. Details: [extraction-pipeline.md](extraction-pipeline.md).

## `python -m mtp.compare`

| Option | Default |
|---|---|
| `--a` | `extractions` |
| `--b` | `extractions_gemini` |
| `--labels A B` | `Claude Gemini` |
| `--out` | `compare_report.html` |

Writes a self-contained HTML report and prints summary metrics. Only meetings present in both directories are compared.

## `python -m mtp.score`

| Option | Default |
|---|---|
| `--dir` | `extractions_gemini` (candidate) |
| `--base` | `extractions` (gold source) |
| `--verdicts` | `compare_verdicts.json` |

Reports how many of the Claude-only items you judged "real miss" the candidate recovered, split by important/minor.

## Environment variables

`MTP_ME`, `MTP_ROLE`, `MTP_DB`, `GEMINI_MODEL`, `GEMINI_MODEL_2`, `MTP_EXTRACT_DIR`. See [README](../README.md#configuration).
