---
name: run-prereg-stage
description: Add and run a new pre-registered experiment stage in the rule-tax study (design -> hash -> run -> score -> test). Use when a follow-up experiment is proposed, e.g. a new model regime, a new rule pair, or a new remedy.
---

# Run a pre-registered stage

The order matters: **register before looking at any outcome of the new trials.**

## 1. Design

1. Write the stage in `docs/followup_design.md`: hypothesis, blocks, regimes, trial counts, the exact test
   (statistic, one- or two-sided, correction family), and what counts as support.
2. Write `src/design_stageN.py` that appends the trials to `data/trials_followup.jsonl` and writes
   `results/followup/stageN_design.json`. Randomness only via `design.rng_for(trial_key)` (SHA-256 of the key),
   so the file is byte-identical on every run. Existing trial ids must not change.
3. Write `src/test_stageN.py` **now**, before any data exist.

## 2. Register

```bash
python src/design_stageN.py
for f in docs/followup_design.md results/followup/stageN_design.json src/design_stageN.py src/test_stageN.py; do
  date -Iseconds >> docs/prereg_timestamp.txt; sha256sum "$f" >> docs/prereg_timestamp.txt; done
```

## 3. Run and score

```bash
python src/run_trials.py --regime R1 --blocks <NEW> --workers 8                       # OpenAI regimes
python src/run_trials.py --regime R3 --blocks <NEW> --base-url http://HOST:1234/v1    # Qwen (LM Studio, parallel 1)
python src/score.py --regimes R1,R3
```

- Both scripts resume, so rerunning after an interruption is safe.
- For long chains, copy the shell script to a new "frozen" file and run that copy; never edit a running script.
- Credentials come from `.env` (`OPENAI_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`); never print them.

## 4. Test and report

1. Run the `results-audit` skill.
2. `python src/test_stageN.py`, which writes `results/followup/tests_stageN.json`.
3. Add the tests to `all_tests` in `src/analyze.py`, so they appear in Appendix A, then run the
   `regenerate-paper` skill.
4. Report every pre-registered test, including the ones that fail. Analyses added after seeing the data are
   labelled exploratory in the paper.
