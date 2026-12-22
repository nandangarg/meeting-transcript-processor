# Evaluating extraction runs

All paths below (`extractions*`, `compare_*`) are relative to the git-ignored `data/` folder.

The repository holds several extraction sets for the same five meetings (9, 19, 22, 27, 50):

| Directory | Meaning |
|---|---|
| `extractions/` | Claude baseline, used as the reference (not ground truth) |
| `extractions_gemini_v1`, `_v2`, `extractions_gemini` | Successive Gemini prompt/pipeline iterations |

## Compare (`mtp.compare`)

```bash
python -m mtp.compare --a extractions --b extractions_gemini --out compare_report.html
```

- Actions are paired greedily by similarity (`0.6·Jaccard + 0.4·SequenceMatcher`, ±0.1 for same/different owner first name; threshold 0.30).
- Quotes are checked against the transcript; non-verbatim quotes are flagged.
- The HTML report shows summaries, matched pairs, items found by only one side, and decisions. Dropdowns record verdicts per unmatched item, stored in browser localStorage; **Export verdicts** downloads JSON.
- Metrics printed: action recall, precision, decision recall, repeat/completion detection, bad-quote counts.

Verdict keys are `"<meeting_id>:<A|B>:<index>"`. `A` items are baseline-only ("real miss (important|minor)", "not an action / noise"); `B` items are candidate-only ("valid extra", "duplicate of another", "not an action / noise", "hallucinated").

## Score (`mtp.score`)

```bash
python -m mtp.score --dir extractions_gemini --verdicts compare_verdicts.json
```

Treats baseline items judged "real miss" as gold and reports how many the candidate recovered (similarity ≥ 0.4), split into important and minor.

## Caveats

- Similarity matching is lexical, so some pairs are wrong; spot-check.
- Verdict indexes refer to positions in the extraction JSON at the time of review. Regenerating the baseline invalidates `compare_verdicts.json`.
- Sample is only five meetings.
