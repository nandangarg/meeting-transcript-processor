# Architecture

## Overview

```
 data/meeting_transcripts/*.md|.txt
          │  parse.py  (clean, de-dupe captions, hash)
          ▼
   meetings.db  ◄── schema.sql
   people, meetings, utterances (+FTS5), participants
          │  titles.py  (rule-based titles / filenames)
          ├────────────► data/rename_plan.csv ─► rename-apply ─► files renamed + rename_log
          │
          │  gemini.py  (pass 1 extract, pass 2 gap check, pass 3 open-item review)
          ▼
 extractions_gemini/mNNN.json ─► cli.load ─► decisions, action_items, action_mentions, status_history
          │
          ▼  compare.py / score.py
 compare_report.html, compare_verdicts.json
```

## Stages

### 1. Ingest (`mtp/parse.py`, `cli.ingest`)
- Two input formats: Markdown (`**Speaker** _(HH:MM:SS)_` headers, `_Captured DD/MM/YYYY, HH:MM:SS_`) and text (`[HH:MM:SS] Speaker`).
- Speaker names are normalized (`"Doe, Jane"` → `Jane Doe`, `john.smith` → `John Smith`, `Unknown*` → unknown/NULL).
- Teams live captions re-emit growing sentences; `dedupe()` collapses them by word-prefix comparison against the latest same-speaker utterance.
- Two hashes: `file_sha256` (raw bytes) and `content_hash` (cleaned speaker+words), so the same content as `.md` and `.txt` is detected as a duplicate.
- Quality flags: `duplicate`, `tiny` (< 150 clean words), `noisy` (> 50% words from unknown speakers).
- Meeting date comes from the `Captured` header, falling back to a `YYYYMMDD-HHMM` filename stamp.

### 2. Titles and renames (`mtp/titles.py`, `cli.rename_*`)
- Title from filename if meaningful; otherwise from speakers with ≥ 8% of the words: `X 1on1`, `X & Y`, `Group (X, Y, Z +n)`, or `Unattributed`.
- Each title gets a confidence (`high`/`medium`/`low`).
- Filename format: `YYYY-MM-DD_HHMM_Slug.ext`; duplicates go to `duplicates/` with `-dup` suffix.
- Two-step, reviewable rename: `rename-plan` writes a CSV; `rename-apply` executes it.

### 3. Extraction (`mtp/gemini.py`)
See [extraction-pipeline.md](extraction-pipeline.md).

### 4. Load (`cli.load`)
Imports an extraction JSON: updates the meeting summary, inserts decisions, creates new action items or links mentions to existing ones and records status changes in `status_history` (`changed_by='llm'`).

### 5. Evaluation (`mtp/compare.py`, `mtp/score.py`)
See [evaluation.md](evaluation.md).

## Design decisions

- **Core is stdlib only** (the MOM generator adds pyyaml/openpyxl): easy to run anywhere; the Gemini client is plain `urllib` with retries on 429/500/503.
- **Rules before LLMs:** parsing, dedupe, titles and flags are deterministic and free; the LLM is used only for meaning.
- **Everything idempotent and auditable:** hashes for dedupe, `rename_log`, `status_history`, `processed_at`.
- **Human in the loop:** LLM-proposed action mentions are stored with `confirmed = 0`.
