# Rule Tax Study: constraint displacement in project rule files

How many `AGENTS.md`-style project rules can a coding model follow, what do they cost in functional correctness,
and does following one rule push the model into breaking another (*constraint displacement*)?

* Video summary (5 minutes): https://youtu.be/KJ1a_jL-v4s
* Paper (English and Traditional Chinese), AI usage reflection and video materials: `paper/`, `AI_REFLECTION.md`
  and `video/` will be added to this repository after the course submission. This release contains the code,
  data, raw model outputs, scores and pre-registration documents, which reproduce every number of the paper.
* Conversation log with the AI assistant, from the choice of topic onward (keys, emails and local user names
  redacted): [`docs/ai_conversation_log.md`](docs/ai_conversation_log.md)
* Pre-registration: [`docs/research_design.md`](docs/research_design.md) (main design, H1–H6, change log),
  [`docs/followup_design.md`](docs/followup_design.md) (stages 1–7), hashes and times in
  [`docs/prereg_timestamp.txt`](docs/prereg_timestamp.txt)

Every number, table and figure in the papers is produced by `src/analyze.py` from the files in `results/`.
No number is typed into the LaTeX source by hand: the text uses `\val{key}` macros defined in
`paper/generated/numbers.tex`, so a missing value shows up in the PDF as **??key??**.

## 1. Environment

| What | Version used |
|---|---|
| OS | Windows 11 (the code also runs on Linux/macOS) |
| Python | 3.12.8, packages in `requirements.txt` |
| LaTeX | MiKTeX: `pdflatex` + `bibtex` (English), `xelatex` + `bibtex` (Chinese; fonts PMingLiU and Microsoft JhengHei) |
| Claude Code CLI | 2.1.337 (only to re-run regime R5) |

```bash
pip install -r requirements.txt
```

Only **re-running the models** needs credentials. Put them in `.env` in the repository root or its parent folder
(never commit it):

```
OPENAI_API_KEY=...             # R1, R2, R6 (GPT-5-mini, GPT-5-nano)
CLAUDE_CODE_OAUTH_TOKEN=...    # R5 (Claude Sonnet via `claude -p`; create with `claude setup-token`)
```

R3/R4 (Qwen3-8B) need an OpenAI-compatible local server (we used LM Studio, model `qwen/qwen3-8b`,
context 16,384, parallel 1), passed with `--base-url http://HOST:1234/v1`.

## 2. Regimes and seeds

| Regime | Model and setting |
|---|---|
| R1 | `gpt-5-mini`, `reasoning_effort=minimal` |
| R2 | `gpt-5-mini`, `reasoning_effort=medium` |
| R3 | `qwen/qwen3-8b`, non-thinking (`/no_think`), T=0.7, top-p 0.8, top-k 20 |
| R4 | `qwen/qwen3-8b`, thinking, T=0.6, top-p 0.95, top-k 20 |
| R5 | Claude Sonnet 5.5 via `claude -p` (no tools, no settings, no session persistence) |
| R6 | `gpt-5-nano`, `reasoning_effort=minimal` |

Seeds: MBPP+ and HumanEval+ task sampling use seed 42; every other random choice (rule order, background rules,
control pairs) comes from `design.rng_for(...)`, a SHA-256 hash of the trial key, so the trial files are
byte-identical on every run. API calls pass `seed=42` where the backend supports it (GPT-5 models cannot set the
temperature). Model outputs are not deterministic, which is why all raw outputs are stored.

## 3. Reproduce the paper from the stored outputs (no API calls)

