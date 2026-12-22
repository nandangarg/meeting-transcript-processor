"""Generate a Minutes of Meeting (MOM) Excel from a folder of sources.

  python -m mtp mom --new <slug> [--client NAME] [--date YYYY-MM-DD]   create moms/<date>_<slug>/ with a meeting.yml template
  python -m mtp mom <folder> [--engine gemini|claude|both]   AI draft mom.<engine>.json (if missing) -> MOM.<engine>.xlsx
                                              default: both engines, run in parallel, so the two outputs can be compared
  python -m mtp mom <folder> --rebuild        redo the AI draft (overwrites mom.<engine>.json, including your edits)
  python -m mtp mom <folder> --export-only    skip the AI; rebuild MOM.<engine>.xlsx from the (edited) mom.<engine>.json
  python -m mtp mom --all                     process every folder under moms/ that has no MOM.*.xlsx yet

Folder layout (moms/ is git-ignored; a bare folder name is looked up under moms/):
  meeting.yml     optional: title, date, client, purpose, attendees, team, notes_for_ai
  *.md / *.txt    transcripts (any number; merged in filename order). Files named notes*/agenda* are treated as your notes.
  mom.gemini.json, mom.claude.json   generated drafts (one per engine); edit freely, then run --export-only
  MOM.gemini.xlsx, MOM.claude.xlsx   generated exports

Engines: gemini needs GEMINI_API_KEY in .env. claude uses ANTHROPIC_API_KEY (Messages API) if set, otherwise the
`claude -p` CLI you are already logged in to; model via CLAUDE_MODEL (default claude-sonnet-5-5).
Also: pip install pyyaml openpyxl.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from . import cli, gemini

MOMS = cli.ROOT / "moms"
EXTS = {".md", ".txt"}
NOTE_PREFIXES = ("notes", "agenda", "note")
RESERVED = {"readme.md", "readme.txt"}

TEMPLATE = """# Details about this meeting. Everything is optional; the AI fills gaps from the transcript.
title: {title}
date: {date}
client: {client}          # client contact whose side of the conversation matters
purpose: ""               # e.g. "Product understanding, roadmap questions, demos"
attendees: []             # e.g. ["Mike (client)", "Sirisha", "Krishna"]
team: ""                  # your team / org, helps tell who is who
notes_for_ai: ""          # anything else: "team sits in one room, transcript cannot tell speakers apart"
"""

SCHEMA = {"type": "OBJECT", "properties": {
    "attendees": {"type": "ARRAY", "items": {"type": "STRING"}},
    "summary": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "topic": {"type": "STRING"}, "discussion": {"type": "STRING"}}, "required": ["topic", "discussion"]}},
    "actions": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "action": {"type": "STRING"}, "owner": {"type": "STRING"}, "due": {"type": "STRING"},
        "priority": {"type": "STRING", "enum": ["High", "Medium", "Low"]}},
        "required": ["action", "owner", "due", "priority"]}},
    "assumptions": {"type": "ARRAY", "items": {"type": "STRING"}}},
    "required": ["attendees", "summary", "actions", "assumptions"]}

PROMPT = """You write Minutes of Meeting (MOM) for a delivery manager from a noisy auto-generated transcript (possibly several sources).
MEETING DETAILS:
{meta}

RULES
- The transcript may attribute every line to one speaker (e.g. one laptop recording a shared room). Infer who is speaking from content, names mentioned and the details above; never trust the label blindly. Do not invent names: use a role ("an Accion team member") when unsure.
- Fix obvious speech-to-text errors in names, products and jargon using context; list anything you were unsure about in `assumptions`.
- summary: 5-10 topics, each a short heading plus a 2-5 sentence high-level discussion. Business-level, no filler, no verbatim quotes.
- actions: only concrete commitments, requests, follow-ups or decisions still pending. Imperative, self-contained text. owner = person or "TBD"; due = a date or relative timing from the meeting ("At PI planning") or "TBD"; priority High/Medium/Low. Do NOT invent.
- attendees: people named or clearly identifiable. assumptions: only genuine uncertainties (inferred owners, unclear terms); may be empty.

