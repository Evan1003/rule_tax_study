"""One-off correction after the checker audit (2026-12-06, results/audit/): M8 counted `return`
statements of helpers nested directly in the required function. M8 is static, so it is recomputed
from the stored code without re-running the tests. Backups: results/scored_<regime>.jsonl.preM8fix

  python src/recheck_m8.py R1 R2 R3 R4 R5
"""

from __future__ import annotations

import json
import pickle
import shutil
import sys

from common import RESULTS, TASKS_PKL, extract_code, read_jsonl
from rules import RULE, Ctx


def main() -> None:
    entry = {t["task_id"]: t["entry_point"] for t in pickle.loads(TASKS_PKL.read_bytes())}
    for reg in sys.argv[1:]:
        path = RESULTS / f"scored_{reg}.jsonl"
        if not path.exists():
            continue
        raw = {r["trial_id"]: r.get("text", "") for r in read_jsonl(RESULTS / f"raw_{reg}.jsonl") if not r.get("error")}
        rows = read_jsonl(path)
        changed = 0
        for r in rows:
            code, _ = extract_code(raw[r["trial_id"]])
            c = Ctx(code, entry[r["task_id"]], {})
            new = bool(RULE["M8"]["check"](c)) if c.tree is not None else False
            if new != r["comply_all30"]["M8"]:
                changed += 1
                r["comply_all30"]["M8"] = new
                if "M8" in r["comply"]:
                    r["comply"]["M8"] = new
                    asked = list(r["comply"])
                    r["comply_rate"] = sum(r["comply"].values()) / len(asked)
                    r["comply_every"] = all(r["comply"].values())
            r["m8_fixed"] = True
        bak = path.with_suffix(".jsonl.preM8fix")
        if not bak.exists():
            shutil.copy(path, bak)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        tmp.replace(path)
        print(f"{reg}: {len(rows)} rows, M8 changed in {changed}")


if __name__ == "__main__":
    main()
