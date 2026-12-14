"""Shared paths and helpers for the rule-tax study."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RESULTS = ROOT / "results"
TASKS_PKL = DATA / "tasks.pkl"
TRIALS_JSONL = DATA / "trials.jsonl"

SEED = 42


def load_env() -> None:
    """Read KEY=VALUE lines from .env in the repo root or its parent (never committed)."""
    for p in (ROOT / ".env", ROOT.parent / ".env"):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def read_jsonl(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass  # a line cut by an interrupted run
    return out


def append_jsonl(path: Path, rec: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


_FENCE = re.compile(r"```(?:python|py|Python)?[ \t]*\n(.*?)```", re.S)


def extract_code(text: str) -> tuple[str, str]:
    """Return (code, how). Prefer the longest fenced block; fall back to the raw text."""
    text = text or ""
    blocks = _FENCE.findall(text)
    if blocks:
        return max(blocks, key=len).strip("\n") + "\n", "fenced"
    # unterminated fence (e.g. output cut by the token limit)
    m = re.search(r"```(?:python|py)?[ \t]*\n(.*)", text, re.S)
    if m:
        return m.group(1).strip("\n") + "\n", "unterminated"
    return text.strip("\n") + "\n", "raw"


FOLLOWUP_JSONL = DATA / "trials_followup.jsonl"


def all_trials() -> list[dict]:
    """Main design (data/trials.jsonl) + follow-up experiment (data/trials_followup.jsonl)."""
    return read_jsonl(TRIALS_JSONL) + read_jsonl(FOLLOWUP_JSONL)


TASKS_HE_PKL = DATA / "tasks_he.pkl"  # stage 6.2: HumanEval+ tasks (block LE)
# The repository ships the 248 MB pickle xz-compressed (GitHub's file limit is 100 MB); same bytes once decompressed.
TASKS_HE_XZ = DATA / "tasks_he.pkl.xz"


def tasks_he_bytes() -> bytes | None:
    """Raw bytes of the HumanEval+ task pickle, from data/tasks_he.pkl or its .xz copy; None if neither exists."""
    if TASKS_HE_PKL.exists():
        return TASKS_HE_PKL.read_bytes()
    if TASKS_HE_XZ.exists():
        import lzma
        return lzma.decompress(TASKS_HE_XZ.read_bytes())
    return None


def load_tasks() -> list[dict]:
    """MBPP+ tasks (data/tasks.pkl) plus, when present, the HumanEval+ tasks of stage 6.2."""
    import pickle
    out = pickle.loads(TASKS_PKL.read_bytes())
    he = tasks_he_bytes()
    if he is not None:
        out += pickle.loads(he)
    return out
