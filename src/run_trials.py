"""Run the trials of one regime and store raw model outputs (resumable).

  python src/run_trials.py --regime R1 [--blocks A,C,D] [--workers 8]
  python src/run_trials.py --regime R3 --base-url http://HOST:1234/v1

Regimes
  R1  gpt-5-mini, reasoning_effort=minimal          (OpenAI API)
  R2  gpt-5-mini, reasoning_effort=medium           (OpenAI API)
  R3  qwen/qwen3-8b, non-thinking (/no_think)       (LM Studio; T=0.7, top_p=0.8, top_k=20)
  R4  qwen/qwen3-8b, thinking                       (LM Studio; T=0.6, top_p=0.95, top_k=20)
  R5  Claude Sonnet via headless Claude Code (`claude -p`), one fresh session per trial:
      --system-prompt replaces Claude Code's default prompt, --tools "" (no tools),
      --setting-sources "" and --strict-mcp-config (no settings / MCP), --no-session-persistence,
      run in an empty directory (no CLAUDE.md / memory). Claude Code still appends per-machine
      context (OS, cwd, account e-mail); it is identical in every R5 condition (verified, see paper).
      Auth: CLAUDE_CODE_OAUTH_TOKEN from .env (`claude setup-token`). Sampling cannot be set.
Output: results/raw_<regime>.jsonl (one line per trial; failed calls are retried, then logged as error)
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openai import OpenAI

from common import RESULTS, TASKS_PKL, all_trials, append_jsonl, load_env, load_tasks, read_jsonl
from design import in_regime
from prompts import build_messages

REGIMES = {
    "R1": {"backend": "openai", "model": "gpt-5-mini", "effort": "minimal"},
    "R2": {"backend": "openai", "model": "gpt-5-mini", "effort": "medium"},
    "R3": {"backend": "lmstudio", "model": "qwen/qwen3-8b", "think": False,
           "sampling": {"temperature": 0.7, "top_p": 0.8, "top_k": 20}, "max_tokens": 4096},
    "R4": {"backend": "lmstudio", "model": "qwen/qwen3-8b", "think": True,
           "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20}, "max_tokens": 12288},
    "R5": {"backend": "claude_cli", "model": "sonnet"},
    "R6": {"backend": "openai", "model": "gpt-5-nano", "effort": "minimal"},  # stage 6.3
}
ISO_DIR = Path(tempfile.gettempdir()) / "rule_tax_claude_iso"  # empty dir: no CLAUDE.md, no project memory


class UsageLimit(Exception):
    """Subscription usage limit reached: wait and retry without consuming an attempt."""


def call_claude(cfg: dict, messages: list[dict]) -> dict:
    ISO_DIR.mkdir(exist_ok=True)
    t0 = time.perf_counter()
    # Windows installs `claude` as a .cmd wrapper: pass multi-line text via a file and stdin, never as arguments
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8",
                                     dir=tempfile.gettempdir()) as f:
        f.write(messages[0]["content"])
        sp_file = f.name
    cmd = [shutil.which("claude") or "claude", "-p", "--system-prompt-file", sp_file,
           "--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
           "--model", cfg["model"], "--output-format", "json"]
    try:
        pr = subprocess.run(cmd, cwd=ISO_DIR, input=messages[1]["content"], capture_output=True, text=True,
                            encoding="utf-8", timeout=900)
    finally:
        os.unlink(sp_file)
    try:
        d = json.loads(pr.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"claude cli: {pr.stdout[-300:]} {pr.stderr[-300:]}") from e
    if d.get("is_error"):
        msg = str(d.get("result", ""))
        if "limit" in msg.lower():
            raise UsageLimit(msg[:200])
        raise RuntimeError(f"claude cli error: {msg[:300]}")
    u = d.get("usage") or {}
    return {"text": d.get("result") or "", "reasoning_tokens": (u.get("output_tokens_details") or {}).get("thinking_tokens", 0),
            "answer_tokens": u.get("output_tokens"),
            "prompt_tokens": (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0),
            "finish_reason": d.get("stop_reason") or d.get("subtype"), "model_version": ",".join((d.get("modelUsage") or {}).keys()),
            "notional_cost_usd": d.get("total_cost_usd"), "elapsed_sec": round(time.perf_counter() - t0, 2)}
SEED = 42
_lock = threading.Lock()


def call(client: OpenAI, cfg: dict, messages: list[dict]) -> dict:
    if cfg["backend"] == "claude_cli":
        return call_claude(cfg, messages)
    t0 = time.perf_counter()
    if cfg["backend"] == "openai":
        r = client.chat.completions.create(
            model=cfg["model"], messages=messages,
            reasoning_effort=cfg["effort"], max_completion_tokens=8000, seed=SEED)
        u = r.usage.model_dump()
        rt = (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        return {"text": r.choices[0].message.content or "", "reasoning_tokens": rt,
                "answer_tokens": u["completion_tokens"] - rt, "prompt_tokens": u["prompt_tokens"],
                "finish_reason": r.choices[0].finish_reason, "model_version": r.model,
                "elapsed_sec": round(time.perf_counter() - t0, 2)}
    s = cfg["sampling"]
    r = client.chat.completions.create(
        model=cfg["model"],
        messages=messages[:-1] + [{"role": "user", "content": messages[-1]["content"] + ("" if cfg["think"] else " /no_think")}],
        temperature=s["temperature"], top_p=s["top_p"], max_tokens=cfg["max_tokens"], seed=SEED,
        extra_body={"top_k": s["top_k"]})
    msg = r.choices[0].message
    reasoning = getattr(msg, "reasoning_content", None) or (msg.model_extra or {}).get("reasoning_content") or ""
    u = r.usage.model_dump()
    rt = (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    return {"text": msg.content or "", "reasoning": reasoning, "reasoning_tokens": rt,
            "answer_tokens": u["completion_tokens"] - rt, "prompt_tokens": u["prompt_tokens"],
            "finish_reason": r.choices[0].finish_reason, "model_version": r.model,
            "elapsed_sec": round(time.perf_counter() - t0, 2)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regime", required=True, choices=list(REGIMES))
    ap.add_argument("--blocks", default="A,B,C,D,E")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--base-url", default="http://localhost:1234/v1")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--id-filter", default=None, help="keep only trials whose id contains this substring (e.g. |k25|)")
    ap.add_argument("--only-rules", default=None, help="comma list: keep only trials whose rule list is exactly one of these single rules")
    a = ap.parse_args()
    cfg = REGIMES[a.regime]
    load_env()
    if cfg["backend"] == "openai":
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"], base_url="https://api.openai.com/v1", timeout=600)
        workers = a.workers or 8
    elif cfg["backend"] == "claude_cli":
        client = None
        workers = a.workers or 3
    else:
        client = OpenAI(base_url=a.base_url, api_key="lm-studio", timeout=3600)
        workers = a.workers or 1
    tasks = {t["task_id"]: t for t in load_tasks()}
    blocks = set(a.blocks.split(","))
    trials = [t for t in all_trials() if t["block"] in blocks and in_regime(t, a.regime)]
    if a.id_filter:
        trials = [t for t in trials if a.id_filter in t["trial_id"]]
    if a.only_rules:
        keep = set(a.only_rules.split(","))
        trials = [t for t in trials if len(t["rules"]) == 1 and t["rules"][0] in keep]
    out = RESULTS / f"raw_{a.regime}.jsonl"
    done = {r["trial_id"] for r in read_jsonl(out) if not r.get("error")}
    todo = [t for t in trials if t["trial_id"] not in done][: a.limit]
    print(f"{a.regime}: {len(trials)} trials in blocks {sorted(blocks)}, {len(done)} done, {len(todo)} to run", flush=True)
    counter = {"n": 0}

    # stage 5 (block RV): second-round trials continue a stored first-round conversation of the same regime
    by_id = {t["trial_id"]: t for t in all_trials()}
    first = ({r["trial_id"]: r.get("text", "") for r in read_jsonl(out) if not r.get("error")}
             if any("followup" in t for t in todo) else {})

    def run(tr):
        if "followup" in tr:
            base = by_id[tr["followup"]["base"]]
            messages = build_messages(base, tasks[base["task_id"]]) + [
                {"role": "assistant", "content": first[base["trial_id"]]},
                {"role": "user", "content": tr["followup"]["message"]}]
        else:
            messages = build_messages(tr, tasks[tr["task_id"]])
        attempt = 0
        while attempt < 4:
            try:
                rec = call(client, cfg, messages)
                break
            except UsageLimit as e:
                print(f"  usage limit ({e}); waiting 20 min", flush=True)
                time.sleep(1200)
                continue
            except Exception as e:  # noqa: BLE001
                attempt += 1
                print(f"  retry {tr['trial_id']} {attempt}: {e!r}"[:220], flush=True)
                time.sleep(10 * attempt)
        else:
            with _lock:
                append_jsonl(out, {"trial_id": tr["trial_id"], "regime": a.regime, "error": True})
            return
        with _lock:
            append_jsonl(out, {"trial_id": tr["trial_id"], "regime": a.regime, **cfg_public(cfg), **rec})
            counter["n"] += 1
            if counter["n"] % 25 == 0 or counter["n"] == len(todo):
                print(f"  {a.regime} {counter['n']}/{len(todo)}  last: {tr['trial_id']} out={rec['answer_tokens']} "
                      f"reason={rec['reasoning_tokens']} {rec['elapsed_sec']}s", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(run, todo))
    print(f"{a.regime} DONE", flush=True)


def cfg_public(cfg: dict) -> dict:
    return {"cfg": json.loads(json.dumps(cfg))}


if __name__ == "__main__":
    main()
