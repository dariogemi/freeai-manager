"""Smart routing engine with pool resolution, failover, and OpenAI/Anthropic upstream adapters."""

from __future__ import annotations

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

logger = logging.getLogger(__name__)

# Reliability tie-breaker for untested/equal free providers (keeps HuggingFace lower due to tight monthly credits)
_PROVIDER_PRIORITY: dict[str, int] = {
    "google_ai_studio": 0,
    "groq": 1,
    "cerebras": 2,
    "mistral": 3,
    "nvidia_nim": 4,
    "openrouter": 5,
    "github_models": 6,
    "sambanova": 7,
    "cohere": 8,
    "cloudflare_ai": 9,
    "chutes": 10,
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
        max_failover_attempts: int = 10,
    ) -> None:
        self.db = db
        self.vault = vault
        self.catalog = catalog
        self.health = health
        self.max_failover_attempts = max_failover_attempts
        self._rr_counter = 0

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
    ) -> None:
        self.db.execute(
            """
            INSERT INTO request_logs (
                request_id, created_at, requested_model, resolved_provider, resolved_model,
                key_id, status_code, latency_ms, tokens_in, tokens_out, error_message, failover_attempts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            ),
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

        model_rows = self.db.fetch_all("SELECT * FROM models WHERE enabled = 1")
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
                        )
                    )
            return self._sort_candidates(candidates, "balanced", [])

        # Pool resolution
        req_vision = bool(needs_vision or (pool and pool.get("require_vision")))
        req_tools = bool(needs_tools or (pool and pool.get("require_tools")))
        req_json = bool(needs_json or (pool and pool.get("require_json")))
        free_only = bool(pool and pool.get("free_only"))
        strategy = str((pool or {}).get("strategy") or self.db.get_setting("routing_strategy", "balanced"))
        allowed_providers = json.loads((pool or {}).get("allowed_providers_json") or "[]")
        preferred_models = json.loads((pool or {}).get("preferred_models_json") or "[]")

        def build_from_models(m_list: list[dict[str, Any]]) -> list[Candidate]:
            out: list[Candidate] = []
            for m in m_list:
                pid = m["provider_id"]
                if allowed_providers and pid not in allowed_providers:
                    continue
                if free_only and not m.get("is_free"):
                    continue
                prov_info = self.catalog.get_provider(pid) or {}
                for k in keys_by_provider.get(pid, []):
                    base_url = self.catalog.get_effective_base_url(pid, k.get("base_url", ""))
                    if not base_url or "{account_id}" in base_url:
                        continue
                    out.append(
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
                        )
                    )
            return out

        strict_models = [
            m
            for m in model_rows
            if (not req_vision or m.get("supports_vision"))
            and (not req_tools or m.get("supports_tools"))
            and (not req_json or m.get("supports_json"))
        ]
        candidates = build_from_models(strict_models)

        # Relax JSON requirement if no strict model is configured yet, while still keeping vision strict
        if not candidates and req_json:
            relaxed = [
                m for m in model_rows if (not req_vision or m.get("supports_vision")) and (not req_tools or m.get("supports_tools"))
            ]
            candidates = build_from_models(relaxed)

        if not candidates and not req_vision:
            candidates = build_from_models(model_rows)

        return self._sort_candidates(candidates, strategy, preferred_models)

    def _sort_candidates(self, candidates: list[Candidate], strategy: str, preferred_models: list[str]) -> list[Candidate]:
        if not candidates:
            return []
        pref_rank = {m: idx for idx, m in enumerate(preferred_models)}

        def status_rank(s: str) -> int:
            return {"healthy": 0, "pending": 1, "cooldown": 2}.get(s, 3)

        def prov_rank(pid: str) -> int:
            return _PROVIDER_PRIORITY.get(pid, 18)

        def free_rank(is_free: bool) -> int:
            return 0 if is_free else 1

        if strategy == "round_robin":
            candidates.sort(key=lambda c: (pref_rank.get(c.model_id, 999), free_rank(c.is_free), status_rank(c.status), prov_rank(c.provider_id), c.key_id))
            offset = self._rr_counter % len(candidates)
            self._rr_counter += 1
            return _diversify_candidates(candidates[offset:] + candidates[:offset])

        if strategy == "fastest":
            candidates.sort(
                key=lambda c: (
                    pref_rank.get(c.model_id, 999),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    c.latency_ema_ms if c.latency_ema_ms > 0 else 1500.0,
                    prov_rank(c.provider_id),
                    c.error_count,
                )
            )
        elif strategy == "smartest":
            candidates.sort(
                key=lambda c: (
                    pref_rank.get(c.model_id, 999),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    -c.context_window,
                    prov_rank(c.provider_id),
                    c.error_count,
                )
            )
        elif strategy == "most_reliable":
            candidates.sort(
                key=lambda c: (
                    pref_rank.get(c.model_id, 999),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    c.error_count,
                    prov_rank(c.provider_id),
                    c.latency_ema_ms if c.latency_ema_ms > 0 else 1500.0,
                )
            )
        else:
            # balanced
            candidates.sort(
                key=lambda c: (
                    pref_rank.get(c.model_id, 999),
                    free_rank(c.is_free),
                    status_rank(c.status),
                    c.error_count,
                    prov_rank(c.provider_id),
                    c.latency_ema_ms if c.latency_ema_ms > 0 else 1200.0,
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

        candidates = self.get_candidates(
            target,
            needs_vision=needs_vision,
            needs_tools=needs_tools,
            needs_json=needs_json,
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
                        if resp.status_code in (400, 404, 422):
                            # Model-level incompatibility or deprecation — skip model without banning the key
                            logger.debug("Skipping incompatible model %s", last_err)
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
                    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
                    t_in = int(usage.get("prompt_tokens") or 0)
                    t_out = int(usage.get("completion_tokens") or 0)

                    self.health.record_success(cand.key_id, elapsed_ms, t_in, t_out)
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
                    )
                    return RouteResult(
                        payload=payload,
                        provider_id=cand.provider_id,
                        model_id=cand.model_id,
                        key_id=cand.key_id,
                        key_label=cand.key_label,
                        latency_ms=elapsed_ms,
                        attempts=attempts_made,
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
                    elif resp.status_code in (400, 404, 422):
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
