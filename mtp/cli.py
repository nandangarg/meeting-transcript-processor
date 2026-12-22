"""Usage:
  python -m mtp ingest [--rebuild]     parse transcripts -> meetings.db (idempotent)
  python -m mtp rename-plan            write data/rename_plan.csv (dry run, touches nothing)
  python -m mtp rename-apply           execute data/rename_plan.csv, log to DB
  python -m mtp stats                  quick overview
  python -m mtp mom <folder>|--all|--new  generate a MOM Excel from a folder of sources (see mtp/mom.py)
"""
import csv
import os
import sqlite3
import sys
from pathlib import Path

from .parse import parse_file
from .titles import display_names, make_filename, make_title

ROOT = Path(__file__).resolve().parent.parent


def _load_env():
    """Load KEY=VALUE lines from .env into os.environ (existing variables win)."""
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


_load_env()
DB_PATH = Path(os.environ.get("MTP_DB", ROOT / "meetings.db"))
DATA = ROOT / "data"  # git-ignored: transcripts, extraction runs, reports, rename plan
TRANSCRIPTS = DATA / "meeting_transcripts"
PLAN = DATA / "rename_plan.csv"
ME = os.environ.get("MTP_ME", "Your Name")  # the transcript owner; set MTP_ME in .env
ROLE = os.environ.get("MTP_ROLE", "manager")
TINY_WORDS = 150


def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript((ROOT / "schema.sql").read_text())
    return con


def get_person(con, raw_alias, name):
    row = con.execute("SELECT id FROM people WHERE name=?", (name,)).fetchone()
    if row:
        pid = row["id"]
    else:
        parts = name.split(" ", 1)
        pid = con.execute(
            "INSERT INTO people(name, first, last, is_me) VALUES (?,?,?,?)",
            (name, parts[0], parts[1] if len(parts) > 1 else None, int(name == ME)),
        ).lastrowid
    con.execute("INSERT OR IGNORE INTO person_aliases(alias, person_id) VALUES (?,?)", (raw_alias or name, pid))
    return pid