The repository ships every raw model output (`results/raw_<regime>.jsonl`) and every score
(`results/scored_<regime>.jsonl`). The 100 HumanEval+ tasks with their precomputed reference outputs are
`data/tasks_he.pkl.xz` (xz-compressed because the 248 MB pickle exceeds GitHub's file limit); the code reads it
directly, so no manual step is needed. From the repository root:

```bash
# 0. (optional) re-check the rule checkers and the data
python src/test_rules.py                    # unit tests of the 30 checkers
python src/data_check.py --rescore 200      # completeness, duplicates, crash signatures, re-scores 200 random trials
                                            #   -> results/audit/data_check.json

# 1. pre-registered tests (each writes a JSON file and prints the results)
python src/test_main.py                     # H1-H6                      -> results/tests_main.json
python src/test_followup.py                 # stage 2 (T1, T2)           -> results/followup/tests.json
python src/test_load.py                     # stage 3 (T-L1, R1 and R2)  -> results/followup/tests_load.json
python src/test_load.py --regimes R3,R5     # stage 4.2 (T-X)
python src/test_load.py --regimes R1 --block LR   # stage 4.6 (T-R, replication over time) -> tests_load_LR_R1.json
python src/test_stage4.py                   # stage 4 (T-H, T-D, T-G, T-D2) -> results/followup/tests_stage4.json
python src/test_stage5.py                   # stages 5-6 (T-F, T-S, T-V, T-X1/2, T-F4, T-E1) -> tests_stage5.json
python src/test_stage7.py                   # stage 7 (T-W, T-Q, T-D3)   -> results/followup/tests_stage7.json

# 2. every number, table and figure of the paper
python src/analyze.py                       # -> paper/generated/*.tex, paper/figures/*.pdf, results/analysis.json

# 3. build the papers (once paper/ is added)
cd paper
pdflatex main && bibtex main && pdflatex main && pdflatex main
xelatex main_zh && bibtex main_zh && xelatex main_zh && xelatex main_zh
cd ..

# 4. pre-submission checks: citations, undefined \val, EN/ZH parity, hand-typed numbers, prereg hashes, page limit
python src/paper_check.py
```

`src/analyze.py` reads the scored data and the test JSON files; it computes the displacement odds ratios,
the rule-tax table and the figures itself and copies the test statistics from the JSON files.

## 4. Re-run everything from scratch (needs API access and a local GPU server)

```bash
# tasks and trial lists (deterministic)
python src/tasks.py                          # 100 MBPP+ tasks -> data/tasks.pkl
python src/tasks_humaneval.py                # 100 HumanEval+ tasks -> data/tasks_he.pkl
python src/design.py                         # main design -> data/trials.jsonl
python src/feasibility.py                    # joint satisfiability of the 30 rules per task

# main design (blocks A-H); example for R1, same for R2-R6 (see docs for which blocks each regime runs)
python src/run_trials.py --regime R1 --blocks A,B,C,D,E,F,G,H --workers 8
python src/run_trials.py --regime R3 --blocks A,B,C,D,E,F,G,H --base-url http://HOST:1234/v1
python src/score.py --regimes R1

# follow-up stages; each design script must run after the previous stage is scored,
# because later stages are chosen from earlier data
python src/design_followup.py stage1  && python src/run_trials.py --regime R1 --blocks U && python src/score.py --regimes R1
python src/select_pairs.py --regime R1
python src/design_followup.py stage2 --pairs results/followup/predictions.json   # block P
python src/design_load.py                    # stage 3, block L
python src/design_stage4.py                  # LH, LD, LG, LR
python src/design_stage5.py                  # LF, LS, RV, LX
python src/design_stage6.py                  # LF2, LE
python src/design_stage7.py                  # LW, RQ, LD2
python src/run_trials.py --regime R1 --blocks L,LH,LD,LG,LF,LS,RV,LX,LF2,LE,LW,LD2
python src/score.py --regimes R1
```

The exact commands and order we ran are in the frozen shell scripts `results/logs/run_frozen.sh` and
`results/logs/run_stage7.sh`, with their logs next to them. Blocks per regime are listed in
`docs/followup_design.md`.

## Video slides

`video/slides.pptx` (8 slides) and the narration script `video/逐字稿.md` are for the 5-minute video.
The slides read every number from `paper/generated/numbers.tex`; rebuild them with
`python video/make_slides.py` (needs `python-pptx`; figures are rendered from `paper/figures/*.pdf` into `video/img/`).

## 5. Agent skills

The pipeline is packaged as [Claude Code skills](https://code.claude.com/docs/en/skills) in `.claude/skills/`.
Open this folder in Claude Code and ask for a skill by name (for example `/results-audit`), or let the agent pick it
from its description.

| Skill | What the agent does |
|---|---|
| `results-audit` | unit-tests the checkers, runs `data_check.py`, looks for crash signatures, stalled scorers and duplicates, reports per regime |
| `regenerate-paper` | reruns the tests and `analyze.py`, rebuilds both PDFs, then runs the checks |
| `citation-check` | runs `src/paper_check.py`, verifies every new citation against its source and logs it in `paper/references_verification.md`, checks each claim against its test |
| `run-prereg-stage` | adds a follow-up stage in the required order: design, sha256 registration, run, score, test, report |
| `literature-search` | searches from several angles, verifies each source before it is cited, writes novelty claims carefully |

## 6. Layout

```text
rule_tax_study/
├── .claude/skills/        agent skills (section 5)
├── docs/                  pre-registration documents, change log, hashes, AI conversation log
├── src/
│   ├── rules.py           the 30 rules (English / Traditional Chinese) and their checkers
│   ├── test_rules.py      checker unit tests
│   ├── sandbox.py         cross-platform test runner (comparison logic copied from EvalPlus 0.3.1)
│   ├── tasks*.py          task sampling
│   ├── design*.py         trial generation for each stage
│   ├── run_trials.py      model calls (resumable), raw outputs
│   ├── score.py           correctness + compliance with all 30 rules (resumable)
│   ├── test_*.py          pre-registered tests
│   ├── data_check.py      data-quality audit; audit.py: checker audit
│   ├── analyze.py         all numbers, tables and figures of the paper
│   └── paper_check.py     pre-submission checks of both papers
├── data/                  tasks, ground-truth outputs, trial lists
├── results/               raw_*.jsonl, scored_*.jsonl, followup/, audit/, logs/
└── paper/                 generated/ and figures/ are written by src/analyze.py (paper sources added later)
```

## 7. Known issues and decisions (details in the change logs)

* The sandbox can crash under low system memory; `score.py` retries and leaves such trials unscored instead
  of recording a failure. Earlier crashed records were removed and re-scored (`docs/research_design.md`, change log).
* Qwen3-8B ran with a fixed seed on LM Studio, so identical prompts gave identical outputs; its test-retest
  reliability is not reported.
* The pre-registered replication over time (block LR, R1, run on 2026-12-08 by chain D of
  `results/logs/run_frozen.sh`) is reported in the paper as test T-R.
* `src/analyze.py` also writes the pre-registered secondary analyses (test-retest, rule channel, Chinese rules,
  H3 mechanism models, realism tags, sensitivity analyses, a paired check of the CMH tests and a global Holm
  correction) to `paper/generated/tab_secondary.tex` and `numbers.tex`; see the 2026-12-11 entry of the change log
  in `docs/research_design.md`.
