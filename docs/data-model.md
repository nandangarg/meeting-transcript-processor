# Data model

SQLite database `meetings.db`, defined in [schema.sql](../schema.sql). Foreign keys are on. The schema is re-applied on each connection (`CREATE ... IF NOT EXISTS`), so adding new tables is safe; altering existing ones needs a manual migration or `ingest --rebuild`.

## Ingest-populated tables

| Table | Purpose |
|---|---|
| `people` | Canonical people (`name`, `first`, `last`, `is_me`). |
| `person_aliases` | Raw speaker string → person. |
| `meetings` | One row per transcript file, including duplicates. Dates, durations, titles, flags, word counts, `processed_at`. |
| `meeting_participants` | Per-meeting utterance and word counts per person. |
| `utterances` | Cleaned utterances (`seq`, `person_id` NULL = unknown, `clock_time`, `text`). Not stored for duplicates. |
| `utterances_fts` | FTS5 index (porter stemmer) over `utterances.text`, rebuilt at end of ingest. |

Key `meetings` columns:
- `original_filename` (unique, never changes) vs `current_filename` (after renames).
- `file_sha256` raw bytes; `content_hash` cleaned text.
- `duplicate_of` → id of the original meeting.
- `captured_at` (looks like UTC), `meeting_date`, `first_utt_time` / `last_utt_time` (look like US Eastern), `duration_min`.
- `title`, `title_source` (`filename|rule|llm|user`), `title_confidence`.
- `quality_flags`: comma list of `duplicate`, `tiny`, `noisy`.
- `summary`, `processed_at`: set by `load`.

## LLM-populated tables

| Table | Purpose |
|---|---|
| `decisions` | Decisions per meeting (free text). |
| `action_items` | One row per distinct commitment: `text`, `owner_id`, `counterpart_id`, `status` (`open|in_progress|done|dropped`), `due_date`, first/last meeting, `mention_count`, optional `external_system` / `external_task_id`. |
| `action_mentions` | Each time an item appears in a meeting: `kind` (`new|repeated|progress|completed|dropped`), verbatim `quote`, `confirmed` (0 = LLM proposal, 1 = user approved). Unique on (action, meeting, kind). |
| `status_history` | Audit trail of status changes with `changed_by` (`llm|user|api`), meeting and evidence. |

## Audit

`rename_log` records every file rename (`old_name`, `new_name`, timestamp).

## Useful queries

```sql
-- Full-text search
SELECT m.title, m.meeting_date, snippet(utterances_fts, 0, '[', ']', '…', 12)
FROM utterances_fts f JOIN utterances u ON u.id = f.rowid JOIN meetings m ON m.id = u.meeting_id
WHERE utterances_fts MATCH 'deployment';

-- Action items raised repeatedly and still open
SELECT id, text, mention_count FROM action_items
WHERE status IN ('open','in_progress') ORDER BY mention_count DESC;

-- Real (non-duplicate) meetings
SELECT * FROM meetings WHERE duplicate_of IS NULL;
```
