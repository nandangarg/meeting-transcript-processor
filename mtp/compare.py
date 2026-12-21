"""Side-by-side comparison of two extraction sets (default: Claude `extractions/` vs `extractions_gemini/`).

  python -m mtp.compare [--a extractions] [--b extractions_gemini] [--labels Claude Gemini] [--out compare_report.html]

No LLM involved: actions are paired by owner + text similarity, quotes are checked against the
transcript text, and an HTML report is written for manual review (verdicts are saved in the browser
and can be exported as JSON to become a gold set).
"""
import argparse
import html
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from . import cli

STOP = set("a an the to of and or for in on at with by from is are be this that it as up out about into their his her they "
           "we you i will would should can could has have had do does did not no".split())
THRESHOLD = 0.30


def words(t):
    return re.findall(r"[a-z0-9']+", (t or "").lower())


def sim(a: dict, b: dict) -> float:
    wa, wb = {w for w in words(a["text"]) if w not in STOP}, {w for w in words(b["text"]) if w not in STOP}
    j = len(wa & wb) / len(wa | wb) if wa | wb else 0
    r = SequenceMatcher(None, a["text"].lower(), b["text"].lower()).ratio()
    s = 0.6 * j + 0.4 * r
    oa, ob = (a.get("owner") or "").split(" ")[0].lower(), (b.get("owner") or "").split(" ")[0].lower()
    if oa and ob:
        s += 0.1 if oa == ob else -0.1
    return s


def pair(xs: list, ys: list):
    scored = sorted(((sim(x, y), i, j) for i, x in enumerate(xs) for j, y in enumerate(ys)), reverse=True)
    used_i, used_j, pairs = set(), set(), []
    for s, i, j in scored:
        if s < THRESHOLD:
            break
        if i in used_i or j in used_j:
            continue
        used_i.add(i), used_j.add(j)
        pairs.append((i, j, s))
    return (sorted(pairs), [i for i in range(len(xs)) if i not in used_i], [j for j in range(len(ys)) if j not in used_j])


def transcript_text(con, mid):
    return " ".join(" ".join(words(r["text"])) for r in con.execute("SELECT text FROM utterances WHERE meeting_id=? ORDER BY seq", (mid,)))


def quote_ok(quote, tx):
    segs = [s for s in re.split(r"\.\.\.|…", quote or "") if len(words(s)) >= 3]
    if not segs:
        return None
    for seg in segs:
        n = " ".join(words(seg))
        if n in tx:
            continue
        m = SequenceMatcher(None, tx, n, autojunk=False).find_longest_match(0, len(tx), 0, len(n))
        if m.size < 0.8 * len(n):
            return False
    return True


CSS = """
:root{--bg:#fff;--fg:#1b1f24;--mut:#667085;--line:#e4e7ec;--card:#f8f9fb;--a:#2457c5;--b:#a15c00;--ok:#1a7f4b;--bad:#b42318}
@media(prefers-color-scheme:dark){:root{--bg:#14171c;--fg:#e8eaee;--mut:#9aa3b2;--line:#2a3039;--card:#1b2027;--a:#7fa6ff;--b:#f0b35c;--ok:#4cc38a;--bad:#ff8a80}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px 80px}h1{font-size:22px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 8px;border-top:1px solid var(--line);padding-top:20px}
h3{font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);margin:18px 0 6px}.mut{color:var(--mut)}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{font-size:12px;color:var(--mut)}
.num{text-align:right;font-variant-numeric:tabular-nums}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:6px 0}
.cell{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px}.cell.empty{background:transparent;border-style:dashed;color:var(--mut)}
.A{border-left:3px solid var(--a)}.B{border-left:3px solid var(--b)}.meta{font-size:12px;color:var(--mut);margin-top:4px}.q{font-style:italic}
.tag{display:inline-block;font-size:11px;padding:0 6px;border-radius:9px;border:1px solid var(--line);margin-right:4px}.good{color:var(--ok)}.warn{color:var(--bad)}
.sum{white-space:pre-wrap}select{font:inherit;margin-top:6px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:2px 4px}
.bar{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 0;z-index:2;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
button{font:inherit;padding:4px 12px;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:6px;cursor:pointer}
@media(max-width:700px){.grid{grid-template-columns:1fr}}
"""

JS = """
const KEY='mtp-compare-verdicts:__OUT__';let V={};try{V=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){}
function tally(){const t={};document.querySelectorAll('select[data-id]').forEach(s=>{if(s.value){t[s.value]=(t[s.value]||0)+1}});
document.getElementById('tally').textContent=Object.entries(t).map(([k,v])=>k+': '+v).join(' · ')||'no verdicts yet'}
document.querySelectorAll('select[data-id]').forEach(s=>{if(V[s.dataset.id])s.value=V[s.dataset.id];
s.addEventListener('change',()=>{V[s.dataset.id]=s.value;try{localStorage.setItem(KEY,JSON.stringify(V))}catch(e){};tally()})});
document.getElementById('export').onclick=()=>{const b=new Blob([JSON.stringify(V,null,1)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='compare_verdicts.json';a.click()};tally();
"""


