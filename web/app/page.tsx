import Link from "next/link";
import { listMeetings, people } from "@/lib/db";

export const dynamic = "force-dynamic";

export default async function Home({ searchParams }: { searchParams: Promise<{ person?: string; q?: string; dupes?: string }> }) {
  const { person, q, dupes } = await searchParams;
  const meetings = listMeetings({ person, q, dupes: dupes === "1" });
  return (
    <>
      <form className="filters">
        <select name="person" defaultValue={person ?? ""}>
          <option value="">Everyone</option>
          {people().map((p) => <option key={p.name} value={p.name}>{p.name} ({p.n})</option>)}
        </select>
        <input name="q" defaultValue={q} placeholder="Search transcript text…" />
        <label><input type="checkbox" name="dupes" value="1" defaultChecked={dupes === "1"} /> show duplicates</label>
        <button>Filter</button>
        {(person || q || dupes) && <Link href="/">Clear</Link>}
      </form>
      <p className="mut">{meetings.length} meeting(s)</p>
      <ul className="list">
        {meetings.map((m) => (
          <li key={m.id}>
            <Link href={`/meetings/${m.id}`}>
              <b>{m.title}</b>
              <span className="mut"> · {m.meeting_date} · {m.duration_min ?? "?"} min · {m.clean_words} words</span>
              {m.duplicate_of && <span className="tag">duplicate of #{m.duplicate_of}</span>}
              {m.quality_flags?.split(",").filter((f) => f && f !== "duplicate").map((f) => <span key={f} className="tag">{f}</span>)}
            </Link>
            {m.participants && <div className="mut small">{m.participants}</div>}
            {m.summary && <div className="small clamp">{m.summary}</div>}
          </li>
        ))}
      </ul>
    </>
  );
}
