import Link from "next/link";
import { notFound } from "next/navigation";
import { getMeeting } from "@/lib/db";

export const dynamic = "force-dynamic";

export default async function MeetingPage({ params }: { params: Promise<{ id: string }> }) {
  const data = getMeeting(Number((await params).id));
  if (!data) notFound();
  const { m, turns, decisions, actions, src } = data;
  return (
    <>
      <p><Link href="/">← All meetings</Link></p>
      <h1>{m.title}</h1>
      <p className="mut">
        #{m.id} · {m.meeting_date} · {m.duration_min ?? "?"} min · {m.current_filename}
        {m.duplicate_of && <> · duplicate of <Link href={`/meetings/${src}`}>#{src}</Link></>}
      </p>
      {m.summary && <section><h2>Summary</h2><p>{m.summary}</p></section>}
      {decisions.length > 0 && <section><h2>Decisions</h2><ul>{decisions.map((d, i) => <li key={i}>{d.text}</li>)}</ul></section>}
      {actions.length > 0 && (
        <section><h2>Action items</h2>
          <ul>{actions.map((a) => (
            <li key={a.id + a.kind}><span className="tag">{a.kind}</span><span className="tag">{a.status}</span>
              {a.owner && <b>{a.owner}: </b>}{a.text}</li>
          ))}</ul>
        </section>
      )}
      <section><h2>Transcript</h2>
        {turns.map((t, i) => (
          <div key={i} className="turn">
            <div className="who">{t.speaker ?? "Unknown"} <span className="mut">{t.t}</span></div>
            <div>{t.text}</div>
          </div>
        ))}
      </section>
    </>
  );
}