def e(x):
    return html.escape(str(x if x is not None else ""))


def item_cell(side, label, it, qok):
    if it is None:
        return f'<div class="cell empty">— not found by {e(label)} —</div>'
    flags = f'<span class="tag">{e(it.get("kind","new"))}' + (f' → #{it["match"]}' if it.get("match") else "") + "</span>"
    if it.get("owner"):
        flags += f'<span class="tag">{e(it["owner"])}</span>'
    if qok is False:
        flags += '<span class="tag warn">quote not in transcript</span>'
    return (f'<div class="cell {side}"><div>{e(it["text"])}</div><div class="meta">{flags}</div>'
            f'<div class="meta q">“{e(it.get("quote",""))}”</div></div>')


def verdict(vid, kind):
    opts = {"miss": ["", "real miss (important)", "real miss (minor)", "not an action / noise"],
            "extra": ["", "valid extra", "duplicate of another", "not an action / noise", "hallucinated"]}[kind]
    return f'<select data-id="{e(vid)}">' + "".join(f'<option value="{e(o)}">{e(o) or "verdict…"}</option>' for o in opts) + "</select>"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="extractions")
    ap.add_argument("--b", default="extractions_gemini")
    ap.add_argument("--labels", nargs=2, default=["Claude", "Gemini"])
    ap.add_argument("--out", default="compare_report.html")
    args = ap.parse_args()
    LA, LB = args.labels
    da, db = cli.ROOT / args.a, cli.ROOT / args.b
    ids = sorted(int(p.stem[1:]) for p in da.glob("m*.json") if (db / p.name).exists())
    con = cli.connect()

    tot = dict(a=0, b=0, matched=0, kind_agree=0, rep_a=0, rep_hit=0, qbad_a=0, qbad_b=0, qn_a=0, qn_b=0, dec_a=0, dec_b=0, dec_m=0)
    sections, rows = [], []
    for mid in ids:
        A, B = json.loads((da / f"m{mid:03d}.json").read_text()), json.loads((db / f"m{mid:03d}.json").read_text())
        m = con.execute("SELECT title, meeting_date FROM meetings WHERE id=?", (mid,)).fetchone()
        tx = transcript_text(con, mid)
        qa = [quote_ok(x.get("quote"), tx) for x in A["actions"]]
        qb = [quote_ok(x.get("quote"), tx) for x in B["actions"]]
        pairs, only_a, only_b = pair(A["actions"], B["actions"])
        dpairs, dona, donb = pair([{"text": t} for t in A["decisions"]], [{"text": t} for t in B["decisions"]])

        tot["a"] += len(A["actions"]); tot["b"] += len(B["actions"]); tot["matched"] += len(pairs)
        tot["dec_a"] += len(A["decisions"]); tot["dec_b"] += len(B["decisions"]); tot["dec_m"] += len(dpairs)
        for i, j, _ in pairs:
            ka, kb = A["actions"][i].get("kind", "new"), B["actions"][j].get("kind", "new")
            tot["kind_agree"] += (ka == "new") == (kb == "new")
        for i, x in enumerate(A["actions"]):
            if x.get("kind", "new") != "new":
                tot["rep_a"] += 1
                hit = next((B["actions"][j].get("kind", "new") != "new" for ii, j, _ in pairs if ii == i), False)
                tot["rep_hit"] += bool(hit)
        for flags, key in ((qa, "a"), (qb, "b")):
            tot["qn_" + key] += sum(f is not None for f in flags)
            tot["qbad_" + key] += sum(f is False for f in flags)
        rows.append((mid, m, len(A["actions"]), len(B["actions"]), len(pairs), len(A["decisions"]), len(B["decisions"]), len(dpairs)))

        s = [f'<h2>[{mid}] {e(m["title"])} <span class="mut">· {e(m["meeting_date"])}</span></h2>',
             f'<h3>Summaries</h3><div class="grid"><div class="cell A sum"><b>{e(LA)}</b><br>{e(A["summary"])}</div>'
             f'<div class="cell B sum"><b>{e(LB)}</b><br>{e(B["summary"])}</div></div>',
             f'<h3>Actions found by both ({len(pairs)})</h3>']
        for i, j, sc in pairs:
            s.append(f'<div class="grid">{item_cell("A", LA, A["actions"][i], qa[i])}{item_cell("B", LB, B["actions"][j], qb[j])}</div>')
        s.append(f'<h3>Only {e(LA)} ({len(only_a)}) — did {e(LB)} miss them?</h3>')
        for i in only_a:
            s.append(f'<div class="grid">{item_cell("A", LA, A["actions"][i], qa[i])}<div class="cell empty">{verdict(f"{mid}:A:{i}", "miss")}</div></div>')
        s.append(f'<h3>Only {e(LB)} ({len(only_b)}) — valid extra or noise?</h3>')
        for j in only_b:
            s.append(f'<div class="grid"><div class="cell empty">{verdict(f"{mid}:B:{j}", "extra")}</div>{item_cell("B", LB, B["actions"][j], qb[j])}</div>')
        s.append(f'<h3>Decisions</h3><div class="grid"><div class="cell A">' +
                 ("".join(f"<div>• {e(t)}</div>" for t in A["decisions"]) or '<span class="mut">none</span>') +
                 '</div><div class="cell B">' + ("".join(f"<div>• {e(t)}</div>" for t in B["decisions"]) or '<span class="mut">none</span>') + "</div></div>")
        sections.append("\n".join(s))

    pct = lambda n, d: f"{100 * n / d:.0f}%" if d else "–"
    head = (f'<tr><th>Meeting</th><th class="num">{e(LA)} actions</th><th class="num">{e(LB)} actions</th><th class="num">Matched</th>'
            f'<th class="num">Decisions {e(LA)}/{e(LB)}/matched</th></tr>')
    body = "".join(
        f'<tr><td>[{r[0]}] {e(r[1]["title"])} <span class="mut">{e(r[1]["meeting_date"])}</span></td><td class="num">{r[2]}</td><td class="num">{r[3]}</td>'
        f'<td class="num">{r[4]}</td><td class="num">{r[5]} / {r[6]} / {r[7]}</td></tr>' for r in rows)
    summary = f"""
<table>{head}{body}</table>
<h3>Automatic metrics (treating {e(LA)} as the reference — it is not ground truth)</h3>
<table>
<tr><td>Action recall ({e(LB)} found of {e(LA)}'s)</td><td class="num"><b>{pct(tot["matched"], tot["a"])}</b></td><td class="mut">{tot["matched"]} / {tot["a"]}</td></tr>
<tr><td>Action precision ({e(LB)}'s that match {e(LA)}'s — extras may still be valid, see verdicts)</td><td class="num"><b>{pct(tot["matched"], tot["b"])}</b></td><td class="mut">{tot["matched"]} / {tot["b"]}</td></tr>
<tr><td>Decision recall</td><td class="num"><b>{pct(tot["dec_m"], tot["dec_a"])}</b></td><td class="mut">{tot["dec_m"]} / {tot["dec_a"]}</td></tr>
<tr><td>Repeat/completion detection ({e(LA)}'s repeated/completed items that {e(LB)} also linked)</td><td class="num"><b>{pct(tot["rep_hit"], tot["rep_a"])}</b></td><td class="mut">{tot["rep_hit"]} / {tot["rep_a"]}</td></tr>
<tr><td>Quotes not found in transcript — {e(LA)}</td><td class="num"><b class="{'warn' if tot['qbad_a'] else 'good'}">{tot["qbad_a"]}</b></td><td class="mut">of {tot["qn_a"]}</td></tr>
<tr><td>Quotes not found in transcript — {e(LB)}</td><td class="num"><b class="{'warn' if tot['qbad_b'] else 'good'}">{tot["qbad_b"]}</b></td><td class="mut">of {tot["qn_b"]}</td></tr>
</table>"""

    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Extraction comparison</title><style>{CSS}</style></head><body><main>
<h1>Extraction comparison: {e(LA)} vs {e(LB)}</h1>
<p class="mut">Pairing is by owner + wording similarity (threshold {THRESHOLD}); a few pairs may be wrong. Use the verdict dropdowns on unmatched items — they save in this browser.</p>
<div class="bar"><span id="tally" class="mut"></span><button id="export">Export verdicts (JSON)</button></div>
{summary}
{"".join(sections)}
</main><script>{JS.replace('__OUT__', args.out)}</script></body></html>"""
    out = cli.ROOT / args.out
    out.write_text(page)
    print(f"wrote {out}  ({len(ids)} meetings)")
    print(f"action recall {pct(tot['matched'], tot['a'])} | precision {pct(tot['matched'], tot['b'])} | decisions {pct(tot['dec_m'], tot['dec_a'])} | "
          f"repeat detection {pct(tot['rep_hit'], tot['rep_a'])} | bad quotes {LA} {tot['qbad_a']}/{tot['qn_a']}, {LB} {tot['qbad_b']}/{tot['qn_b']}")


if __name__ == "__main__":
    main()
