"""Quick descriptive look at the scored data (not the confirmatory analysis).

  python src/quicklook.py [--regimes R1,R3]
"""

from __future__ import annotations

import argparse
import math
from collections import defaultdict

from common import RESULTS, read_jsonl
from rules import RULE_IDS


def wilson(k, n, z=1.96):
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return 100 * (c - h), 100 * (c + h)


def pct(k, n):
    lo, hi = wilson(k, n)
    return f"{100 * k / n:5.1f} [{lo:4.0f},{hi:4.0f}] (n={n})" if n else "   --"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regimes", default="R1,R2,R3,R4")
    a = ap.parse_args()
    for reg in a.regimes.split(","):
        rows = read_jsonl(RESULTS / f"scored_{reg}.jsonl")
        if not rows:
            continue
        print(f"\n================ {reg}  ({len(rows)} scored) ================")
        cells = defaultdict(list)
        for r in rows:
            if r["block"] in ("A", "C", "D") and r["lang"] == "en":
                cells[(r["n"], r["comp"] if r["n"] else "none")].append(r)
        print(f"{'n':>3} {'comp':5} {'pass %':24} {'all-rules %':24} {'rule-level %':>12} {'loc':>5} {'tok':>5}")
        for (n, comp) in sorted(cells, key=lambda x: (x[0], x[1])):
            rs = cells[(n, comp)]
            k = sum(r["pass"] for r in rs)
            ce = [r["comply_every"] for r in rs if r["comply_every"] is not None]
            cr = [r["comply_rate"] for r in rs if r["comply_rate"] is not None]
            print(f"{n:>3} {comp:5} {pct(k, len(rs)):24} {pct(sum(ce), len(ce)) if ce else '--':24} "
                  f"{(100 * sum(cr) / len(cr)) if cr else float('nan'):12.1f} "
                  f"{sum(r['loc'] for r in rs) / len(rs):5.0f} {sum((r['answer_tokens'] or 0) for r in rs) / len(rs):5.0f}")
        # paired n=0 vs n=30 on the same tasks
        a0 = {r["task_id"]: r["pass"] for r in cells.get((0, "none"), [])}
        d30 = {r["task_id"]: r["pass"] for r in cells.get((30, "mix"), [])}
        common = sorted(set(a0) & set(d30))
        if common:
            lost = sum(a0[t] and not d30[t] for t in common)
            won = sum(d30[t] and not a0[t] for t in common)
            print(f"paired n=0 vs n=30 on {len(common)} tasks: lost {lost}, gained {won}")
        # natural compliance (n=0) and asked compliance (any n>0) per rule
        nat = {k: [] for k in RULE_IDS}
        ask = {k: [] for k in RULE_IDS}
        for r in rows:
            if r["lang"] != "en":
                continue
            if r["n"] == 0:
                for k in RULE_IDS:
                    nat[k].append(r["comply_all30"][k])
            for k, v in (r["comply"] or {}).items():
                ask[k].append(v)
        print("rule   natural(n=0)  when-asked")
        for k in RULE_IDS:
            nn, aa = nat[k], ask[k]
            print(f"{k:5}  {100 * sum(nn) / len(nn) if nn else float('nan'):6.0f}%     "
                  f"{100 * sum(aa) / len(aa) if aa else float('nan'):6.0f}%  (asked {len(aa)})")
        fails = defaultdict(int)
        for r in rows:
            if not r["pass"]:
                fails["timeout" if r["timeout"] else ("load error" if not r["load_ok"] else "wrong output")] += 1
        print("failure kinds:", dict(fails))


if __name__ == "__main__":
    main()
