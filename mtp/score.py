"""Score an extraction set against exported verdicts (compare_verdicts.json).

Gold = Claude-only items you judged as real misses (important/minor). For each, did the candidate set
contain a similar action (same meeting, sim >= 0.4)? Also reports candidate extras you did not judge.
  python -m mtp.score [--dir extractions_gemini] [--verdicts compare_verdicts.json]
"""
import argparse
import json

from . import cli
from .compare import sim, pair


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="extractions_gemini")
    ap.add_argument("--base", default="extractions")
    ap.add_argument("--verdicts", default="compare_verdicts.json")
    a = ap.parse_args()
    V = json.loads((cli.ROOT / a.verdicts).read_text())
    hit = {"important": [0, 0], "minor": [0, 0]}
    for k, v in sorted(V.items()):
        mid, side, i = k.split(":")
        if side != "A" or not v.startswith("real miss"):
            continue
        mid, i = int(mid), int(i)
        gold = json.loads((cli.ROOT / a.base / f"m{mid:03d}.json").read_text())["actions"][i]
        cand = json.loads((cli.ROOT / a.dir / f"m{mid:03d}.json").read_text())["actions"]
        best = max(cand, key=lambda c: sim(c, gold), default=None)
        ok = best is not None and sim(best, gold) >= 0.4
        lvl = "important" if "important" in v else "minor"
        hit[lvl][0] += ok
        hit[lvl][1] += 1
        print(f"{'FOUND ' if ok else 'MISSED'} [{lvl}] m{mid}: {gold['text'][:80]}" + (f"\n         -> {best['text'][:80]}" if ok else ""))
    tot_h, tot_n = sum(x[0] for x in hit.values()), sum(x[1] for x in hit.values())
    print(f"\nrecovered of your verdict-confirmed misses: important {hit['important'][0]}/{hit['important'][1]}, minor {hit['minor'][0]}/{hit['minor'][1]}  (total {tot_h}/{tot_n})")


if __name__ == "__main__":
    main()
