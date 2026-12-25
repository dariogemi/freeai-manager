"""AI Task platform for Home Assistant automations (text, structured JSON, and image attachments)."""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

from homeassistant.components import ai_task, conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from voluptuous_openapi import convert

from .api import FreeAIManagerError
from .const import DOMAIN
from .coordinator import FreeAIManagerCoordinator

_LOGGER = logging.getLogger(__name__)


def _encode_attachment(attachment: Any) -> dict[str, Any] | None:
    """Read an HA Attachment and return an OpenAI image_url content part."""
    try:
        path = getattr(attachment, "path", None)
        mime_type = str(getattr(attachment, "mime_type", "") or "image/jpeg")
        if path is None or not path.exists():
            return None
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime_type};base64,{b64}"},
        }
    except Exception as err:
        _LOGGER.warning("Could not encode attachment for AI Task: %s", err)
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up FreeAI Manager AI Task entities (standard + uncensored pool)."""
    coordinator: FreeAIManagerCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            FreeAIManagerAITaskEntity(coordinator, entry),
            FreeAIManagerAITaskEntity(
                coordinator,
                entry,
                pool_override="auto:uncensored",
                suffix="uncensored",
                name="AI Task (Uncensored)",
            ),
        ]
    )


class FreeAIManagerAITaskEntity(
    CoordinatorEntity[FreeAIManagerCoordinator],
    ai_task.AITaskEntity,
):
    """AI Task entity routed through FreeAI Manager pools (auto:ai_task / auto:vision / auto:uncensored)."""

    _attr_has_entity_name = True
    _attr_supported_features = (
        ai_task.AITaskEntityFeature.GENERATE_DATA
        | ai_task.AITaskEntityFeature.SUPPORT_ATTACHMENTS
    )

    def __init__(
        self,
        coordinator: FreeAIManagerCoordinator,
        entry: ConfigEntry,
        *,
        pool_override: str = "",
        suffix: str = "",
        name: str = "AI Task",
    ) -> None:
        super().__init__(coordinator)
        self._pool_override = pool_override
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_ai_task_{suffix}" if suffix else f"{entry.entry_id}_ai_task"

    def _resolve_text_pool(self) -> str:
        """Choose the best general-text pool (preferring auto:ha_assist if configured, else auto)."""
        pools = (self.coordinator.data or {}).get("pools") or []
        slugs = {str(p.get("slug") or "") for p in pools if isinstance(p, dict)}
        if "auto:ha_assist" in slugs:
            return "auto:ha_assist"
        return "auto"

    async def _async_generate_data(
        self,
        task: ai_task.GenDataTask,
        chat_log: conversation.ChatLog,
    ) -> ai_task.GenDataTaskResult:
        image_parts: list[dict[str, Any]] = []
        attachments = getattr(task, "attachments", None) or []
        if attachments:
            for att in attachments:
                part = await self.hass.async_add_executor_job(_encode_attachment, att)
                if part:
                    image_parts.append(part)

        if self._pool_override:
            model_target = self._pool_override
        elif image_parts:
            model_target = "auto:vision"
        elif task.structure:
            model_target = "auto:ai_task"
        else:
            model_target = self._resolve_text_pool()
        user_content: str | list[dict[str, Any]]
        if image_parts:
            user_content = [{"type": "text", "text": task.instructions}, *image_parts]
        else:
            user_content = task.instructions

        messages: list[dict[str, Any]] = []
        if task.structure:
            schema: dict[str, Any] = {}
            try:
                converted = convert(task.structure)
                if isinstance(converted, dict):
                    schema = converted
            except Exception as err:
                _LOGGER.debug("Could not serialize AI Task structure schema: %s", err)
            if schema:
                schema_json = json.dumps(schema, ensure_ascii=False)
                sys_content = (
                    "Respond strictly with a single valid JSON object conforming to this JSON Schema "
                    "(exact property names and types, no markdown code fences or commentary):\n"
                    f"{schema_json}"
                )
            else:
                sys_content = (
                    "Respond strictly with valid JSON matching the requested schema. "
                    "Do not include markdown code fences or commentary."
                )
            messages.append({"role": "system", "content": sys_content})
        messages.append({"role": "user", "content": user_content})

        payload: dict[str, Any] = {
            "model": model_target,
            "messages": messages,
            "temperature": 0.1 if task.structure else 0.3,
            "max_tokens": 4096,
            "stream": False,
        }
        if task.structure:
            payload["response_format"] = {"type": "json_object"}

        try:
            response = await self.coordinator.client.async_chat_completions(payload)
        except FreeAIManagerError as err:
            if "response_format" in payload:
                _LOGGER.debug("Retrying AI Task without response_format after error: %s", err)
                fallback_payload = {k: v for k, v in payload.items() if k != "response_format"}
                try:
                    response = await self.coordinator.client.async_chat_completions(fallback_payload)
                except FreeAIManagerError as err2:
                    raise HomeAssistantError(f"FreeAI Manager AI Task failed: {err2}") from err2
            else:
                raise HomeAssistantError(f"FreeAI Manager AI Task failed: {err}") from err

        choice = (response.get("choices") or [{}])[0]
        raw_text = str((choice.get("message") or {}).get("content") or "").strip()

        data: Any = raw_text
        if task.structure:
            cleaned = raw_text
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`").removeprefix("json").strip()
            try:
                data = json.loads(cleaned)
            except json.JSONDecodeError as err:
                raise HomeAssistantError(f"Model did not return valid JSON: {raw_text[:200]}") from err

        return ai_task.GenDataTaskResult(
            conversation_id=chat_log.conversation_id,
            data=data,
        )
