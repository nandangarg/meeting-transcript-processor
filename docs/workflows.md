# Workflows and troubleshooting

## Add new transcripts
1. Drop `.md`/`.txt` exports into `data/meeting_transcripts/`.
2. `python -m mtp ingest` (safe to re-run; only new files are processed).
3. Check `python -m mtp stats`; look for `! no utterances parsed:` warnings.
4. Optional: `python -m mtp rename-plan`, review `data/rename_plan.csv` (low-confidence titles first), then `rename-apply`.

## Extract action items
1. Make sure `.env` has `GEMINI_API_KEY`.
2. Process meetings in chronological order: `python -m mtp.gemini 5 6 7 …`.
3. `python -m mtp open-actions` to review. Proposals are `confirmed = 0` until you approve them.

## Re-extract a meeting
`load` skips processed meetings. To redo one, in SQLite: delete its `decisions` and `action_mentions` rows, set `meetings.processed_at = NULL`, and remove or fix any `action_items` created solely by it (`first_meeting_id`), then rerun `python -m mtp.gemini <id>`. Back up `meetings.db` first.

## Compare two models/prompts
Run the new variant with `MTP_EXTRACT_DIR=extractions_new` against a copy of the DB (`MTP_DB=/path/copy.db`) so the real DB isn't touched, then `python -m mtp.compare --b extractions_new` and `python -m mtp.score --dir extractions_new`.

## Search
```bash
sqlite3 meetings.db "SELECT rowid FROM utterances_fts WHERE utterances_fts MATCH 'budget NEAR approval' LIMIT 10"
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `GEMINI_API_KEY not found in .env` | Add `GEMINI_API_KEY=...` to `.env` in the project root. |
| `Gemini HTTP 429/503` repeated | Automatic retries exhausted; wait and rerun the meeting. |
| `meeting N already processed; skipping` | See *Re-extract a meeting*. |
| File ignored by ingest | Extension not `.md`/`.txt`, or name already known from `original_filename`/`rename_log`. |
| Meeting has `noisy` flag | >50% of words have unknown speaker; title becomes `Unattributed`. Review manually. |
| Wrong titles | Edit `new_name`/titles in `data/rename_plan.csv`, or set `meetings.title` with `title_source='user'` (rule titles are recomputed on ingest, user titles are not). |
