"""Conversation platform exposing FreeAI Manager assistants to Home Assistant Assist."""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from voluptuous_openapi import convert

from .api import FreeAIManagerError
from .const import CONF_LLM_HASS_API, DOMAIN, MAX_TOOL_ITERATIONS
from .coordinator import FreeAIManagerCoordinator

_LOGGER = logging.getLogger(__name__)


def _format_tool_for_openai(tool: llm.Tool, custom_serializer: Any = None) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": convert(tool.parameters, custom_serializer=custom_serializer),
        },
    }


def _chat_log_to_openai_messages(chat_log: conversation.ChatLog) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for content in chat_log.content:
        if isinstance(content, conversation.SystemContent):
            messages.append({"role": "system", "content": content.content})
        elif isinstance(content, conversation.UserContent):
            messages.append({"role": "user", "content": content.content})
        elif isinstance(content, conversation.AssistantContent):
            msg: dict[str, Any] = {"role": "assistant", "content": content.content or ""}
            if content.tool_calls:
                msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.tool_name, "arguments": json.dumps(tc.tool_args)},
                    }
                    for tc in content.tool_calls
                ]
            messages.append(msg)
        elif isinstance(content, conversation.ToolResultContent):
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": content.tool_call_id,
                    "content": json.dumps(content.tool_result),
                }
            )
    return messages


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one ConversationEntity per enabled assistant in FreeAI Manager."""
    coordinator: FreeAIManagerCoordinator = hass.data[DOMAIN][entry.entry_id]
    assistants = (coordinator.data or {}).get("assistants") or [
        {"slug": "home_assistant", "name": "Home Assistant", "model_target": "auto:assist_fast", "expose_ha_tools": True}
    ]
    entities = [
        FreeAIManagerConversationEntity(coordinator, entry, assistant)
        for assistant in assistants
    ]
    async_add_entities(entities)


class FreeAIManagerConversationEntity(
    CoordinatorEntity[FreeAIManagerCoordinator],
    conversation.ConversationEntity,
):
    """Conversation agent backed by a FreeAI Manager assistant & failover pool."""

    _attr_has_entity_name = True
    _attr_supports_streaming = False

    def __init__(
        self,
        coordinator: FreeAIManagerCoordinator,
        entry: ConfigEntry,
        assistant: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._slug = str(assistant["slug"])
        self._assistant = assistant
        self._attr_unique_id = f"{entry.entry_id}_assistant_{self._slug}"
        self._attr_name = str(assistant.get("name") or self._slug)

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    @property
    def supported_features(self) -> conversation.ConversationEntityFeature:
        if bool(self._current_assistant().get("expose_ha_tools", True)):
            return conversation.ConversationEntityFeature.CONTROL
        return conversation.ConversationEntityFeature(0)

    def _current_assistant(self) -> dict[str, Any]:
        for item in (self.coordinator.data or {}).get("assistants") or []:
            if item.get("slug") == self._slug:
                return item
        return self._assistant

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
    ) -> conversation.ConversationResult:
        assistant = self._current_assistant()
        use_tools = bool(assistant.get("expose_ha_tools", True))
        llm_api_id = self._entry.options.get(CONF_LLM_HASS_API, llm.LLM_API_ASSIST) if use_tools else None
        system_prompt = str(assistant.get("system_prompt") or "") or None

        try:
            await chat_log.async_provide_llm_data(
                user_input.as_llm_context(DOMAIN),
                llm_api_id or None,
                system_prompt,
                user_input.extra_system_prompt,
            )
        except conversation.ConverseError as err:
            return err.as_conversation_result()

        tools = (
            [
                _format_tool_for_openai(tool, chat_log.llm_api.custom_serializer)
                for tool in chat_log.llm_api.tools
            ]
            if chat_log.llm_api
            else None
        )

        for _ in range(MAX_TOOL_ITERATIONS):
            payload: dict[str, Any] = {
                "model": f"assistant:{self._slug}",
                "messages": _chat_log_to_openai_messages(chat_log),
                "temperature": float(assistant.get("temperature", 0.3)),
                "max_tokens": int(assistant.get("max_tokens", 1536)),
                "stream": False,
            }
            if tools:
                payload["tools"] = tools

            try:
                response = await self.coordinator.client.async_chat_completions(payload)
            except FreeAIManagerError as err:
                _LOGGER.error("FreeAI Manager conversation error: %s", err)
                chat_log.async_add_assistant_content_without_tools(
                    conversation.AssistantContent(
                        agent_id=self.entity_id,
                        content=f"Sorry, FreeAI Manager encountered an error: {err}",
                    )
                )
                break

            choice = (response.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            text = message.get("content") or ""
            raw_tool_calls = message.get("tool_calls") or []

            tool_inputs: list[llm.ToolInput] = []
            for tc in raw_tool_calls:
                fn = tc.get("function") or {}
                raw_args = fn.get("arguments", "{}")
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed_args = {}
                tool_inputs.append(
                    llm.ToolInput(
                        id=str(tc.get("id") or ""),
                        tool_name=str(fn.get("name") or ""),
                        tool_args=parsed_args if isinstance(parsed_args, dict) else {},
                    )
                )

            if not tool_inputs:
                chat_log.async_add_assistant_content_without_tools(
                    conversation.AssistantContent(agent_id=self.entity_id, content=str(text))
                )
                break

            async for _ in chat_log.async_add_assistant_content(
                conversation.AssistantContent(
                    agent_id=self.entity_id,
                    content=str(text) if text else None,
                    tool_calls=tool_inputs,
                )
            ):
                pass

            if not chat_log.unresponded_tool_results:
                break

        return conversation.async_get_result_from_chat_log(user_input, chat_log)