def ingest(rebuild=False):
    if rebuild and DB_PATH.exists():
        DB_PATH.unlink()
    con = connect()
    known = {r["original_filename"] for r in con.execute("SELECT original_filename FROM meetings")}
    # files may already have been renamed: also treat rename_log old names as known
    known |= {r["old_name"] for r in con.execute("SELECT old_name FROM rename_log")}
    known |= {Path(r["current_filename"]).name for r in con.execute("SELECT current_filename FROM meetings")}
    known |= {Path(r["new_name"]).name for r in con.execute("SELECT new_name FROM rename_log")}
    files = sorted(p for p in TRANSCRIPTS.iterdir() if p.suffix.lower() in (".md", ".txt"))
    new = 0
    for path in files:
        if path.name in known:
            continue
        t = parse_file(path)
        if not t.utterances:
            print(f"  ! no utterances parsed: {path.name}")
            continue
        dup = con.execute(
            "SELECT id FROM meetings WHERE content_hash=? AND duplicate_of IS NULL", (t.content_hash,)
        ).fetchone()
        times = [u.clock for u in t.utterances]
        flags = []
        if dup:
            flags.append("duplicate")
        if t.clean_words < TINY_WORDS:
            flags.append("tiny")
        unknown_words = sum(len(u.words) for u in t.utterances if u.speaker is None)
        if t.clean_words and unknown_words / t.clean_words > 0.5:
            flags.append("noisy")
        date = t.captured_at[:10] if t.captured_at else None
        cur = con.execute(
            """INSERT INTO meetings(original_filename, current_filename, file_sha256, content_hash,
               duplicate_of, captured_at, meeting_date, first_utt_time, last_utt_time, quality_flags,
               raw_words, clean_words) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (path.name, path.name, t.sha256, t.content_hash, dup["id"] if dup else None, t.captured_at, date,
             times[0], times[-1], ",".join(flags), t.raw_words, t.clean_words),
        )
        mid = cur.lastrowid
        new += 1
        if dup:  # keep the row for traceability, but don't store the text twice
            continue
        stats = {}
        for seq, u in enumerate(t.utterances):
            pid = get_person(con, u.speaker, u.speaker) if u.speaker else None
            con.execute(
                "INSERT INTO utterances(meeting_id, seq, person_id, clock_time, text) VALUES (?,?,?,?,?)",
                (mid, seq, pid, u.clock, u.text),
            )
            if pid:
                c, w = stats.get(pid, (0, 0))
                stats[pid] = (c + 1, w + len(u.words))
        for pid, (c, w) in stats.items():
            con.execute("INSERT INTO meeting_participants VALUES (?,?,?,?)", (mid, pid, c, w))

    # duration from clock times of first/last utterance (handles midnight wrap)
    for r in con.execute("SELECT id, first_utt_time f, last_utt_time l FROM meetings"):
        h = lambda s: sum(int(x) * k for x, k in zip(s.split(":"), (3600, 60, 1)))
        d = (h(r["l"]) - h(r["f"])) % 86400
        con.execute("UPDATE meetings SET duration_min=? WHERE id=?", (d // 60, r["id"]))

    assign_titles(con)
    con.execute("INSERT INTO utterances_fts(utterances_fts) VALUES('rebuild')")
    con.commit()
    print(f"ingested {new} new file(s); {len(files)} total in folder")
    stats_cmd(con)


def assign_titles(con):
    people = [dict(r) for r in con.execute("SELECT * FROM people")]
    display = display_names(people)
    for m in con.execute("SELECT id, original_filename, clean_words, duplicate_of FROM meetings WHERE title_source IS NULL OR title_source='rule'").fetchall():
        src = m["duplicate_of"] or m["id"]
        speakers = [
            (r["name"], r["word_count"], r["is_me"])
            for r in con.execute(
                """SELECT p.name, mp.word_count, p.is_me FROM meeting_participants mp
                   JOIN people p ON p.id=mp.person_id WHERE mp.meeting_id=? ORDER BY mp.word_count DESC""",
                (src,),
            )
        ]
        total = sum(w for _, w, _ in speakers)
        title, source, conf = make_title(m["original_filename"], speakers, total, display)
        con.execute("UPDATE meetings SET title=?, title_source=?, title_confidence=? WHERE id=?", (title, source, conf, m["id"]))


def rename_plan():
    con = connect()
    rows, used = [], set()
    for m in con.execute("SELECT * FROM meetings ORDER BY captured_at, id"):
        ext = Path(m["original_filename"]).suffix
        title = m["title"] + (" dup" if m["duplicate_of"] else "")
        new = make_filename(m["meeting_date"], m["captured_at"], title, ext)
        base, n = new, 2
        while new in used:
            new = base.replace(ext, f"_{n}{ext}")
            n += 1
        used.add(new)
        if m["duplicate_of"]:
            new = f"duplicates/{new}"
        rows.append({
            "meeting_id": m["id"], "old_name": m["current_filename"], "new_name": new,
            "title": m["title"], "confidence": m["title_confidence"],
            "flags": m["quality_flags"] or "", "duration_min": m["duration_min"], "words": m["clean_words"],
        })
    with PLAN.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {PLAN.name} ({len(rows)} rows). Review it, edit new_name if you like, then run rename-apply.")


def rename_apply():
    con = connect()
    with PLAN.open() as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        old, new = TRANSCRIPTS / r["old_name"], TRANSCRIPTS / r["new_name"]
        if old == new:
            continue
        new.parent.mkdir(exist_ok=True)
        if not old.exists():
            print(f"  skip (missing): {old.name}")
            continue
        if new.exists():
            print(f"  skip (target exists): {new.name}")
            continue
        old.rename(new)
        con.execute("UPDATE meetings SET current_filename=? WHERE id=?", (r["new_name"], r["meeting_id"]))
        con.execute("INSERT INTO rename_log(meeting_id, old_name, new_name) VALUES (?,?,?)", (r["meeting_id"], r["old_name"], r["new_name"]))
    con.commit()
    print("renamed; originals recorded in rename_log (meetings.original_filename is unchanged)")


def stats_cmd(con=None):
    con = con or connect()
    q = lambda s: con.execute(s).fetchone()[0]
    print(f"meetings: {q('SELECT COUNT(*) FROM meetings')} "
          f"(duplicates: {q('SELECT COUNT(*) FROM meetings WHERE duplicate_of IS NOT NULL')}, "
          f"tiny: {q("SELECT COUNT(*) FROM meetings WHERE quality_flags LIKE '%tiny%'")})")
    print(f"people: {q('SELECT COUNT(*) FROM people')}  utterances: {q('SELECT COUNT(*) FROM utterances')}")
    print(f"words raw -> clean: {q('SELECT SUM(raw_words) FROM meetings')} -> {q('SELECT SUM(clean_words) FROM meetings')}")
    for r in con.execute("SELECT title_confidence c, COUNT(*) n FROM meetings GROUP BY c"):
        print(f"  title confidence {r['c']}: {r['n']}")


def person_id(con, name):
    """Resolve 'me'/your first name, full name, or unique first name to a people.id (else None)."""
    if not name:
        return None
    if name.strip().lower() in ("me", ME.split()[0].lower(), ME.lower()):
        name = ME
    r = con.execute("SELECT id FROM people WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    if r:
        return r["id"]
    rows = con.execute("SELECT id FROM people WHERE first=? COLLATE NOCASE", (name.split()[0],)).fetchall()
    return rows[0]["id"] if len(rows) == 1 else None


def show(meeting_id):
    """Compact cleaned transcript: consecutive utterances by one speaker are merged."""
    con = connect()
    m = con.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone()
    print(f"# [{m['id']}] {m['title']} | {m['meeting_date']} | {m['duration_min']} min")
    last, buf = object(), []
    for u in con.execute(
        "SELECT p.name, u.text FROM utterances u LEFT JOIN people p ON p.id=u.person_id WHERE meeting_id=? ORDER BY seq",
        (meeting_id,),
    ):
        if u["name"] != last and buf:
            print(f"{last or '?'}: {' '.join(buf)}")
            buf = []
        last = u["name"]
        buf.append(u["text"])
    if buf:
        print(f"{last or '?'}: {' '.join(buf)}")


def open_actions(with_name=None):
    con = connect()
    q = """SELECT a.id, a.status, a.text, o.name owner, c.name counterpart, a.mention_count n,
                  a.first_meeting_id fm, a.last_meeting_id lm
           FROM action_items a LEFT JOIN people o ON o.id=a.owner_id LEFT JOIN people c ON c.id=a.counterpart_id
           WHERE a.status IN ('open','in_progress')"""
    args = ()
    if with_name:
        q += " AND (c.name=? OR o.name=?)"
        args = (with_name, with_name)
    for r in con.execute(q + " ORDER BY a.id", args):
        print(f"A{r['id']} [{r['status']}] owner={r['owner']} with={r['counterpart']} seen={r['n']}x (m{r['fm']}..m{r['lm']}): {r['text']}")


def load(path):
    """Import one extraction JSON (see extractions/README in the plan). Idempotent per meeting."""
    import json
    con = connect()
    d = json.loads(Path(path).read_text())
    mid = d["meeting_id"]
    if con.execute("SELECT processed_at FROM meetings WHERE id=?", (mid,)).fetchone()["processed_at"]:
        print(f"meeting {mid} already processed; skipping")
        return
    cp = person_id(con, d.get("counterpart"))
    con.execute("UPDATE meetings SET summary=?, processed_at=datetime('now') WHERE id=?", (d["summary"], mid))
    for t in d.get("decisions", []):
        con.execute("INSERT INTO decisions(meeting_id, text) VALUES (?,?)", (mid, t))
    for a in d.get("actions", []):
        kind, aid = a.get("kind", "new"), a.get("match")
        if kind == "new" or not aid:
            aid = con.execute(
                """INSERT INTO action_items(text, owner_id, counterpart_id, due_date, first_meeting_id, last_meeting_id)
                   VALUES (?,?,?,?,?,?)""",
                (a["text"], person_id(con, a.get("owner")), cp, a.get("due"), mid, mid),
            ).lastrowid
            kind = "new"
        else:
            new_status = {"completed": "done", "dropped": "dropped", "progress": "in_progress"}.get(kind)
            old = con.execute("SELECT status FROM action_items WHERE id=?", (aid,)).fetchone()["status"]
            con.execute(
                "UPDATE action_items SET mention_count=mention_count+1, last_meeting_id=?, updated_at=datetime('now') WHERE id=?",
                (mid, aid),
            )
            if new_status and new_status != old:
                con.execute("UPDATE action_items SET status=? WHERE id=?", (new_status, aid))
                con.execute(
                    "INSERT INTO status_history(action_id, old_status, new_status, changed_by, meeting_id, evidence) VALUES (?,?,?,?,?,?)",
                    (aid, old, new_status, "llm", mid, a.get("quote")),
                )
        con.execute(
            "INSERT OR IGNORE INTO action_mentions(action_id, meeting_id, kind, quote, confirmed) VALUES (?,?,?,?,0)",
            (aid, mid, kind, a.get("quote")),
        )
    con.commit()
    print(f"loaded meeting {mid}: {len(d.get('actions', []))} action(s), {len(d.get('decisions', []))} decision(s)")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ingest":
        ingest("--rebuild" in sys.argv)
    elif cmd == "rename-plan":
        rename_plan()
    elif cmd == "rename-apply":
        rename_apply()
    elif cmd == "show":
        show(int(sys.argv[2]))
    elif cmd == "open-actions":
        open_actions(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "load":
        load(sys.argv[2])
    elif cmd == "stats":
        stats_cmd()
    elif cmd == "mom":
        from . import mom
        mom.main(sys.argv[2:])
    else:
        print(__doc__)
