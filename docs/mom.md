# MOM generator

`python -m mtp mom` turns a folder of sources into a Minutes of Meeting Excel. It does not use `meetings.db`.
Engines: **gemini** needs `GEMINI_API_KEY` in `.env` (model `GEMINI_MODEL`). **claude** uses `ANTHROPIC_API_KEY` (Messages API) if set, otherwise the logged-in `claude -p` CLI; model `CLAUDE_MODEL` (default `claude-sonnet-5-5`). Also and `pip install -r requirements.txt` (pyyaml, openpyxl).

## Folder layout (`moms/` is git-ignored)

```
moms/2026-12-17_mike-msa-visit/
  meeting.yml     optional details: title, date, client, purpose, attendees, team, notes_for_ai
  transcript.md   one or more .md/.txt transcripts, merged in filename order
  notes.txt       optional; files starting with notes/agenda are treated as your own notes
  mom.gemini.json, mom.claude.json   generated drafts, one per engine (edit them)
  MOM.gemini.xlsx, MOM.claude.xlsx   generated exports
```

## Commands

| Command | Effect |
|---|---|
| `mom --new <slug> [--client N] [--date D]` | Creates the dated folder and a `meeting.yml` template. |
| `mom <folder> [--engine gemini\|claude\|both]` | Drafts `mom.<engine>.json` for each engine that has none (default `both`, run in parallel), then writes `MOM.<engine>.xlsx`. A bare folder name is looked up under `moms/`. One engine failing does not stop the other. |
| `mom <folder> --rebuild` | Redoes the AI drafts; **overwrites `mom.<engine>.json`**, including manual edits. |
| `mom <folder> --export-only` | No AI call; rebuilds `MOM.<engine>.xlsx` from the edited drafts. |
| `mom --all` | Processes every folder under `moms/` that has no `MOM.*.xlsx`. |

## Output

`MOM.xlsx` sheets: **Discussion Summary** (title, details, topics), **Action Items** (#, action, owner, due/timing, priority, status), and **Notes & Assumptions** (only when the AI listed uncertainties).

## Notes

- One call per engine over all sources, using the same prompt and schema so outputs are comparable. Each draft records `_meta` (engine, model, seconds, sources, timestamp) for comparing runs over time. Gemini can take minutes on a long transcript; Claude is usually much faster.
- The prompt tells the model to infer speakers from content, since a shared-room recording labels every line with one name. Put hints in `notes_for_ai` and `attendees`.
- The draft is a starting point: check owners, due dates, speech-to-text errors in names/products, and add missing actions before sharing.
- `mom.json` keys: `title`, `details` [[label, value]], `summary` [[topic, text]], `actions` [[#, action, owner, due, priority, status]], `assumptions` [text].
