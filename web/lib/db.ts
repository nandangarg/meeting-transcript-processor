import Database from "better-sqlite3";
import path from "node:path";

// Read-only connection to the project's meetings.db (override with MTP_DB).
const file = process.env.MTP_DB ?? path.join(process.cwd(), "..", "meetings.db");
const g = globalThis as unknown as { _db?: Database.Database };
export const db = (g._db ??= new Database(file, { readonly: true, fileMustExist: true }));

export type Meeting = {
  id: number; title: string; meeting_date: string; duration_min: number | null;
  quality_flags: string | null; duplicate_of: number | null; clean_words: number;
  summary: string | null; participants: string | null;
};

export function listMeetings(opts: { person?: string; q?: string; dupes?: boolean }): Meeting[] {
  const where: string[] = [];
  const args: (string | number)[] = [];
  if (!opts.dupes) where.push("m.duplicate_of IS NULL");
  if (opts.person) {
    where.push(`EXISTS (SELECT 1 FROM meeting_participants mp JOIN people p ON p.id=mp.person_id
                        WHERE mp.meeting_id=COALESCE(m.duplicate_of, m.id) AND p.name=?)`);
    args.push(opts.person);
  }
  const q = opts.q?.trim();
  if (q) {
    // quote each term so FTS5 syntax characters in user input can't break the query
    const match = q.split(/\s+/).map((t) => `"${t.replace(/"/g, "")}"`).join(" ");
    where.push(`COALESCE(m.duplicate_of, m.id) IN (SELECT u.meeting_id FROM utterances_fts f
                JOIN utterances u ON u.id=f.rowid WHERE utterances_fts MATCH ?)`);
    args.push(match);
  }
  return db.prepare(
    `SELECT m.id, m.title, m.meeting_date, m.duration_min, m.quality_flags, m.duplicate_of, m.clean_words, m.summary,
       (SELECT group_concat(p.name, ', ') FROM meeting_participants mp JOIN people p ON p.id=mp.person_id
         WHERE mp.meeting_id=COALESCE(m.duplicate_of, m.id) AND p.is_me=0) AS participants
     FROM meetings m ${where.length ? "WHERE " + where.join(" AND ") : ""}
     ORDER BY m.captured_at DESC, m.id DESC`
  ).all(...args) as Meeting[];
}

export function people(): { name: string; n: number }[] {
  return db.prepare(
    `SELECT p.name, COUNT(DISTINCT m.id) n FROM people p
     JOIN meeting_participants mp ON mp.person_id=p.id JOIN meetings m ON m.id=mp.meeting_id
     WHERE p.is_me=0 AND m.duplicate_of IS NULL GROUP BY p.id ORDER BY n DESC, p.name`
  ).all() as { name: string; n: number }[];
}

export function getMeeting(id: number) {
  const m = db.prepare("SELECT * FROM meetings WHERE id=?").get(id) as (Meeting & { current_filename: string }) | undefined;
  if (!m) return null;
  const src = m.duplicate_of ?? m.id; // duplicates store no utterances; show the original's
  const rows = db.prepare(
    `SELECT p.name speaker, u.clock_time t, u.text FROM utterances u LEFT JOIN people p ON p.id=u.person_id
     WHERE u.meeting_id=? ORDER BY u.seq`
  ).all(src) as { speaker: string | null; t: string; text: string }[];
  const turns: { speaker: string | null; t: string; text: string }[] = [];
  for (const r of rows) {
    const last = turns[turns.length - 1];
    if (last && last.speaker === r.speaker) last.text += " " + r.text;
    else turns.push({ ...r });
  }
  const decisions = db.prepare("SELECT text FROM decisions WHERE meeting_id=?").all(m.id) as { text: string }[];
  const actions = db.prepare(
    `SELECT a.id, a.text, a.status, o.name owner, am.kind FROM action_mentions am
     JOIN action_items a ON a.id=am.action_id LEFT JOIN people o ON o.id=a.owner_id
     WHERE am.meeting_id=? ORDER BY a.id`
  ).all(m.id) as { id: number; text: string; status: string; owner: string | null; kind: string }[];
  return { m, turns, decisions, actions, src };
}
