---
name: results-audit
description: Audit the experiment data of the rule-tax study before any analysis or paper update. Use after new trials are scored, before running src/analyze.py, or when someone asks "is the data trustworthy / complete / reproducible". Checks completeness, duplicates, sandbox-crash signatures, re-scores random trials, and re-runs the checker unit tests.
---

# Results audit

Goal: decide whether `results/scored_*.jsonl` can be analysed. Never fix data silently; every change goes into the
change log in `docs/research_design.md`.

## Steps (run from the repository root)

1. **Checker unit tests** — must all pass:
   ```bash
   python src/test_rules.py
   ```
2. **Data audit** (completeness, duplicates, crash signatures, repeat independence, random re-scoring):
   ```bash
   python src/data_check.py --rescore 200      # -> results/audit/data_check.json
   ```
3. Read `results/audit/data_check.json` and report, per regime:
   - designed trials vs raw outputs vs scored records (every designed trial needs exactly one of each);
   - API error rows and duplicate trial ids (must be 0);
   - **crash signatures**: records marked "cannot load" whose code parses fine — this is how 6,020 records of
     R1 were once wrongly scored when the sandbox crashed under low memory. If any appear, re-score those
     records with `python src/score.py --regimes <R>` after deleting them (keep a `.bak` copy first);
   - re-score differences (`rescore.differ / rescore.n`, must be 0);
   - identical-output repeats (Qwen on LM Studio with a fixed seed repeats itself; do not report its
     test-retest reliability).
4. **Process hazards on Windows**: a scorer that writes nothing for several minutes and has no child processes
   is stalled. Kill it with `taskkill //F //PID <pid>` (killing the shell does not kill Python children) and rerun
   the same `score.py` command; it resumes. Never edit a shell script that is running — copy it first.
5. Summarise as a table: regime | designed | scored | problems | verdict (OK / needs re-score / blocked).

## Do not

- Do not drop or edit records to make a test significant.
- Do not judge model outputs yourself; compliance and correctness come only from `src/rules.py` and the test
  suites.
