"""Data-quality audit of all raw and scored results (run before the final analysis).

  python src/data_check.py [--rescore 150]   -> results/audit/data_check.json (+ printout)

1  completeness     every trial a regime ran has exactly one successful raw record and one scored record
2  raw quality      API errors, empty replies, no code block, truncation (finish_reason), model versions
3  scoring quality  sandbox-crash signature, unparsable / timeout / undeterminable rates per block
4  independence     identical replies across repeats of the same prompt (LF2 reps, LR, H reps)
5  multi-turn       RV second rounds have a longer prompt than their first round
6  determinism      a random sample is re-scored now and compared field by field
"""

from __future__ import annotations

import argparse
import collections
import json
import random

import numpy as np

from common import RESULTS, all_trials, load_tasks, read_jsonl
from design import in_regime
from timing import TIMES, limit_for

REGIMES = ("R1", "R2", "R3", "R4", "R5", "R6")
OUT = RESULTS / "audit"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rescore", type=int, default=150)
    args = ap.parse_args()
    trials = {t["trial_id"]: t for t in all_trials()}
    rep = {}
    flags = []

    raws, scs = {}, {}
    for g in REGIMES:
        raw_all = read_jsonl(RESULTS / f"raw_{g}.jsonl")
        ok = [r for r in raw_all if not r.get("error")]
        sc = read_jsonl(RESULTS / f"scored_{g}.jsonl")
        raws[g] = {r["trial_id"]: r for r in ok}
        scs[g] = {r["trial_id"]: r for r in sc}
        ran_blocks = {trials[t]["block"] for t in raws[g]}
        designed = {t for t, tr in trials.items() if tr["block"] in ran_blocks and in_regime(tr, g)}
        # 1 completeness
        c = {
            "blocks": sorted(ran_blocks),
            "designed": len(designed),
            "raw_ok": len(raws[g]),
            "raw_error_rows": len(raw_all) - len(ok),
            "raw_ok_duplicates": len(ok) - len(raws[g]),
            "missing_raw": len(designed - set(raws[g])),
            "raw_not_designed": len(set(raws[g]) - designed),
            "scored": len(scs[g]),
            "scored_duplicates": len(sc) - len(scs[g]),
            "missing_scored": len(set(raws[g]) - set(scs[g])),
            "scored_without_raw": len(set(scs[g]) - set(raws[g])),
        }
        # 2 raw quality
        texts = [r.get("text") or "" for r in raws[g].values()]
        fin = collections.Counter(r.get("finish_reason") for r in raws[g].values())
        c.update({
            "empty_reply": sum(1 for x in texts if not x.strip()),
            "no_code_fence": sum(1 for x in texts if "```" not in x),
            "finish_reasons": dict(fin),
            "model_versions": dict(collections.Counter(r.get("model_version") for r in raws[g].values())),
        })
        # 3 scoring quality, per block
        byb = collections.defaultdict(list)
        for s in scs[g].values():
            byb[s["block"]].append(s)
        c["crash_signature"] = sum(1 for s in scs[g].values()
                                   if not s["load_ok"] and not s["timeout"] and s["load_error"] is None)
        c["per_block"] = {b: {"n": len(v),
                              "unparsable": round(float(np.mean([not s["syntax_ok"] and not s["timeout"] for s in v])), 3),
                              "timeout": round(float(np.mean([s["timeout"] for s in v])), 3),
                              "dyn_undeterminable": round(float(np.mean([not s["dyn_determinable"] for s in v])), 3),
                              "pass": round(float(np.mean([s["pass"] for s in v])), 3)}
                          for b, v in sorted(byb.items())}
        rep[g] = c
        for k in ("raw_ok_duplicates", "missing_raw", "raw_not_designed", "scored_duplicates", "missing_scored",
                  "scored_without_raw", "crash_signature", "empty_reply"):
            if c[k]:
                flags.append(f"{g}: {k} = {c[k]}")
        for b, v in c["per_block"].items():
            if v["unparsable"] > 0.1 or v["timeout"] > 0.05:
                flags.append(f"{g} block {b}: unparsable {v['unparsable']}, timeout {v['timeout']}")
        trunc = sum(n for f, n in fin.items() if f not in ("stop", "end_turn", None))
        if trunc:
            flags.append(f"{g}: {trunc} replies not ended normally {dict(fin)}")

    # 4 independence of repeats: identical reply text to the first repetition
    ind = {}
    for g in REGIMES:
        r = raws[g]
        pairs = collections.defaultdict(list)
        for tid, rec in r.items():
            tr = trials[tid]
            if tr["block"] == "LF2":
                pairs["LF2 vs LF rep1"].append((rec["text"], r.get(tid.split("|r")[0].replace("LF2|", "LF|", 1), {}).get("text")))
            elif tr["block"] == "LR":
                pairs["LR vs L"].append((rec["text"], r.get(tid.replace("LR|", "L|", 1), {}).get("text")))
            elif tr["block"] == "H" and tid.endswith("|rep2"):
                pairs["H rep2 vs A"].append((rec["text"], r.get("A|" + tid.split("|", 1)[1].rsplit("|", 1)[0], {}).get("text")))
        for k, v in pairs.items():
            v = [(a, b) for a, b in v if b is not None]
            ind[f"{g} {k}"] = {"n": len(v), "identical_text": sum(a == b for a, b in v)}
            if v and sum(a == b for a, b in v) / len(v) > 0.2:
                flags.append(f"{g} {k}: {sum(a == b for a, b in v)}/{len(v)} repeats identical to the original")
    rep["repeat_independence"] = ind

    # 5 multi-turn sanity
    r1 = raws["R1"]
    rv = [(tid, rec) for tid, rec in r1.items() if tid.startswith("RV|")]
    shorter = [tid for tid, rec in rv
               if (rec.get("prompt_tokens") or 0) <= (r1.get(trials[tid]["followup"]["base"], {}).get("prompt_tokens") or 0)]
    rep["rv_prompt_not_longer"] = len(shorter)
    if shorter:
        flags.append(f"R1 RV: {len(shorter)} second rounds whose prompt is not longer than the first round")

    # 6 re-score a random sample
    if args.rescore:
        from score import score_one
        tasks = {t["task_id"]: t for t in load_tasks()}
        times = json.loads(TIMES.read_text(encoding="utf-8"))
        rng = random.Random(20261206)
        pool = [(g, tid) for g in REGIMES for tid in scs[g] if tid in raws[g]]
        sample = rng.sample(pool, args.rescore)
        diff = []
        for g, tid in sample:
            tr = trials[tid]
            new = score_one(raws[g][tid], tr, tasks[tr["task_id"]], limit_for(tr["task_id"], times))
            old = scs[g][tid]
            d = [k for k in ("syntax_ok", "load_ok", "pass", "comply_all30") if new[k] != old[k]]
            if d:
                diff.append({"regime": g, "trial_id": tid, "fields": d, "old_timeout": old["timeout"],
                             "new_timeout": new["timeout"],
                             "rules": [k for k in old["comply_all30"] if new["comply_all30"][k] != old["comply_all30"][k]]})
        rep["rescore"] = {"n": len(sample), "differ": len(diff), "cases": diff}
        if diff:
            flags.append(f"re-score: {len(diff)}/{len(sample)} differ")

    rep["flags"] = flags
    OUT.mkdir(exist_ok=True)
    (OUT / "data_check.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    for g in REGIMES:
        c = rep[g]
        print(f"== {g}: designed {c['designed']}, raw {c['raw_ok']} (+{c['raw_error_rows']} error rows), scored {c['scored']}, "
              f"blocks {','.join(c['blocks'])}")
        print(f"   finish {c['finish_reasons']}  models {c['model_versions']}  no fence {c['no_code_fence']}")
        for b, v in c["per_block"].items():
            print(f"   {b:4s} n={v['n']:5d} pass {v['pass']:.2f} unparsable {v['unparsable']:.3f} timeout {v['timeout']:.3f} "
                  f"dyn-undet {v['dyn_undeterminable']:.3f}")
    print("== repeats:", ind)
    print("== RV prompt not longer:", rep["rv_prompt_not_longer"])
    if args.rescore:
        print(f"== re-score: {rep['rescore']['differ']}/{rep['rescore']['n']} differ")
        for d in rep["rescore"]["cases"]:
            print("  ", d)
    print("== FLAGS")
    for f in flags:
        print("  -", f)


if __name__ == "__main__":
    main()
