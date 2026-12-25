"""Smart routing engine with pool resolution, failover, and OpenAI/Anthropic upstream adapters."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator

import httpx

from .catalog_service import CatalogService
from .crypto import KeyVault
from .db import Database
from .health import HealthChecker, is_quota_or_payment_error
from .prompt_classifier import (
    classify_prompt,
    compute_bandit_reward,
    extract_latest_user_text,
    ucb_score,
)
from .web_search import WebSearchService, format_grounding_block, should_trigger_web_search

logger = logging.getLogger(__name__)

# Reliability tie-breaker for untested/equal free providers (keeps tight-quota/trial providers lower)
_PROVIDER_PRIORITY: dict[str, int] = {
    "agnes": 0,
    "google_ai_studio": 0,
    "groq": 1,
    "cerebras": 2,
    "mistral": 4,
    "nvidia_nim": 4,
    "abliteration": 4,
    "openrouter": 5,
    "github_models": 6,
    "sambanova": 7,
    "cloudflare_ai": 9,
    "chutes": 10,
    "cohere": 12,
    "huggingface": 15,
    "ollama": 16,
    "litellm": 17,
    "custom": 20,
}


def _diversify_candidates(candidates: list[Candidate]) -> list[Candidate]:
    """Interleave candidates round-robin by provider so failover always tries distinct providers first."""
    if len(candidates) <= 1:
        return candidates
    buckets: dict[str, list[Candidate]] = {}
    order: list[str] = []
    for cand in candidates:
        if cand.provider_id not in buckets:
            buckets[cand.provider_id] = []
            order.append(cand.provider_id)
        buckets[cand.provider_id].append(cand)

    result: list[Candidate] = []
    round_idx = 0
    while True:
        added = False
        for pid in order:
            bucket = buckets[pid]
            if round_idx < len(bucket):
                result.append(bucket[round_idx])
                added = True
        if not added:
            break
        round_idx += 1
    return result


def compute_feasibility_score(
    model_row: dict[str, Any],
    key_row: dict[str, Any] | None = None,
) -> float:
    """Compute a 0..100 feasibility score from health, success rate, free tier, provider reliability, and speed."""
    health = str(model_row.get("health_status") or "unknown")
    ok_count = int(model_row.get("ok_count") or 0)
    err_count = int(model_row.get("err_count") or 0)
    is_free = bool(model_row.get("is_free"))
    pid = str(model_row.get("provider_id") or "")
    model_lat = float(model_row.get("avg_latency_ms") or 0.0)
    key_lat = float((key_row or {}).get("latency_ema_ms") or 0.0)
    latency = model_lat if model_lat > 0 else key_lat

    score = 0.0
    # 1. Verification / health status (small bonus for verified so untested flagship providers aren't locked out)
    if health == "verified":
        score += 22.0
    elif health == "unknown":
        score += 18.0
    elif health == "degraded":
        score -= 15.0
    elif health == "quarantined":
        return 0.0

    # Context-capacity tie-breaker (favors large-context flagship models over tiny models)
    ctx = int(model_row.get("context_window") or 0)
    if ctx >= 256000:
        score += 4.0
    elif ctx >= 128000:
        score += 2.0

    # 2. Real observed success rate (max 25)
    total = ok_count + err_count
    if total > 0:
        score += 25.0 * (ok_count / total)
    else:
        score += 12.5

    # 3. Free tier bonus (max 15)
    if is_free:
        score += 15.0

    # 4. Provider reliability tier bonus (max 15)
    prio = _PROVIDER_PRIORITY.get(pid, 18)
    score += max(0.0, 15.0 - min(15.0, prio * 0.75))

    # 5. Speed bonus from observed latency (max 15)
    if latency > 0:
        if latency <= 800:
            score += 15.0
        elif latency <= 1500:
            score += 12.0
        elif latency <= 3000:
            score += 8.0
        elif latency <= 6000:
            score += 4.0
    else:
        score += 6.0

    return round(max(0.0, min(100.0, score)), 1)


@dataclass(slots=True)
class Candidate:
    key_id: int
    provider_id: str
    model_id: str
    base_url: str
    protocol: str
    encrypted_key: str
    key_label: str
    latency_ema_ms: float
    error_count: int
    context_window: int
    is_free: bool
    status: str
    health_status: str = "unknown"
    ok_count: int = 0
    err_count: int = 0
    model_latency_ms: float = 0.0
    feasibility_score: float = 50.0
    bandit_score: float = 0.62


@dataclass(slots=True)
class RouteResult:
    payload: dict[str, Any]
    provider_id: str
    model_id: str
    key_id: int
    key_label: str
    latency_ms: float
    attempts: int
    status_code: int = 200
    category: str = "general"
    web_search_used: bool = False
    web_sources: list[dict[str, str]] | None = None


class RoutingError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502, attempts: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.attempts = attempts


def messages_have_images(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in ("image_url", "image"):
                    return True
    return False


def openai_to_anthropic_request(body: dict[str, Any], model_id: str) -> dict[str, Any]:
    """Translate OpenAI /v1/chat/completions payload to Anthropic /v1/messages payload."""
    system_parts: list[str] = []
    messages_out: list[dict[str, Any]] = []

    for msg in body.get("messages", []):
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if role == "system":
            if isinstance(content, str):
                system_parts.append(content)
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        system_parts.append(str(part.get("text", "")))
            continue

        if role == "tool":
            messages_out.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": msg.get("tool_call_id", "tool_call"),
                            "content": content if isinstance(content, str) else json.dumps(content),
                        }
                    ],
                }
            )
            continue

        if role == "assistant" and msg.get("tool_calls"):
            blocks: list[dict[str, Any]] = []
            if isinstance(content, str) and content:
                blocks.append({"type": "text", "text": content})
            for tc in msg["tool_calls"]:
                fn = tc.get("function", {})
                raw_args = fn.get("arguments", "{}")
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed_args = {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": tc.get("id", f"toolu_{secrets.token_hex(4)}"),
                        "name": fn.get("name", ""),
                        "input": parsed_args if isinstance(parsed_args, dict) else {},
                    }
                )
            messages_out.append({"role": "assistant", "content": blocks})
            continue

        if isinstance(content, list):
            blocks = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    blocks.append({"type": "text", "text": str(part.get("text", ""))})
                elif part.get("type") == "image_url":
                    url = str((part.get("image_url") or {}).get("url", ""))
                    if url.startswith("data:") and ";base64," in url:
                        header, b64 = url.split(";base64,", 1)
                        media_type = header[5:] or "image/jpeg"
                        blocks.append(
                            {
                                "type": "image",
                                "source": {"type": "base64", "media_type": media_type, "data": b64},
                            }
                        )
            messages_out.append({"role": "assistant" if role == "assistant" else "user", "content": blocks})
        else:
            messages_out.append({"role": "assistant" if role == "assistant" else "user", "content": str(content or "")})

    out: dict[str, Any] = {
        "model": model_id,
        "max_tokens": int(body.get("max_tokens") or body.get("max_completion_tokens") or 1024),
        "messages": messages_out,
    }
    if system_parts:
        out["system"] = "\n\n".join(p for p in system_parts if p)
    if body.get("temperature") is not None:
        out["temperature"] = float(body["temperature"])
    if body.get("stream"):
        out["stream"] = True

    if body.get("tools"):
        tools_out = []
        for tool in body["tools"]:
            if not isinstance(tool, dict):
                continue
            fn = tool.get("function", tool)
            tools_out.append(
                {
                    "name": fn.get("name", ""),
                    "description": fn.get("description", ""),
                    "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
                }
            )
        if tools_out:
            out["tools"] = tools_out
    return out


def anthropic_to_openai_response(data: dict[str, Any], model_id: str) -> dict[str, Any]:
    """Translate Anthropic /v1/messages JSON response to OpenAI chat completion format."""
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for block in data.get("content", []):
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            text_parts.append(str(block.get("text", "")))
        elif block.get("type") == "tool_use":
            tool_calls.append(
                {
                    "id": block.get("id", f"call_{secrets.token_hex(4)}"),
                    "type": "function",
                    "function": {
                        "name": block.get("name", ""),
                        "arguments": json.dumps(block.get("input", {})),
                    },
                }
            )

    message: dict[str, Any] = {
        "role": "assistant",
        "content": "\n".join(text_parts) if text_parts else None,
    }
    if tool_calls:
        message["tool_calls"] = tool_calls

    stop_map = {"end_turn": "stop", "max_tokens": "length", "tool_use": "tool_calls"}
    usage = data.get("usage", {}) if isinstance(data.get("usage"), dict) else {}
    prompt_tokens = int(usage.get("input_tokens") or 0)
    completion_tokens = int(usage.get("output_tokens") or 0)

    return {
        "id": data.get("id", f"chatcmpl-{secrets.token_hex(8)}"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model_id,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": stop_map.get(str(data.get("stop_reason", "")), "stop"),
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def anthropic_request_to_openai(body: dict[str, Any]) -> dict[str, Any]:
    """Translate incoming Anthropic /v1/messages request into OpenAI chat completions format."""
    messages: list[dict[str, Any]] = []
    system_val = body.get("system")
    if isinstance(system_val, str) and system_val:
        messages.append({"role": "system", "content": system_val})
    elif isinstance(system_val, list):
        sys_text = "\n".join(str(b.get("text", "")) for b in system_val if isinstance(b, dict) and b.get("type") == "text")
        if sys_text:
            messages.append({"role": "system", "content": sys_text})

    for msg in body.get("messages", []):
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if isinstance(content, str):
            messages.append({"role": role, "content": content})
        elif isinstance(content, list):
            parts: list[dict[str, Any]] = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    parts.append({"type": "text", "text": str(block.get("text", ""))})
                elif btype == "image" and isinstance(block.get("source"), dict):
                    src = block["source"]
                    if src.get("type") == "base64":
                        mt = src.get("media_type", "image/jpeg")
                        parts.append({"type": "image_url", "image_url": {"url": f"data:{mt};base64,{src.get('data', '')}"}})
            messages.append({"role": role, "content": parts if len(parts) > 1 or any(p["type"] == "image_url" for p in parts) else (parts[0]["text"] if parts else "")})

    out: dict[str, Any] = {
        "model": body.get("model", "auto"),
        "messages": messages,
        "max_tokens": int(body.get("max_tokens") or 1024),
        "stream": bool(body.get("stream", False)),
    }
    if body.get("temperature") is not None:
        out["temperature"] = float(body["temperature"])
    if body.get("tools"):
        out["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.get("name", ""),
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema", {"type": "object", "properties": {}}),
                },
            }
            for t in body["tools"]
            if isinstance(t, dict)
        ]
    return out


def openai_response_to_anthropic(data: dict[str, Any]) -> dict[str, Any]:
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    blocks: list[dict[str, Any]] = []
    if msg.get("content"):
        blocks.append({"type": "text", "text": str(msg["content"])})
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments", "{}")) if isinstance(fn.get("arguments"), str) else fn.get("arguments", {})
        except json.JSONDecodeError:
            args = {}
        blocks.append({"type": "tool_use", "id": tc.get("id", f"toolu_{secrets.token_hex(4)}"), "name": fn.get("name", ""), "input": args})
    if not blocks:
        blocks.append({"type": "text", "text": ""})

    finish = choice.get("finish_reason", "stop")
    stop_reason = {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use"}.get(str(finish), "end_turn")
    usage = data.get("usage") or {}
    return {
        "id": f"msg_{secrets.token_hex(8)}",
        "type": "message",
        "role": "assistant",
        "model": data.get("model", "auto"),
        "content": blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
        },
    }


class RouterEngine:
    """Resolves pools/assistants/models to ranked candidates and executes failover."""

    def __init__(
        self,
        db: Database,
        vault: KeyVault,
        catalog: CatalogService,
        health: HealthChecker,
        *,
        web_search: WebSearchService | None = None,
        max_failover_attempts: int = 10,
    ) -> None:
        self.db = db
        self.vault = vault
        self.catalog = catalog
        self.health = health
        self.web_search = web_search
        self.max_failover_attempts = max_failover_attempts
        self._rr_counter = 0

    def record_bandit_outcome(
        self,
        provider_id: str,
        model_id: str,
        category: str,
        ok: bool,
        latency_ms: float,
        context_window: int = 0,
    ) -> None:
        if not category:
            category = "general"
        reward = compute_bandit_reward(category, ok, latency_ms, context_window)
        now = time.time()
        existing = self.db.fetch_one(
            "SELECT pulls, reward_sum, ok_count, err_count, latency_ema_ms FROM model_bandit_stats WHERE provider_id = ? AND model_id = ? AND category = ?",
            (provider_id, model_id, category),
        )
        if existing:
            pulls = int(existing["pulls"]) + 1
            reward_sum = float(existing["reward_sum"]) + reward
            ok_c = int(existing["ok_count"]) + (1 if ok else 0)
            err_c = int(existing["err_count"]) + (0 if ok else 1)
            prev_lat = float(existing["latency_ema_ms"] or 0.0)
            lat_ema = latency_ms if (ok and prev_lat <= 0) else ((0.3 * latency_ms + 0.7 * prev_lat) if ok else prev_lat)
            self.db.execute(
                """
                UPDATE model_bandit_stats
                SET pulls = ?, reward_sum = ?, ok_count = ?, err_count = ?, latency_ema_ms = ?, updated_at = ?
                WHERE provider_id = ? AND model_id = ? AND category = ?
                """,
                (pulls, round(reward_sum, 4), ok_c, err_c, round(lat_ema, 2), now, provider_id, model_id, category),
            )
        else:
            self.db.execute(
                """
                INSERT INTO model_bandit_stats (
                    provider_id, model_id, category, pulls, reward_sum, ok_count, err_count, latency_ema_ms, updated_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                (provider_id, model_id, category, round(reward, 4), 1 if ok else 0, 0 if ok else 1, round(latency_ms if ok else 0.0, 2), now),
            )

    def _bandit_scores_for_category(self, category: str) -> dict[tuple[str, str], float]:
        if not category:
            return {}
        rows = self.db.fetch_all(
            "SELECT provider_id, model_id, pulls, reward_sum FROM model_bandit_stats WHERE category = ?",
            (category,),
        )
        total_pulls = sum(int(r["pulls"]) for r in rows)
        return {
            (str(r["provider_id"]), str(r["model_id"])): ucb_score(
                int(r["pulls"]),
                float(r["reward_sum"]),
                total_pulls,
            )
            for r in rows
        }

    def _log_request(
        self,
        *,
        request_id: str,
        requested_model: str,
        provider_id: str,
        model_id: str,
        key_id: int | None,
        status_code: int,
        latency_ms: float,
        tokens_in: int,
        tokens_out: int,
        error_message: str,
        attempts: int,
        prompt_category: str = "",
        web_search_used: bool = False,
    ) -> None:
        self.db.execute(
            """
            INSERT INTO request_logs (
                request_id, created_at, requested_model, resolved_provider, resolved_model,
                key_id, status_code, latency_ms, tokens_in, tokens_out, error_message, failover_attempts,
                prompt_category, web_search_used
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                time.time(),
                requested_model,
                provider_id,
                model_id,
                key_id,
                status_code,
                round(latency_ms, 2),
                max(0, tokens_in),
                max(0, tokens_out),
                (error_message or "")[:400],
                attempts,
                prompt_category,
                1 if web_search_used else 0,
            ),
        )

    def record_model_success(self, provider_id: str, model_id: str, latency_ms: float) -> None:
        now = time.time()
        row = self.db.fetch_one(
            "SELECT avg_latency_ms FROM models WHERE provider_id = ? AND model_id = ?",
            (provider_id, model_id),
        )
        if not row:
            return
        prev = float(row.get("avg_latency_ms") or 0.0)
        ema = latency_ms if prev <= 0 else (0.3 * latency_ms + 0.7 * prev)
        self.db.execute(
            """
            UPDATE models
            SET health_status = 'verified',
                ok_count = ok_count + 1,
                avg_latency_ms = ?,
                last_error = '',
                quarantined_until = 0,
                updated_at = ?
            WHERE provider_id = ? AND model_id = ?
            """,
            (round(ema, 2), now, provider_id, model_id),
        )

    def record_model_failure(self, provider_id: str, model_id: str, status_code: int, error_message: str) -> None:
        now = time.time()
        row = self.db.fetch_one(
            "SELECT err_count FROM models WHERE provider_id = ? AND model_id = ?",
            (provider_id, model_id),
        )
        if not row:
            return
        new_err = int(row.get("err_count") or 0) + 1
        short_err = f"HTTP {status_code}: {(error_message or '')[:240]}" if status_code else (error_message or "")[:240]
        if status_code in (404, 410):
            # Deprecated / gone model — quarantine for 24h immediately
            new_status = "quarantined"
            quarantine_until = now + 86400.0
        else:
            # 400 / 422 incompatibility — degrade first, quarantine 30m after 2 hits
            new_status = "quarantined" if new_err >= 2 else "degraded"
            quarantine_until = (now + 1800.0) if new_err >= 2 else 0.0

        self.db.execute(
            """
            UPDATE models
            SET health_status = ?,
                err_count = ?,
                last_error = ?,
                quarantined_until = ?,
                updated_at = ?
            WHERE provider_id = ? AND model_id = ?
            """,
            (new_status, new_err, short_err, quarantine_until, now, provider_id, model_id),
        )

    def resolve_assistant(self, requested_model: str) -> tuple[str, dict[str, Any] | None]:
        if requested_model.startswith("assistant:"):
            slug = requested_model.split(":", 1)[1].strip()
            row = self.db.fetch_one("SELECT * FROM assistants WHERE slug = ? AND enabled = 1", (slug,))
            if row:
                return str(row["model_target"]), row
        return requested_model, None

    def get_candidates(
        self,
        requested_model: str,
        *,
        needs_vision: bool = False,
        needs_tools: bool = False,
        needs_json: bool = False,
        category: str = "",
        strategy_override: str = "",
    ) -> list[Candidate]:
        now = time.time()
        target = (requested_model or "auto").strip()
        keys_rows = self.db.fetch_all(
            """
            SELECT * FROM api_keys
            WHERE enabled = 1
              AND status IN ('healthy', 'pending', 'cooldown')
              AND (status != 'cooldown' OR cooldown_until <= ?)
            """,
            (now,),
        )
        if not keys_rows:
            return []

        keys_by_provider: dict[str, list[dict[str, Any]]] = {}
        for k in keys_rows:
            keys_by_provider.setdefault(k["provider_id"], []).append(k)

        pool: dict[str, Any] | None = None
        explicit_provider = ""
        explicit_model = ""

        if target == "auto" or target.startswith("auto:"):
            pool = self.db.fetch_one("SELECT * FROM pools WHERE slug = ? AND enabled = 1", (target,))
            if not pool:
                pool = self.db.fetch_one("SELECT * FROM pools WHERE slug = 'auto'")
        elif "/" in target:
            maybe_prov, rest = target.split("/", 1)
            resolved_prov = self.catalog.resolve_provider_id(maybe_prov)
            if resolved_prov:
                explicit_provider = resolved_prov
                explicit_model = rest
            else:
                explicit_model = target
        else:
            explicit_model = target

        candidates: list[Candidate] = []

        if explicit_provider and explicit_model:
            prov_info = self.catalog.get_provider(explicit_provider) or {}
            for k in keys_by_provider.get(explicit_provider, []):
                candidates.append(
                    Candidate(
                        key_id=int(k["id"]),
                        provider_id=explicit_provider,
                        model_id=explicit_model,
                        base_url=self.catalog.get_effective_base_url(explicit_provider, k.get("base_url", "")),
                        protocol=str(prov_info.get("protocol", "openai")),
                        encrypted_key=k.get("encrypted_key", ""),
                        key_label=k.get("label", "") or k.get("key_masked", ""),
                        latency_ema_ms=float(k.get("latency_ema_ms") or 0.0),
                        error_count=int(k.get("error_count") or 0),
                        context_window=0,
                        is_free=prov_info.get("tier") in ("free_permanent", "free_trial", "local"),
                        status=str(k["status"]),
                    )
                )
            return self._sort_candidates(candidates, "balanced", [])

        model_rows = self.db.fetch_all(
            "SELECT * FROM models WHERE enabled = 1 AND (quarantined_until IS NULL OR quarantined_until <= ?)",
            (now,),
        )
        if explicit_model and not pool:
            matching = [m for m in model_rows if m["model_id"] == explicit_model]
            for m in matching:
                pid = m["provider_id"]
                prov_info = self.catalog.get_provider(pid) or {}
                for k in keys_by_provider.get(pid, []):
                    candidates.append(
                        Candidate(
                            key_id=int(k["id"]),
                            provider_id=pid,
                            model_id=m["model_id"],
                            base_url=self.catalog.get_effective_base_url(pid, k.get("base_url", "")),
                            protocol=str(prov_info.get("protocol", "openai")),
                            encrypted_key=k.get("encrypted_key", ""),
                            key_label=k.get("label", "") or k.get("key_masked", ""),
                            latency_ema_ms=float(k.get("latency_ema_ms") or 0.0),
                            error_count=int(k.get("error_count") or 0),
                            context_window=int(m.get("context_window") or 0),
                            is_free=bool(m.get("is_free")),
                            status=str(k["status"]),
                            health_status=str(m.get("health_status") or "unknown"),
                            ok_count=int(m.get("ok_count") or 0),
                            err_count=int(m.get("err_count") or 0),
                            model_latency_ms=float(m.get("avg_latency_ms") or 0.0),
                            feasibility_score=compute_feasibility_score(m, k),
                        )
                    )
            return self._sort_candidates(candidates, "balanced", [])

        # Pool resolution
        req_vision = bool(needs_vision or (pool and pool.get("require_vision")))
        req_tools = bool(needs_tools or (pool and pool.get("require_tools")))
        req_json = bool(needs_json or (pool and pool.get("require_json")))
        free_only = bool(pool and pool.get("free_only"))
        min_context = int((pool or {}).get("min_context_tokens") or 0)
        max_latency = int((pool or {}).get("max_latency_ms") or 0)
        only_verified = bool(pool and pool.get("only_verified"))
        min_success = float((pool or {}).get("min_success_rate") or 0.0)
        strict_models = bool(pool and pool.get("strict_models"))
        smart_routing = bool(pool and pool.get("smart_prompt_routing"))
        strategy = strategy_override or str((pool or {}).get("strategy") or self.db.get_setting("routing_strategy", "balanced"))
        bandit_map = self._bandit_scores_for_category(category) if (category and (smart_routing or pool)) else {}
        allowed_providers = json.loads((pool or {}).get("allowed_providers_json") or "[]")
        excluded_providers = json.loads((pool or {}).get("excluded_providers_json") or "[]")
        preferred_models = json.loads((pool or {}).get("preferred_models_json") or "[]")
        preferred_set = set(preferred_models)

        def matches_preferred(pid: str, mid: str) -> bool:
            return mid in preferred_set or f"{pid}/{mid}" in preferred_set

        def build_from_models(m_list: list[dict[str, Any]]) -> list[Candidate]:
            out: list[Candidate] = []
            for m in m_list:
                pid = m["provider_id"]
                mid = m["model_id"]
                if allowed_providers and pid not in allowed_providers:
                    continue
                if excluded_providers and pid in excluded_providers:
                    continue
                if free_only and not m.get("is_free"):
                    continue
                if strict_models and preferred_models and not matches_preferred(pid, mid):
                    continue
                if min_context > 0 and int(m.get("context_window") or 0) < min_context:
                    continue
                m_health = str(m.get("health_status") or "unknown")
                if only_verified and m_health != "verified":
                    continue
                m_ok = int(m.get("ok_count") or 0)
                m_err = int(m.get("err_count") or 0)
                if min_success > 0 and (m_ok + m_err) > 0 and (m_ok / (m_ok + m_err)) < min_success:
                    continue
                m_lat = float(m.get("avg_latency_ms") or 0.0)
                if max_latency > 0 and m_lat > 0 and m_lat > max_latency:
                    continue
                prov_info = self.catalog.get_provider(pid) or {}
                for k in keys_by_provider.get(pid, []):
                    k_lat = float(k.get("latency_ema_ms") or 0.0)
                    effective_lat = m_lat if m_lat > 0 else k_lat
                    if max_latency > 0 and effective_lat > 0 and effective_lat > max_latency:
                        continue
                    base_url = self.catalog.get_effective_base_url(pid, k.get("base_url", ""))
                    if not base_url or "{account_id}" in base_url:
                        continue
                    out.append(
                        Candidate(
                            key_id=int(k["id"]),
                            provider_id=pid,
                            model_id=mid,
                            base_url=base_url,
                            protocol=str(prov_info.get("protocol", "openai")),
                            encrypted_key=k.get("encrypted_key", ""),
                            key_label=k.get("label", "") or k.get("key_masked", ""),
                            latency_ema_ms=k_lat,
                            error_count=int(k.get("error_count") or 0),
                            context_window=int(m.get("context_window") or 0),
                            is_free=bool(m.get("is_free")),
                            status=str(k["status"]),
                            health_status=m_health,
                            ok_count=m_ok,
                            err_count=m_err,
                            model_latency_ms=m_lat,
                            feasibility_score=compute_feasibility_score(m, k),
                            bandit_score=bandit_map.get((pid, mid), 0.90),
                        )
                    )
            return out

        strict_models_list = [
            m
            for m in model_rows
            if (not req_vision or m.get("supports_vision"))
            and (not req_tools or m.get("supports_tools"))
            and (not req_json or m.get("supports_json"))
        ]
        candidates = build_from_models(strict_models_list)

        # Relax JSON requirement if no strict model is configured yet (unless locked strict_models/only_verified)
        if not candidates and req_json and not strict_models and not only_verified:
            relaxed = [
                m for m in model_rows if (not req_vision or m.get("supports_vision")) and (not req_tools or m.get("supports_tools"))
            ]
            candidates = build_from_models(relaxed)

        if not candidates and not req_vision and not strict_models and not only_verified and min_context == 0:
            candidates = build_from_models(model_rows)

        return self._sort_candidates(candidates, strategy, preferred_models)

    def _sort_candidates(self, candidates: list[Candidate], strategy: str, preferred_models: list[str]) -> list[Candidate]:
        if not candidates:
            return []
        pref_rank: dict[str, int] = {}
        for idx, m in enumerate(preferred_models):
            pref_rank[m] = idx

        def p_rank(c: Candidate) -> int:
            full = f"{c.provider_id}/{c.model_id}"
            if full in pref_rank:
                return pref_rank[full]
            if c.model_id in pref_rank:
                return pref_rank[c.model_id]
            return 999

        def status_rank(s: str) -> int:
            return {"healthy": 0, "pending": 1, "cooldown": 2}.get(s, 3)

        def health_rank(h: str) -> int:
            # Never let a single early 'verified' probe on a lower-tier provider permanently lock out untested top providers
            return {"verified": 0, "unknown": 0, "degraded": 1, "quarantined": 2}.get(h, 1)

        def prov_rank(pid: str) -> int:
            return _PROVIDER_PRIORITY.get(pid, 18)

        def free_rank(is_free: bool) -> int:
            return 0 if is_free else 1

        def eff_lat(c: Candidate) -> float:
            if c.model_latency_ms > 0:
                return c.model_latency_ms
            if c.latency_ema_ms > 0:
                return c.latency_ema_ms
            return 1500.0

        if strategy == "round_robin":
            candidates.sort(key=lambda c: (p_rank(c), health_rank(c.health_status), free_rank(c.is_free), status_rank(c.status), prov_rank(c.provider_id), c.key_id))
            offset = self._rr_counter % len(candidates)
            self._rr_counter += 1
            return _diversify_candidates(candidates[offset:] + candidates[:offset])

        if strategy == "fastest":
            candidates.sort(
                key=lambda c: (
                    p_rank(c),
                    health_rank(c.health_status),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    int(eff_lat(c) // 2000),
                    prov_rank(c.provider_id),
                    eff_lat(c),
                    c.error_count,
                )
            )
        elif strategy == "smartest":
            candidates.sort(
                key=lambda c: (
                    p_rank(c),
                    health_rank(c.health_status),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    -c.context_window,
                    -c.feasibility_score,
                    prov_rank(c.provider_id),
                )
            )
        elif strategy == "most_reliable":
            candidates.sort(
                key=lambda c: (
                    p_rank(c),
                    health_rank(c.health_status),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    -c.feasibility_score,
                    c.error_count,
                    eff_lat(c),
                )
            )
        else:
            # balanced — respects provider tier while demoting underperforming models via bandit feedback
            candidates.sort(
                key=lambda c: (
                    p_rank(c),
                    health_rank(c.health_status),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    1 if c.bandit_score < 0.70 else 0,
                    prov_rank(c.provider_id),
                    -round(c.bandit_score, 2),
                    -c.feasibility_score,
                    eff_lat(c),
                )
            )
        return _diversify_candidates(candidates)

    def _prepare_assistant_body(self, body: dict[str, Any], assistant: dict[str, Any] | None) -> dict[str, Any]:
        if not assistant:
            return body
        out = dict(body)
        messages = list(out.get("messages") or [])
        sys_prompt = str(assistant.get("system_prompt") or "").strip()
        if sys_prompt and not any(m.get("role") == "system" for m in messages):
            messages.insert(0, {"role": "system", "content": sys_prompt})
        out["messages"] = messages
        if out.get("temperature") is None:
            out["temperature"] = float(assistant.get("temperature", 0.3))
        if not out.get("max_tokens") and not out.get("max_completion_tokens"):
            out["max_tokens"] = int(assistant.get("max_tokens", 512))
        return out

    async def _maybe_ground_with_web_search(
        self,
        req_body: dict[str, Any],
        target: str,
        assistant: dict[str, Any] | None,
        override_mode: str = "",
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        if self.web_search is None:
            return req_body, []
        mode = (override_mode or "").strip().lower()
        if not mode:
            if assistant and assistant.get("web_search_mode"):
                mode = str(assistant["web_search_mode"])
            elif target == "auto" or target.startswith("auto:"):
                pool_row = self.db.fetch_one("SELECT web_search_mode FROM pools WHERE slug = ?", (target,))
                mode = str((pool_row or {}).get("web_search_mode") or "off")
            else:
                mode = "off"

        # When Home Assistant Assist attaches live home-control tools, do not hijack 'auto' queries with web search
        if mode == "auto" and req_body.get("tools"):
            return req_body, []

        user_text = extract_latest_user_text(req_body.get("messages") or [])
        if not should_trigger_web_search(user_text, mode):
            return req_body, []
        results = await self.web_search.search(user_text)
        if not results:
            return req_body, []

        block = format_grounding_block(user_text, results)
        grounded = dict(req_body)
        msgs = list(grounded.get("messages") or [])
        msgs.insert(0, {"role": "system", "content": block})
        grounded["messages"] = msgs
        return grounded, results

    async def chat_completion(self, body: dict[str, Any]) -> RouteResult:
        request_id = secrets.token_hex(6)
        raw_requested = str(body.get("model") or "auto")
        target, assistant = self.resolve_assistant(raw_requested)
        req_body = self._prepare_assistant_body(body, assistant)
        messages = req_body.get("messages") or []
        needs_vision = messages_have_images(messages)
        needs_tools = bool(req_body.get("tools"))
        needs_json = isinstance(req_body.get("response_format"), dict) and req_body["response_format"].get("type") in (
            "json_object",
            "json_schema",
        )

        # Smart prompt classification (runs in <1ms locally)
        cls = classify_prompt(messages, has_tools=needs_tools, wants_json=needs_json)
        category = cls.category
        strategy_override = ""
        pool_row = (
            self.db.fetch_one("SELECT smart_prompt_routing FROM pools WHERE slug = ?", (target,))
            if (target == "auto" or target.startswith("auto:"))
            else None
        )
        if pool_row and pool_row.get("smart_prompt_routing"):
            if cls.needs_vision:
                needs_vision = True
            if cls.needs_json:
                needs_json = True
            prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
            if needs_tools:
                prompt_chars += len(json.dumps(req_body.get("tools") or []))
            if cls.prefers_smart or (needs_tools and prompt_chars >= 12000):
                strategy_override = "smartest"
            elif cls.prefers_fast:
                strategy_override = "fastest"

        # Optional web search grounding (without mutating caller history or leaking non-standard keys upstream)
        ws_override = str(body.get("web_search") or "") if isinstance(body.get("web_search"), str) else ("always" if body.get("web_search") is True else ("off" if body.get("web_search") is False else ""))
        req_body = dict(req_body)
        req_body.pop("web_search", None)
        req_body, web_sources = await self._maybe_ground_with_web_search(req_body, target, assistant, override_mode=ws_override)
        web_search_used = bool(web_sources)

        candidates = self.get_candidates(
            target,
            needs_vision=needs_vision,
            needs_tools=needs_tools,
            needs_json=needs_json,
            category=category,
            strategy_override=strategy_override,
        )
        if not candidates:
            msg = f"No healthy provider keys/models available for '{raw_requested}'"
            if needs_vision:
                msg += " (vision required)"
            self._log_request(
                request_id=request_id,
                requested_model=raw_requested,
                provider_id="",
                model_id="",
                key_id=None,
                status_code=503,
                latency_ms=0.0,
                tokens_in=0,
                tokens_out=0,
                error_message=msg,
                attempts=0,
                prompt_category=category,
                web_search_used=web_search_used,
            )
            raise RoutingError(msg, status_code=503, attempts=0)

        last_err = "All candidate providers failed"
        last_status = 502
        failed_key_ids: set[int] = set()
        attempts_made = 0

        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=60.0, write=15.0, pool=10.0)) as client:
            for cand in candidates:
                if cand.key_id in failed_key_ids:
                    continue
                if attempts_made >= self.max_failover_attempts:
                    break
                attempts_made += 1
                raw_key = self.vault.decrypt(cand.encrypted_key)
                started = time.perf_counter()
                try:
                    if cand.protocol == "anthropic":
                        url = f"{cand.base_url}/messages"
                        headers = {
                            "x-api-key": raw_key,
                            "anthropic-version": "2023-06-01",
                            "content-type": "application/json",
                        }
                        upstream_body = openai_to_anthropic_request(req_body, cand.model_id)
                        upstream_body.pop("stream", None)
                        resp = await client.post(url, headers=headers, json=upstream_body)
                    else:
                        url = f"{cand.base_url}/chat/completions"
                        headers = {"content-type": "application/json"}
                        if raw_key:
                            headers["Authorization"] = f"Bearer {raw_key}"
                        upstream_body = dict(req_body)
                        upstream_body["model"] = cand.model_id
                        upstream_body["stream"] = False
                        resp = await client.post(url, headers=headers, json=upstream_body)

                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    if resp.status_code >= 400:
                        err_text = resp.text[:300]
                        last_status = resp.status_code
                        last_err = f"{cand.provider_id}/{cand.model_id} HTTP {resp.status_code}: {err_text}"
                        if is_quota_or_payment_error(resp.status_code, err_text):
                            self.health.record_failure(cand.key_id, 402, err_text)
                            failed_key_ids.add(cand.key_id)
                            continue
                        if resp.status_code in (401, 403, 429):
                            self.health.record_failure(cand.key_id, resp.status_code, err_text)
                            failed_key_ids.add(cand.key_id)
                            continue
                        if resp.status_code in (400, 404, 410, 422):
                            # Model-level incompatibility or deprecation — quarantine/degrade model without banning the key
                            self.record_model_failure(cand.provider_id, cand.model_id, resp.status_code, err_text)
                            self.record_bandit_outcome(cand.provider_id, cand.model_id, category, False, elapsed_ms, cand.context_window)
                            logger.debug("Skipping incompatible/gone model %s", last_err)
                            continue
                        if resp.status_code == 408 or resp.status_code >= 500:
                            self.health.record_failure(cand.key_id, resp.status_code, err_text)
                            failed_key_ids.add(cand.key_id)
                            continue
                        continue

                    raw_json = resp.json()
                    payload = (
                        anthropic_to_openai_response(raw_json, cand.model_id)
                        if cand.protocol == "anthropic"
                        else raw_json
                    )
                    # Reasoning-model guard: if a model exhausted a small max_tokens on internal reasoning and returned empty content, retry once with more budget
                    first_choice = (payload.get("choices") or [{}])[0]
                    first_msg = first_choice.get("message") or {}
                    has_content = bool(str(first_msg.get("content") or "").strip())
                    has_tcs = bool(first_msg.get("tool_calls"))
                    has_reasoning = bool(str(first_msg.get("reasoning") or first_msg.get("reasoning_content") or "").strip())
                    if not has_content and not has_tcs and has_reasoning and cand.protocol != "anthropic":
                        cur_max = int(upstream_body.get("max_tokens") or upstream_body.get("max_completion_tokens") or 0)
                        if 0 < cur_max < 1536:
                            retry_body = dict(upstream_body)
                            retry_body["max_tokens"] = max(1536, cur_max * 4)
                            retry_body.pop("max_completion_tokens", None)
                            resp2 = await client.post(url, headers=headers, json=retry_body)
                            elapsed_ms = (time.perf_counter() - started) * 1000.0
                            if resp2.status_code < 400:
                                payload = resp2.json()
                                first_choice = (payload.get("choices") or [{}])[0]
                                first_msg = first_choice.get("message") or {}
                                has_content = bool(str(first_msg.get("content") or "").strip())
                                has_tcs = bool(first_msg.get("tool_calls"))
                        if not has_content and not has_tcs:
                            last_err = f"{cand.provider_id}/{cand.model_id} returned empty content (reasoning exhausted token budget)"
                            last_status = 502
                            logger.debug("Failover after empty reasoning response: %s", last_err)
                            continue
                    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
                    t_in = int(usage.get("prompt_tokens") or 0)
                    t_out = int(usage.get("completion_tokens") or 0)

                    logger.info(
                        "Routed %s -> %s/%s (%.0fms, tools=%d, vision=%s, in=%d, out=%d)",
                        raw_requested,
                        cand.provider_id,
                        cand.model_id,
                        elapsed_ms,
                        len(req_body.get("tools") or []),
                        needs_vision,
                        t_in,
                        t_out,
                    )
                    self.health.record_success(cand.key_id, elapsed_ms, t_in, t_out)
                    self.record_model_success(cand.provider_id, cand.model_id, elapsed_ms)
                    self.record_bandit_outcome(cand.provider_id, cand.model_id, category, True, elapsed_ms, cand.context_window)
                    self._log_request(
                        request_id=request_id,
                        requested_model=raw_requested,
                        provider_id=cand.provider_id,
                        model_id=cand.model_id,
                        key_id=cand.key_id,
                        status_code=200,
                        latency_ms=elapsed_ms,
                        tokens_in=t_in,
                        tokens_out=t_out,
                        error_message="",
                        attempts=attempts_made,
                        prompt_category=category,
                        web_search_used=web_search_used,
                    )
                    return RouteResult(
                        payload=payload,
                        provider_id=cand.provider_id,
                        model_id=cand.model_id,
                        key_id=cand.key_id,
                        key_label=cand.key_label,
                        latency_ms=elapsed_ms,
                        attempts=attempts_made,
                        category=category,
                        web_search_used=web_search_used,
                        web_sources=web_sources,
                    )
                except (httpx.TimeoutException, httpx.TransportError, ValueError) as exc:
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    last_err = f"{cand.provider_id}/{cand.model_id} error: {exc}"
                    last_status = 504 if isinstance(exc, httpx.TimeoutException) else 502
                    self.health.record_failure(cand.key_id, last_status, str(exc))
                    failed_key_ids.add(cand.key_id)
                    continue

        self._log_request(
            request_id=request_id,
            requested_model=raw_requested,
            provider_id="",
            model_id="",
            key_id=None,
            status_code=last_status,
            latency_ms=0.0,
            tokens_in=0,
            tokens_out=0,
            error_message=last_err,
            attempts=attempts_made,
        )
        raise RoutingError(last_err, status_code=last_status, attempts=attempts_made)

    async def chat_completion_stream(self, body: dict[str, Any]) -> tuple[Candidate, AsyncIterator[bytes]]:
        """Open a streaming SSE chat completion with failover before the first chunk."""
        request_id = secrets.token_hex(6)
        raw_requested = str(body.get("model") or "auto")
        target, assistant = self.resolve_assistant(raw_requested)
        req_body = self._prepare_assistant_body(body, assistant)
        messages = req_body.get("messages") or []
        candidates = self.get_candidates(
            target,
            needs_vision=messages_have_images(messages),
            needs_tools=bool(req_body.get("tools")),
        )
        if not candidates:
            raise RoutingError(f"No healthy provider keys available for '{raw_requested}'", status_code=503, attempts=0)

        last_err = "All streaming candidates failed"
        last_status = 502
        failed_key_ids: set[int] = set()
        attempts_made = 0

        for cand in candidates:
            if cand.key_id in failed_key_ids:
                continue
            if attempts_made >= self.max_failover_attempts:
                break
            attempts_made += 1
            if cand.protocol == "anthropic":
                # Fallback to non-stream translated SSE for Anthropic upstream to keep adapter tiny & reliable
                try:
                    res = await self.chat_completion({**req_body, "stream": False})
                    choice = (res.payload.get("choices") or [{}])[0]
                    content = (choice.get("message") or {}).get("content") or ""

                    async def _synth_sse(text: str, model_id: str) -> AsyncIterator[bytes]:
                        chunk = {
                            "id": res.payload.get("id", "chatcmpl-stream"),
                            "object": "chat.completion.chunk",
                            "created": int(time.time()),
                            "model": model_id,
                            "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}],
                        }
                        yield f"data: {json.dumps(chunk)}\n\n".encode("utf-8")
                        done = {
                            "id": res.payload.get("id", "chatcmpl-stream"),
                            "object": "chat.completion.chunk",
                            "created": int(time.time()),
                            "model": model_id,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        }
                        yield f"data: {json.dumps(done)}\n\n".encode("utf-8")
                        yield b"data: [DONE]\n\n"

                    return cand, _synth_sse(str(content), cand.model_id)
                except RoutingError as exc:
                    last_err = str(exc)
                    last_status = exc.status_code
                    failed_key_ids.add(cand.key_id)
                    continue

            raw_key = self.vault.decrypt(cand.encrypted_key)
            headers = {"content-type": "application/json", "Accept": "text/event-stream"}
            if raw_key:
                headers["Authorization"] = f"Bearer {raw_key}"
            upstream_body = dict(req_body)
            upstream_body.pop("web_search", None)
            upstream_body["model"] = cand.model_id
            upstream_body["stream"] = True

            client = httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=120.0, write=15.0, pool=10.0))
            started = time.perf_counter()
            try:
                req = client.build_request("POST", f"{cand.base_url}/chat/completions", headers=headers, json=upstream_body)
                resp = await client.send(req, stream=True)
                if resp.status_code >= 400:
                    err_bytes = await resp.aread()
                    await resp.aclose()
                    await client.aclose()
                    err_text = err_bytes.decode("utf-8", errors="replace")[:300]
                    last_status = resp.status_code
                    last_err = f"{cand.provider_id}/{cand.model_id} HTTP {resp.status_code}: {err_text}"
                    if is_quota_or_payment_error(resp.status_code, err_text):
                        self.health.record_failure(cand.key_id, 402, err_text)
                        failed_key_ids.add(cand.key_id)
                    elif resp.status_code in (400, 404, 410, 422):
                        self.record_model_failure(cand.provider_id, cand.model_id, resp.status_code, err_text)
                        logger.debug("Skipping incompatible streaming model %s", last_err)
                    else:
                        self.health.record_failure(cand.key_id, resp.status_code, err_text)
                        failed_key_ids.add(cand.key_id)
                    continue

                async def _iter_sse(r: httpx.Response, c: httpx.AsyncClient, candidate: Candidate, t0: float, att: int) -> AsyncIterator[bytes]:
                    try:
                        async for chunk in r.aiter_bytes():
                            yield chunk
                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        self.health.record_success(candidate.key_id, elapsed_ms)
                        self.record_model_success(candidate.provider_id, candidate.model_id, elapsed_ms)
                        self._log_request(
                            request_id=request_id,
                            requested_model=raw_requested,
                            provider_id=candidate.provider_id,
                            model_id=candidate.model_id,
                            key_id=candidate.key_id,
                            status_code=200,
                            latency_ms=elapsed_ms,
                            tokens_in=0,
                            tokens_out=0,
                            error_message="",
                            attempts=att,
                        )
                    finally:
                        await r.aclose()
                        await c.aclose()

                return cand, _iter_sse(resp, client, cand, started, attempts_made)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                await client.aclose()
                last_err = str(exc)
                last_status = 504 if isinstance(exc, httpx.TimeoutException) else 502
                self.health.record_failure(cand.key_id, last_status, str(exc))
                failed_key_ids.add(cand.key_id)
                continue

        raise RoutingError(last_err, status_code=last_status, attempts=attempts_made)

    async def embeddings(self, body: dict[str, Any]) -> RouteResult:
        request_id = secrets.token_hex(6)
        raw_requested = str(body.get("model") or "auto")
        now = time.time()
        rows = self.db.fetch_all(
            """
            SELECT * FROM api_keys
            WHERE enabled = 1 AND status IN ('healthy', 'pending')
            ORDER BY CASE WHEN status = 'healthy' THEN 0 ELSE 1 END, error_count ASC
            """
        )
        embed_keys = [
            r for r in rows
            if (self.catalog.get_provider(r["provider_id"]) or {}).get("capabilities", {}).get("embeddings")
        ]
        if not embed_keys:
            raise RoutingError("No enabled embedding-capable providers configured", status_code=503, attempts=0)

        last_err = "Embedding request failed"
        last_status = 502
        async with httpx.AsyncClient(timeout=30.0) as client:
            for attempt, k in enumerate(embed_keys[:self.max_failover_attempts], start=1):
                pid = k["provider_id"]
                base_url = self.catalog.get_effective_base_url(pid, k.get("base_url", ""))
                raw_key = self.vault.decrypt(k.get("encrypted_key", ""))
                headers = {"content-type": "application/json"}
                if raw_key:
                    headers["Authorization"] = f"Bearer {raw_key}"
                req_body = dict(body)
                if raw_requested.startswith("auto"):
                    req_body["model"] = "text-embedding-004" if pid == "google_ai_studio" else "text-embedding-3-small"
                started = time.perf_counter()
                try:
                    resp = await client.post(f"{base_url}/embeddings", headers=headers, json=req_body)
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    if resp.status_code >= 400:
                        self.health.record_failure(int(k["id"]), resp.status_code, resp.text[:250])
                        last_status = resp.status_code
                        last_err = resp.text[:250]
                        continue
                    data = resp.json()
                    self.health.record_success(int(k["id"]), elapsed_ms)
                    self._log_request(
                        request_id=request_id,
                        requested_model=raw_requested,
                        provider_id=pid,
                        model_id=str(req_body.get("model", "")),
                        key_id=int(k["id"]),
                        status_code=200,
                        latency_ms=elapsed_ms,
                        tokens_in=0,
                        tokens_out=0,
                        error_message="",
                        attempts=attempt,
                    )
                    return RouteResult(
                        payload=data,
                        provider_id=pid,
                        model_id=str(req_body.get("model", "")),
                        key_id=int(k["id"]),
                        key_label=k.get("label", "") or k.get("key_masked", ""),
                        latency_ms=elapsed_ms,
                        attempts=attempt,
                    )
                except Exception as exc:
                    last_err = str(exc)
                    self.health.record_failure(int(k["id"]), 502, str(exc))
                    continue

        raise RoutingError(last_err, status_code=last_status, attempts=len(embed_keys))

    async def verify_models_batch(self, *, limit: int = 12, provider_id: str = "") -> dict[str, Any]:
        """Run tiny real chat probes on enabled models (diversified by provider) to verify feasibility."""
        now = time.time()
        keys_rows = self.db.fetch_all(
            """
            SELECT * FROM api_keys
            WHERE enabled = 1
              AND status IN ('healthy', 'pending', 'cooldown')
              AND (status != 'cooldown' OR cooldown_until <= ?)
            """,
            (now,),
        )
        keys_by_provider: dict[str, dict[str, Any]] = {}
        for k in keys_rows:
            pid = k["provider_id"]
            if provider_id and pid != provider_id:
                continue
            prev = keys_by_provider.get(pid)
            if prev is None or (prev["status"] != "healthy" and k["status"] == "healthy"):
                keys_by_provider[pid] = k

        if not keys_by_provider:
            return {"tested": 0, "verified": 0, "quarantined": 0, "key_errors": 0, "results": []}

        model_rows = self.db.fetch_all(
            "SELECT * FROM models WHERE enabled = 1 AND (quarantined_until IS NULL OR quarantined_until <= ?)",
            (now,),
        )
        candidates: list[Candidate] = []
        for m in model_rows:
            pid = m["provider_id"]
            if pid not in keys_by_provider:
                continue
            k = keys_by_provider[pid]
            base_url = self.catalog.get_effective_base_url(pid, k.get("base_url", ""))
            if not base_url or "{account_id}" in base_url:
                continue
            prov_info = self.catalog.get_provider(pid) or {}
            candidates.append(
                Candidate(
                    key_id=int(k["id"]),
                    provider_id=pid,
                    model_id=m["model_id"],
                    base_url=base_url,
                    protocol=str(prov_info.get("protocol", "openai")),
                    encrypted_key=k.get("encrypted_key", ""),
                    key_label=k.get("label", "") or k.get("key_masked", ""),
                    latency_ema_ms=float(k.get("latency_ema_ms") or 0.0),
                    error_count=int(k.get("error_count") or 0),
                    context_window=int(m.get("context_window") or 0),
                    is_free=bool(m.get("is_free")),
                    status=str(k["status"]),
                    health_status=str(m.get("health_status") or "unknown"),
                    ok_count=int(m.get("ok_count") or 0),
                    err_count=int(m.get("err_count") or 0),
                    model_latency_ms=float(m.get("avg_latency_ms") or 0.0),
                    feasibility_score=compute_feasibility_score(m, k),
                )
            )

        # Prioritize unverified/unknown free models first, diversified across providers
        candidates.sort(
            key=lambda c: (
                {"unknown": 0, "degraded": 1, "verified": 2}.get(c.health_status, 3),
                0 if c.is_free else 1,
                _PROVIDER_PRIORITY.get(c.provider_id, 18),
                -c.context_window,
            )
        )
        batch = _diversify_candidates(candidates)[: max(1, min(limit, 50))]

        semaphore = asyncio.Semaphore(3)
        prov_locks: dict[str, asyncio.Lock] = {}
        prov_last: dict[str, float] = {}
        results: list[dict[str, Any]] = []
        failed_keys: set[int] = set()

        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=8.0, read=20.0, write=10.0, pool=8.0)) as client:
            async def _probe_one(cand: Candidate) -> dict[str, Any]:
                if cand.key_id in failed_keys:
                    return {"provider_id": cand.provider_id, "model_id": cand.model_id, "status": "skipped_key_error"}
                lock = prov_locks.setdefault(cand.provider_id, asyncio.Lock())
                async with semaphore:
                    async with lock:
                        if cand.key_id in failed_keys:
                            return {"provider_id": cand.provider_id, "model_id": cand.model_id, "status": "skipped_key_error"}
                        wait = 1.0 - (time.monotonic() - prov_last.get(cand.provider_id, 0.0))
                        if wait > 0:
                            await asyncio.sleep(wait)
                        raw_key = self.vault.decrypt(cand.encrypted_key)
                        started = time.perf_counter()
                        try:
                            if cand.protocol == "anthropic":
                                headers = {
                                    "x-api-key": raw_key,
                                    "anthropic-version": "2023-06-01",
                                    "content-type": "application/json",
                                }
                                payload = {"model": cand.model_id, "max_tokens": 4, "messages": [{"role": "user", "content": "OK"}]}
                                resp = await client.post(f"{cand.base_url}/messages", headers=headers, json=payload)
                            else:
                                headers = {"content-type": "application/json"}
                                if raw_key:
                                    headers["Authorization"] = f"Bearer {raw_key}"
                                payload = {
                                    "model": cand.model_id,
                                    "max_tokens": 4,
                                    "temperature": 0,
                                    "messages": [{"role": "user", "content": "Reply OK"}],
                                }
                                resp = await client.post(f"{cand.base_url}/chat/completions", headers=headers, json=payload)
                            elapsed_ms = (time.perf_counter() - started) * 1000.0
                            prov_last[cand.provider_id] = time.monotonic()

                            if resp.status_code < 400:
                                self.health.record_success(cand.key_id, elapsed_ms)
                                self.record_model_success(cand.provider_id, cand.model_id, elapsed_ms)
                                return {
                                    "provider_id": cand.provider_id,
                                    "model_id": cand.model_id,
                                    "status": "verified",
                                    "status_code": resp.status_code,
                                    "latency_ms": round(elapsed_ms, 1),
                                }

                            err_text = resp.text[:220]
                            if is_quota_or_payment_error(resp.status_code, err_text):
                                self.health.record_failure(cand.key_id, 402, err_text)
                                failed_keys.add(cand.key_id)
                                return {"provider_id": cand.provider_id, "model_id": cand.model_id, "status": "key_error", "status_code": 402, "error": err_text}
                            if resp.status_code in (401, 403, 429):
                                self.health.record_failure(cand.key_id, resp.status_code, err_text)
                                failed_keys.add(cand.key_id)
                                return {"provider_id": cand.provider_id, "model_id": cand.model_id, "status": "key_error", "status_code": resp.status_code, "error": err_text}
                            if resp.status_code in (400, 404, 410, 422):
                                self.record_model_failure(cand.provider_id, cand.model_id, resp.status_code, err_text)
                                return {"provider_id": cand.provider_id, "model_id": cand.model_id, "status": "quarantined" if resp.status_code in (404, 410) else "degraded", "status_code": resp.status_code, "error": err_text}
                            self.health.record_failure(cand.key_id, resp.status_code, err_text)
                            return {"provider_id": cand.provider_id, "model_id": cand.model_id, "status": "error", "status_code": resp.status_code, "error": err_text}
                        except Exception as exc:
                            prov_last[cand.provider_id] = time.monotonic()
                            return {"provider_id": cand.provider_id, "model_id": cand.model_id, "status": "error", "status_code": 0, "error": str(exc)[:200]}

            results = list(await asyncio.gather(*(_probe_one(c) for c in batch)))

        return {
            "tested": sum(1 for r in results if r["status"] != "skipped_key_error"),
            "verified": sum(1 for r in results if r["status"] == "verified"),
            "quarantined": sum(1 for r in results if r["status"] in ("quarantined", "degraded")),
            "key_errors": sum(1 for r in results if r["status"] == "key_error"),
            "results": results,
        }

    def auto_select_pool_models(
        self,
        pool_id: int,
        *,
        max_models: int = 6,
        max_per_provider: int = 2,
        lock_strict: bool = False,
    ) -> dict[str, Any]:
        """Select the highest-feasibility diverse model set for a pool and save it to preferred_models."""
        pool = self.db.fetch_one("SELECT * FROM pools WHERE id = ?", (pool_id,))
        if not pool:
            raise ValueError("Pool not found")

        # Temporarily inspect all eligible candidates ignoring existing strict preferred_models
        candidates = self.get_candidates(pool["slug"])
        if not candidates:
            return {"selected": [], "pool_id": pool_id, "count": 0}

        # Deduplicate by provider_id/model_id keeping highest feasibility score
        seen: dict[str, Candidate] = {}
        for c in candidates:
            key = f"{c.provider_id}/{c.model_id}"
            if key not in seen or c.feasibility_score > seen[key].feasibility_score:
                seen[key] = c

        ranked = sorted(
            seen.values(),
            key=lambda c: (
                {"verified": 0, "unknown": 1, "degraded": 2}.get(c.health_status, 3),
                0 if c.is_free else 1,
                -c.feasibility_score,
                -c.context_window,
            ),
        )
        per_provider: dict[str, int] = {}
        selected: list[Candidate] = []
        for c in ranked:
            if len(selected) >= max_models:
                break
            used = per_provider.get(c.provider_id, 0)
            if used >= max_per_provider:
                continue
            per_provider[c.provider_id] = used + 1
            selected.append(c)

        preferred = [f"{c.provider_id}/{c.model_id}" for c in selected]
        self.db.execute(
            "UPDATE pools SET preferred_models_json = ?, strict_models = ? WHERE id = ?",
            (json.dumps(preferred), 1 if (lock_strict and preferred) else int(pool.get("strict_models") or 0), pool_id),
        )
        return {
            "pool_id": pool_id,
            "count": len(selected),
            "preferred_models": preferred,
            "selected": [
                {
                    "provider_id": c.provider_id,
                    "model_id": c.model_id,
                    "full_id": f"{c.provider_id}/{c.model_id}",
                    "feasibility_score": c.feasibility_score,
                    "health_status": c.health_status,
                    "context_window": c.context_window,
                    "latency_ms": round(c.model_latency_ms if c.model_latency_ms > 0 else c.latency_ema_ms, 1),
                    "is_free": c.is_free,
                }
                for c in selected
            ],
        }
