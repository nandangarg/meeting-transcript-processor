# Extraction pipeline

Implemented in [mtp/gemini.py](../mtp/gemini.py). Uses the Gemini REST API (`generateContent`) with `temperature: 0` and JSON-schema constrained output.

## Passes

1. **Pass 1, extract.** Summary (5-9 sentences), decisions, and every action. Aims for high recall (a 30 min meeting typically has 4-10 actions).
2. **Pass 2, gap check.** Given pass 1 output, finds missed actions/decisions. Results are added only if not similar (`sim < 0.5`) to existing ones; added actions are tagged `source: "pass2"`.
3. **Pass 3, open-item review.** Given all `open`/`in_progress` action items from earlier meetings, decides which were discussed here and what happened (`repeated|progress|completed|dropped`) with a verbatim quote. Skipped when there are no open items.

Pass 3 reviews are merged: if a similar action (`sim >= 0.4`) was already extracted in this meeting it is linked (`match` = existing id, `kind` updated); otherwise a new entry carrying the open item's text is added with `source: "pass3"`.

The prompt header gives the model the participant list, title and date, and tells it that captions contain errors (garbled names/numbers) to be fixed from context.

## What counts as an action

A concrete commitment, request or follow-up owned by anyone, including deadlines others owe, soft commitments ("I'll check with Mike"), things to communicate/escalate/schedule, pending fixes and investigations, and decisions still to be made. Chit-chat, opinions and vague wishes are skipped. Each action needs a verbatim quote (≤ 200 chars).

## Extraction JSON format

```json
{
  "meeting_id": 9,
  "counterpart": "Alex Example",
  "summary": "…",
  "decisions": ["…"],
  "actions": [
    {"text": "imperative, self-contained", "owner": "Full Name | null", "due": "YYYY-MM-DD | null",
     "quote": "verbatim ≤200 chars", "kind": "new|repeated|progress|completed|dropped",
     "match": null, "source": "pass2|pass3 (optional)"}
  ],
  "passes": {"p1_actions": 7, "p2_added": 2, "p3_reviews": 3}
}
```

- `match` is an existing `action_items.id` when `kind` ≠ `new`.
- `counterpart` is the main other participant (anchor for the action items).
- Files are named `mNNN.json` (zero-padded meeting id).

## Loading semantics (`cli.load`)

- `new` (or no `match`): inserts an `action_items` row.
- Otherwise: increments `mention_count`, sets `last_meeting_id`, applies the status (`completed`→done, `dropped`→dropped, `progress`→in_progress) and writes `status_history`.
- Every action creates an `action_mentions` row with `confirmed = 0`.
- Meetings with `processed_at` set are skipped.

## Processing order matters

Pass 3 compares against the open items already in the DB, so process meetings **chronologically (by meeting id order after ingest)** to get meaningful repeat/completion tracking.

## Models and cost

Defaults to `gemini-3.5-flash` for all passes; set `GEMINI_MODEL_2` to use a different model for passes 2-3. Token usage and latency are printed per call. Transient errors (429/500/503) retry with back-off.
