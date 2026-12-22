"""Async aiohttp client for communicating with the FreeAI Manager app."""

from __future__ import annotations

from typing import Any

import aiohttp


class FreeAIManagerError(Exception):
    """Base error raised by the FreeAI Manager API client."""


class FreeAIManagerClient:
    """Lightweight aiohttp client used by the Home Assistant custom integration."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str, api_key: str = "") -> None:
        self._session = session
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def async_health(self, timeout: float = 5.0) -> dict[str, Any]:
        url = f"{self.base_url}/health"
        try:
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status >= 400:
                    raise FreeAIManagerError(f"Health check returned HTTP {resp.status}")
                return await resp.json()
        except aiohttp.ClientError as err:
            raise FreeAIManagerError(f"Cannot reach FreeAI Manager at {self.base_url}: {err}") from err

    async def async_bootstrap(self, timeout: float = 10.0) -> dict[str, Any]:
        url = f"{self.base_url}/api/ha/bootstrap"
        try:
            async with self._session.get(
                url,
                headers=self._headers(),
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    raise FreeAIManagerError(f"Bootstrap failed (HTTP {resp.status}): {text[:200]}")
                return await resp.json()
        except aiohttp.ClientError as err:
            raise FreeAIManagerError(f"Failed to fetch bootstrap from {self.base_url}: {err}") from err

    async def async_chat_completions(
        self,
        payload: dict[str, Any],
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/v1/chat/completions"
        try:
            async with self._session.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    raise FreeAIManagerError(f"Chat completion failed (HTTP {resp.status}): {text[:300]}")
                return await resp.json()
        except aiohttp.ClientError as err:
            raise FreeAIManagerError(f"Chat completion request error: {err}") from err

    async def async_analyze_camera(
        self,
        payload: dict[str, Any],
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/api/vision/analyze"
        try:
            async with self._session.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    raise FreeAIManagerError(f"Camera analysis failed (HTTP {resp.status}): {text[:300]}")
                return await resp.json()
        except aiohttp.ClientError as err:
            raise FreeAIManagerError(f"Camera analysis request error: {err}") from err
