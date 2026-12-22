"""Three-pass meeting extraction with Gemini (REST via urllib).

  python -m mtp.gemini <meeting_id> [<meeting_id> ...]
  env: MTP_DB (db path), GEMINI_MODEL (pass 1, default gemini-3.5-flash), GEMINI_MODEL_2 (passes 2-3, default = GEMINI_MODEL)

Pass 1  extract summary / decisions / actions from the transcript.
Pass 2  gap check: given pass 1 output, find commitments and decisions that were missed.
Pass 3  open-item review: for each open action item from earlier meetings, was it discussed? what happened to it?
Output is merged, written to data/extractions_gemini/mNNN.json and loaded into the DB (unconfirmed).
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

from . import cli
from .compare import sim

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
MODEL2 = os.environ.get("GEMINI_MODEL_2", MODEL)
OUT = cli.DATA / os.environ.get("MTP_EXTRACT_DIR", "extractions_gemini")  # relative to data/

HEADER = """You work on a noisy auto-generated Teams transcript for @@ME@@ (@@ROLE@@).
Speaker labels are reliable-ish; the text has caption errors (garbled names, numbers). Fix obvious name errors using the participants list and context.
PARTICIPANTS: {participants}
MEETING: {title} on {date}
"""

ACTION_RULES = """An ACTION is a concrete commitment, request or follow-up owned by ANYONE (@@ME@@, the other participants, or third parties named in the conversation).
It includes: deadlines and deliverables others owe ("the team will finish X by Wednesday"), soft commitments ("I'll check with Mike", "I'll think about it and decide", "let me get back to you"),
things someone will communicate / remind / escalate / schedule / coach, requests made of others, pending fixes and investigations, and decisions that are still to be made.
Each action: text (imperative, self-contained, no pronouns), owner (full name as in participants, or first name if not a speaker, or null), due (ISO date or null),
quote (<=200 chars, copied VERBATIM from the transcript), kind (always "new" in this pass), match (always null in this pass).
Do NOT invent. Skip chit-chat, general opinions and vague wishes."""

HEADER = HEADER.replace("@@ME@@", cli.ME).replace("@@ROLE@@", cli.ROLE)
ACTION_RULES = ACTION_RULES.replace("@@ME@@", cli.ME.split()[0])

PASS1 = HEADER + """
Return JSON with:
- summary: 5-9 sentences, factual, neutral, specific (names, numbers, dates, outcomes). Cover every major topic, including problems, risks and people issues. No filler.
- decisions: explicit decisions, agreed policies/rules, and stated positions that settle a question. Usually 1-3 per meeting; empty only if truly none.
- actions: EVERY action. Recall matters: a typical 30-minute meeting has 4-10.
""" + ACTION_RULES + """

TRANSCRIPT:
{transcript}
"""

PASS2 = HEADER + """
A first pass already extracted the items below. Find what it MISSED. Read the transcript again, topic by topic, and for each topic ask: who committed to or was asked to do something, and what is still undecided?
Return ONLY additional actions and decisions that are not already covered below (not rewordings of existing ones). Empty lists are fine if nothing was missed.
""" + ACTION_RULES + """
Decisions: explicit decisions, agreed policies/rules, stated positions that settle a question.

ALREADY EXTRACTED ACTIONS:
{have_actions}

ALREADY EXTRACTED DECISIONS:
{have_decisions}

TRANSCRIPT:
{transcript}
"""

PASS3 = HEADER + """
Below are OPEN action items from earlier meetings. Decide which of them were discussed in THIS meeting, and what happened to each:
- "repeated": still pending / raised again, no real progress
- "progress": partly done or being worked on
- "completed": done, or answered / resolved
- "dropped": cancelled or no longer needed
Only include items that are clearly the same commitment and clearly discussed here (including when the discussion shows it is still not happening). Do NOT include items that were not mentioned.
For each give id (integer), kind, and quote (<=200 chars, VERBATIM from the transcript).

OPEN ITEMS (id: owner: text):
{open_items}

