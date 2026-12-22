"""Lightweight (<1 ms) prompt classifier and contextual bandit helpers for Raspberry Pi 5."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Literal

PromptCategory = Literal["vision", "json_task", "voice_fast", "coding_reasoning", "general"]

_REASONING_RE = re.compile(
    r"(```|\btraceback\b|\bexception\b|\bdef\s+\w+\(|\bclass\s+\w+|\bselect\s+.+\s+from\b|"
    r"\b(?:analyz|explain|debug|refactor|compar|architect|implement|optimi[sz]|algorithm|"
    r"python|javascript|typescript|yaml|docker|sql|regex|script|"
    r"analiz|explic|depur|compar|diseñ|arquitect|implement|optimiz|algoritm|código|codigo|"
    r"paso a paso|razona|step by step)\w*)",
    re.IGNORECASE,
)

_JSON_INTENT_RE = re.compile(
    r"\b(?:json\s+only|only\s+json|return\s+json|valid\s+json|solo\s+json|en\s+formato\s+json|formato\s+json)\b",
    re.IGNORECASE,
)

_TARGET_LATENCY_MS: dict[str, float] = {
    "voice_fast": 1200.0,
    "json_task": 2000.0,
    "general": 3000.0,
    "vision": 6000.0,
    "coding_reasoning": 7000.0,
}


@dataclass(slots=True)
class PromptClassification:
    category: PromptCategory
    needs_vision: bool = False
    needs_json: bool = False
    prefers_fast: bool = False
    prefers_smart: bool = False
    reason: str = ""


def extract_latest_user_text(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages or []):
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = [str(p.get("text", "")) for p in content if isinstance(p, dict) and p.get("type") == "text"]
            return " ".join(parts).strip()
    return ""


def _messages_have_images(messages: list[dict[str, Any]]) -> bool:
    for msg in messages or []:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in ("image_url", "image"):
                    return True
    return False


def classify_prompt(
    messages: list[dict[str, Any]],
    *,
    has_tools: bool = False,
    wants_json: bool = False,
) -> PromptClassification:
    """Classify an incoming chat request in pure Python (<1 ms) without extra LLM calls."""
    if _messages_have_images(messages):
        return PromptClassification(category="vision", needs_vision=True, reason="image_attachment")

    latest = extract_latest_user_text(messages)
    total_chars = sum(
        len(m["content"]) if isinstance(m.get("content"), str) else len(str(m.get("content", "")))
        for m in (messages or [])
    )

    if wants_json or (latest and _JSON_INTENT_RE.search(latest)):
        return PromptClassification(category="json_task", needs_json=True, prefers_fast=True, reason="json_schema")

    if latest and (_REASONING_RE.search(latest) or total_chars > 700):
        return PromptClassification(category="coding_reasoning", prefers_smart=True, reason="complex_or_code")

    if has_tools or (latest and len(latest) <= 180):
        return PromptClassification(category="voice_fast", prefers_fast=True, reason="tools_or_short_utterance")

    return PromptClassification(category="general", reason="default")


def compute_bandit_reward(
    category: str,
    ok: bool,
    latency_ms: float,
    context_window: int = 0,
) -> float:
    """Bounded 0..1 reward balancing reliability, category target speed, and context fit."""
    if not ok:
        return 0.0
    target = _TARGET_LATENCY_MS.get(category, 3000.0)
    speed_score = max(0.0, min(1.0, target / max(latency_ms, 200.0)))
    ctx_bonus = 0.1 if (category == "coding_reasoning" and context_window >= 64000) else 0.0
    return round(min(1.0, 0.60 + 0.35 * speed_score + ctx_bonus), 4)


def ucb_score(
    pulls: int,
    reward_sum: float,
    total_category_pulls: int,
    exploration: float = 0.12,
) -> float:
    """Upper Confidence Bound (UCB1) score with optimistic neutral prior for unseen models."""
    if pulls <= 0:
        return 0.62
    mean = reward_sum / pulls
    bonus = exploration * math.sqrt(math.log(max(total_category_pulls, 1) + 1.0) / pulls)
    return round(mean + bonus, 4)
