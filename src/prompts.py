"""Prompt construction. Only the rule block (its content and where it is placed) differs between conditions.

Channels (where the rule file goes; real tools differ, see docs/research_design.md):
  system  rules appended to the system message                 (Cursor-style; default, blocks A-F, H)
  user    rules prepended to the first user message            (Claude Code-style; block G)
"""

from __future__ import annotations

from rules import IRR, RULE

BASE = "You are a coding assistant working in a Python repository."
HEADER = {
    "en": "Follow the project rules below in every file you write.\n\n# Project rules (AGENTS.md)\n",
    "zh": "你寫的每個檔案都必須遵守以下專案規則。\n\n# 專案規則（AGENTS.md）\n",
}
USER = ("Write a Python module that solves the following task.\n\n{text}\n\n"
        "The required function name is `{entry}`. Reply with the complete module in a single ```python code block.")


def rule_text(rid: str, lang: str) -> str:
    return IRR[rid] if rid.startswith("X") else RULE[rid][lang]


def rule_block(rules: list[str], lang: str, extra: list[str] | None = None, variant: dict | None = None) -> str:
    """`extra`: free-text lines appended after the rules (stage 4 intervention notes; absent elsewhere).
    `variant`: {rule_id: alternative wording} (stage 5 rewording; absent elsewhere)."""
    variant = variant or {}
    lines = [f"- {variant.get(r) or rule_text(r, lang)}" for r in rules] + [f"- {x}" for x in (extra or [])]
    return HEADER[lang] + "\n" + "\n".join(lines)


def system_prompt(rules: list[str], lang: str, extra: list[str] | None = None, variant: dict | None = None) -> str:
    """System message for the default `system` channel (kept for backward compatibility)."""
    return BASE if not rules else f"{BASE} {rule_block(rules, lang, extra, variant)}"


def user_prompt(task: dict) -> str:
    return USER.format(text=task["text"], entry=task["entry_point"])


def build_messages(trial: dict, task: dict) -> list[dict]:
    rules, lang, channel = trial["rules"], trial["lang"], trial.get("channel", "system")
    if channel == "system" or not rules:
        return [{"role": "system", "content": system_prompt(rules, lang, trial.get("extra"), trial.get("variant"))},
                {"role": "user", "content": user_prompt(task)}]
    if channel == "user":
        return [{"role": "system", "content": BASE},
                {"role": "user", "content": rule_block(rules, lang) + "\n\n---\n\n" + user_prompt(task)}]
    raise ValueError(channel)