TRANSCRIPT:
{transcript}
"""

_ACTION = {"type": "OBJECT", "properties": {
    "text": {"type": "STRING"}, "owner": {"type": "STRING", "nullable": True},
    "due": {"type": "STRING", "nullable": True}, "quote": {"type": "STRING"},
    "kind": {"type": "STRING", "enum": ["new"]}, "match": {"type": "INTEGER", "nullable": True}},
    "required": ["text", "quote", "kind"]}
S1 = {"type": "OBJECT", "properties": {"summary": {"type": "STRING"}, "decisions": {"type": "ARRAY", "items": {"type": "STRING"}},
                                      "actions": {"type": "ARRAY", "items": _ACTION}}, "required": ["summary", "decisions", "actions"]}
S2 = {"type": "OBJECT", "properties": {"decisions": {"type": "ARRAY", "items": {"type": "STRING"}},
                                      "actions": {"type": "ARRAY", "items": _ACTION}}, "required": ["decisions", "actions"]}
S3 = {"type": "OBJECT", "properties": {"reviews": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "id": {"type": "INTEGER"}, "kind": {"type": "STRING", "enum": ["repeated", "progress", "completed", "dropped"]},
    "quote": {"type": "STRING"}}, "required": ["id", "kind", "quote"]}}}, "required": ["reviews"]}


def api_key():
    for line in (cli.ROOT / ".env").read_text().splitlines():
        if line.startswith("GEMINI_API_KEY="):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("GEMINI_API_KEY not found in .env")


def call(prompt: str, schema: dict, model: str) -> dict:
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "responseSchema": schema},
    }).encode()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    t0 = time.time()
    for attempt in range(5):
        req = urllib.request.Request(url, body, {"Content-Type": "application/json", "x-goog-api-key": api_key()})
        try:
            d = json.load(urllib.request.urlopen(req, timeout=300))
            u = d.get("usageMetadata", {})
            print(f"    {model}: in={u.get('promptTokenCount')} out={u.get('candidatesTokenCount')} think={u.get('thoughtsTokenCount')} {time.time() - t0:.0f}s")
            return json.loads(d["candidates"][0]["content"]["parts"][0]["text"])
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) and attempt < 4:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit(f"Gemini HTTP {e.code}: {e.read()[:300]!r}")
        except (TimeoutError, urllib.error.URLError) as e:
            if attempt < 2:
                print(f"    network/timeout ({e}); retrying")
                continue
            raise SystemExit(f"Gemini unreachable/timeout: {e}")


def fmt_actions(actions):
    return "\n".join(f"- {a.get('owner')}: {a['text']}" for a in actions) or "(none)"


def merge(p1, p2, p3, open_rows):
    """p3 reviews are attached to existing actions where similar, else added as actions that carry the open item's text."""
    actions = [dict(a, kind="new", match=None) for a in p1["actions"]]
    for a in p2["actions"]:
        if all(sim(a, b) < 0.5 for b in actions):
            actions.append(dict(a, kind="new", match=None, source="pass2"))
    decisions = list(p1["decisions"])
    for d in p2["decisions"]:
        if all(sim({"text": d}, {"text": x}) < 0.5 for x in decisions):
            decisions.append(d)
    by_id = {r["id"]: r for r in open_rows}
    for r in p3["reviews"]:
        item = by_id.get(r["id"])
        if not item:
            continue
        probe = {"text": item["text"], "owner": item["owner"]}
        best = max(actions, key=lambda a: sim(a, probe), default=None)
        if best is not None and best["match"] is None and sim(best, probe) >= 0.4:
            best.update(kind=r["kind"], match=r["id"])  # same item already extracted this meeting: link it
        else:
            actions.append({"text": item["text"], "owner": item["owner"], "due": None, "quote": r["quote"],
                            "kind": r["kind"], "match": r["id"], "source": "pass3"})
    return actions, decisions


def run(mid: int):
    con = cli.connect()
    m = con.execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
    parts = [r["name"] for r in con.execute(
        "SELECT p.name FROM meeting_participants mp JOIN people p ON p.id=mp.person_id WHERE mp.meeting_id=? ORDER BY mp.word_count DESC", (mid,))]
    open_rows = [dict(r) for r in con.execute(
        """SELECT a.id, o.name owner, a.text FROM action_items a LEFT JOIN people o ON o.id=a.owner_id
           WHERE a.status IN ('open','in_progress') ORDER BY a.id""")]
    transcript = subprocess.run([sys.executable, "-m", "mtp", "show", str(mid)], cwd=cli.ROOT, capture_output=True, text=True,
                                env=os.environ).stdout.split("\n", 1)[1]
    ctx = dict(participants=", ".join(parts), title=m["title"], date=m["meeting_date"], transcript=transcript)

    print("  pass 1: extract")
    p1 = call(PASS1.format(**ctx), S1, MODEL)
    print("  pass 2: gap check")
    p2 = call(PASS2.format(**ctx, have_actions=fmt_actions(p1["actions"]), have_decisions="\n".join(f"- {d}" for d in p1["decisions"]) or "(none)"), S2, MODEL2)
    if open_rows:
        print("  pass 3: open-item review")
        p3 = call(PASS3.format(**ctx, open_items="\n".join(f"{r['id']}: {r['owner']}: {r['text']}" for r in open_rows)), S3, MODEL2)
    else:
        p3 = {"reviews": []}

    actions, decisions = merge(p1, p2, p3, open_rows)
    others = [p for p in parts if p != cli.ME]
    ext = {"meeting_id": mid, "summary": p1["summary"], "decisions": decisions, "actions": actions,
           "counterpart": others[0] if len(others) == 1 else (parts[0] if parts and parts[0] != cli.ME else (others[0] if others else None)),
           "passes": {"p1_actions": len(p1["actions"]), "p2_added": sum(a.get("source") == "pass2" for a in actions),
                      "p3_reviews": len(p3["reviews"])}}
    OUT.mkdir(exist_ok=True)
    path = OUT / f"m{mid:03d}.json"
    path.write_text(json.dumps(ext, indent=1))
    print(f"  actions: p1={len(p1['actions'])} +p2={ext['passes']['p2_added']} | open-item links={sum(1 for a in actions if a['match'])} | decisions={len(decisions)}")
    cli.load(str(path))


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(f"meeting {arg}")
        run(int(arg))