{sources}
"""


def _yaml():
    try:
        import yaml
        return yaml
    except ImportError:
        raise SystemExit("pyyaml is required: pip install pyyaml openpyxl")


def resolve(arg: str) -> Path:
    p = Path(arg).expanduser()
    if not p.is_dir():
        p = MOMS / arg
    if not p.is_dir():
        raise SystemExit(f"folder not found: {arg} (looked in cwd and {MOMS})")
    return p


def new(slug, client="", when=None):
    when = when or date.today().isoformat()
    d = MOMS / f"{when}_{slug}"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "meeting.yml"
    if not f.exists():
        f.write_text(TEMPLATE.format(title=slug.replace("-", " ").title(), date=when, client=client or '""'))
    print(f"created {d}\nPut transcript(s) (.md/.txt) and optional notes.txt in it, edit meeting.yml, then:\n  python -m mtp mom {d.name}")


def read_meta(folder: Path) -> dict:
    f = folder / "meeting.yml"
    meta = (_yaml().safe_load(f.read_text()) or {}) if f.exists() else {}
    meta.setdefault("title", folder.name.split("_", 1)[-1].replace("-", " ").title())
    if "date" not in meta and folder.name[:4].isdigit():
        meta["date"] = folder.name[:10]
    return {k: ("" if v is None else v) for k, v in meta.items()}


def read_sources(folder: Path):
    trans, notes = [], []
    for f in sorted(folder.iterdir()):
        if f.suffix.lower() in EXTS and f.name.lower() not in RESERVED:
            (notes if f.stem.lower().startswith(NOTE_PREFIXES) else trans).append(f)
    return trans, notes


def _lower_types(x):
    """Gemini schemas use upper-case type names; JSON Schema (Claude) wants lower-case."""
    if isinstance(x, dict):
        return {k: (v.lower() if k == "type" and isinstance(v, str) else _lower_types(v)) for k, v in x.items()}
    return [_lower_types(i) for i in x] if isinstance(x, list) else x


def gemini_engine(prompt):
    return gemini.call(prompt, SCHEMA, gemini.MODEL), gemini.MODEL


def claude_engine(prompt):
    model = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
    schema = _lower_types(SCHEMA)
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        body = json.dumps({"model": model, "max_tokens": 16000, "messages": [{"role": "user", "content": prompt}],
                           "tools": [{"name": "record_mom", "description": "Record the minutes of meeting", "input_schema": schema}],
                           "tool_choice": {"type": "tool", "name": "record_mom"}}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", body, {
            "content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"})
        try:
            d = json.load(urllib.request.urlopen(req, timeout=600))
        except urllib.error.HTTPError as e:
            raise SystemExit(f"Claude API HTTP {e.code}: {e.read()[:300]!r}")
        return next(b["input"] for b in d["content"] if b["type"] == "tool_use"), model
    # No API key: use the logged-in Claude Code CLI in an empty dir (no repo context), no tools, no session saved.
    try:
        r = subprocess.run(["claude", "-p", "--output-format", "json", "--json-schema", json.dumps(schema), "--tools", "",
                            "--no-session-persistence", "--model", model], input=prompt, capture_output=True, text=True,
                           timeout=900, cwd=tempfile.mkdtemp())
    except FileNotFoundError:
        raise SystemExit("claude engine: set ANTHROPIC_API_KEY in .env or install/log in to the `claude` CLI")
    if r.returncode:
        raise SystemExit(f"claude CLI failed: {(r.stderr or r.stdout)[:300]}")
    d = json.loads(r.stdout)
    if isinstance(d, list):  # newer CLIs emit the whole event stream; the last event is the result
        d = next((e for e in reversed(d) if e.get("type") == "result"), {})
    if d.get("is_error"):
        raise SystemExit(f"claude CLI error: {str(d.get('result'))[:300]}")
    out = d.get("structured_output") or d.get("result")
    return (json.loads(out) if isinstance(out, str) else out), model


ENGINES = {"gemini": gemini_engine, "claude": claude_engine}


def draft(folder: Path, engine: str) -> dict:
    meta = read_meta(folder)
    trans, notes = read_sources(folder)
    if not trans:
        raise SystemExit(f"no transcript (.md/.txt) in {folder}")
    parts = [f"=== TRANSCRIPT: {f.name} ===\n{f.read_text(errors='replace')}" for f in trans]
    parts += [f"=== USER NOTES: {f.name} ===\n{f.read_text(errors='replace')}" for f in notes]
    meta_txt = "\n".join(f"- {k}: {v}" for k, v in meta.items() if v not in ("", [], None))
    print(f"  sources: {[f.name for f in trans]} notes: {[f.name for f in notes]}")
    t0 = time.time()
    out, model = ENGINES[engine](PROMPT.format(meta=meta_txt, sources="\n\n".join(parts)))
    secs = round(time.time() - t0)
    print(f"  [{engine}] {model} done in {secs}s")
    attendees = meta.get("attendees") or out["attendees"]
    return {
        "title": f"MOM - {meta['title']}",
        "details": [["Meeting", meta["title"]], ["Date", str(meta.get("date") or "Not stated")],
                    ["Purpose", meta.get("purpose") or ""],
                    ["Attendees", ", ".join(attendees) if isinstance(attendees, list) else str(attendees)]],
        "summary": [[f"{i}. {s['topic']}", s["discussion"]] for i, s in enumerate(out["summary"], 1)],
        "actions": [[str(i), a["action"], a["owner"], a["due"], a["priority"], "Open"]
                    for i, a in enumerate(out["actions"], 1)],
        "assumptions": out["assumptions"],
        "_meta": {"engine": engine, "model": model, "seconds": secs,
                  "generated_at": datetime.now().isoformat(timespec="seconds"), "sources": [f.name for f in trans + notes]},
    }


def export(d: dict, out: Path):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    except ImportError:
        raise SystemExit("openpyxl is required: pip install pyyaml openpyxl")
    hdr = PatternFill("solid", fgColor="1F3864")
    side = Side(style="thin", color="BFBFBF")
    box = Border(left=side, right=side, top=side, bottom=side)
    wrap = Alignment(wrap_text=True, vertical="top")

    def header(ws, row, labels):
        for i, lab in enumerate(labels, 1):
            c = ws.cell(row, i, lab)
            c.font, c.fill, c.alignment, c.border = Font(bold=True, color="FFFFFF"), hdr, wrap, box

    def widths(ws, ws_w):
        for i, w in enumerate(ws_w):
            ws.column_dimensions[chr(65 + i)].width = w

    wb = Workbook()
    ws = wb.active
    ws.title = "Discussion Summary"
    ws["A1"], ws["A1"].font = d["title"], Font(bold=True, size=14)
    r = 3
    for k, v in d["details"]:
        ws.cell(r, 1, k).font = Font(bold=True)
        ws.cell(r, 2, v)
        ws.cell(r, 1).alignment = ws.cell(r, 2).alignment = wrap
        r += 1
    r += 1
    header(ws, r, ["Topic", "Discussion"])
    for k, v in d["summary"]:
        r += 1
        ws.cell(r, 1, k).font = Font(bold=True)
        ws.cell(r, 2, v)
        for c in (1, 2):
            ws.cell(r, c).alignment, ws.cell(r, c).border = wrap, box
    widths(ws, [34, 120])

    wa = wb.create_sheet("Action Items")
    header(wa, 1, ["#", "Action Item", "Owner", "Due / Timing", "Priority", "Status"])
    for i, row in enumerate(d["actions"], 2):
        for j, v in enumerate(row, 1):
            c = wa.cell(i, j, v)
            c.alignment, c.border = wrap, box
    wa.freeze_panes = "A2"
    wa.auto_filter.ref = wa.dimensions
    widths(wa, [5, 70, 26, 26, 10, 10])

    if d.get("assumptions"):
        wn = wb.create_sheet("Notes & Assumptions")
        header(wn, 1, ["Notes & Assumptions"])
        for i, t in enumerate(d["assumptions"], 2):
            wn.cell(i, 1, t).alignment = wrap
        widths(wn, [140])
    wb.save(out)


def process(folder: Path, engines, rebuild=False, export_only=False):
    """Per engine: draft mom.<engine>.json if missing (or --rebuild), then export MOM.<engine>.xlsx."""
    print(folder.name)
    if export_only:
        engines = [e for e in engines if (folder / f"mom.{e}.json").exists()]
        if not engines:
            raise SystemExit(f"no mom.<engine>.json in {folder}; run without --export-only first")
    todo = [e for e in engines if rebuild or not (folder / f"mom.{e}.json").exists()] if not export_only else []

    def run(e):
        try:
            (folder / f"mom.{e}.json").write_text(json.dumps(draft(folder, e), indent=1, ensure_ascii=False))
            print(f"  [{e}] draft -> mom.{e}.json")
        except SystemExit as err:  # one engine failing must not block the other
            print(f"  [{e}] FAILED: {err}")
    print(f"  engines: {todo or 'none to draft (existing drafts kept; --rebuild to redo)'}")
    with ThreadPoolExecutor(max_workers=max(1, len(todo))) as ex:
        list(ex.map(run, todo))
    for e in engines:
        j = folder / f"mom.{e}.json"
        if j.exists():
            export(json.loads(j.read_text()), folder / f"MOM.{e}.xlsx")
            print(f"  wrote MOM.{e}.xlsx")


def main(argv):
    flags = {a for a in argv if a.startswith("--")}
    opt = lambda n: argv[argv.index(n) + 1] if n in argv else None
    args = [a for a in argv if not a.startswith("--") and a not in (opt("--engine"), opt("--client"), opt("--date"), opt("--new"))]
    if "--new" in argv:
        return new(opt("--new"), opt("--client") or "", opt("--date"))
    eng = opt("--engine") or "both"
    if eng not in ("gemini", "claude", "both"):
        raise SystemExit("--engine must be gemini, claude or both")
    engines = list(ENGINES) if eng == "both" else [eng]
    if "--all" in flags:
        todo = [d for d in sorted(MOMS.iterdir()) if d.is_dir() and not list(d.glob("MOM.*.xlsx"))] if MOMS.exists() else []
        for d in todo:
            process(d, engines, "--rebuild" in flags, "--export-only" in flags)
        return print("nothing to do" if not todo else "")
    if not args:
        return print(__doc__)
    process(resolve(args[0]), engines, "--rebuild" in flags, "--export-only" in flags)
