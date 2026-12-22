"""Built-in free web search grounding (DuckDuckGo, SearXNG, Brave, Tavily) with zero heavy deps."""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from .crypto import KeyVault
from .db import Database

logger = logging.getLogger(__name__)

_LOCAL_HA_RE = re.compile(
    r"\b(?:prend[eé]|apag[aá]|encend[eé]|sub[ií]|baj[aá]|abr[ií]|cerr[aá]|pon[eé]|"
    r"turn\s+on|turn\s+off|switch\s+on|switch\s+off|toggle|dim|lock|unlock|"
    r"luz|luces|l[aá]mpara|persiana|port[oó]n|alarma|aire|calefacci[oó]n|termostato|lights?)\b",
    re.IGNORECASE,
)

_FRESH_INFO_RE = re.compile(
    r"\b(?:hoy|actual(?:mente)?|ahora|noticias?|precio|cotizaci[oó]n|d[oó]lar|euro|bitcoin|btc|"
    r"clima|pron[oó]stico|temperatura\s+en|qui[eé]n\s+gan[oó]|resultado|partido|[uú]ltim[oa]s?|"
    r"buscar\s+en\s+(?:internet|la\s+web|google)|busca\s+en\s+(?:internet|la\s+web)|"
    r"today|latest|news|price|exchange\s+rate|weather\s+in|forecast|current(?:ly)?|who\s+won|"
    r"score|standings?|search\s+the\s+web|stock|2025|2026|2027)\b",
    re.IGNORECASE,
)


def should_trigger_web_search(user_text: str, mode: str) -> bool:
    norm_mode = (mode or "off").strip().lower()
    text = (user_text or "").strip()
    if not text or norm_mode == "off":
        return False
    if norm_mode == "always":
        return True
    # mode == "auto": skip purely local HA device commands unless explicitly asking for web/fresh data
    has_fresh = bool(_FRESH_INFO_RE.search(text))
    if not has_fresh:
        return False
    if _LOCAL_HA_RE.search(text) and len(text) <= 80 and not any(
        k in text.lower() for k in ("buscar", "internet", "web", "noticia", "precio", "clima", "weather", "news")
    ):
        return False
    return True


def _clean_ddg_url(href: str) -> str:
    if not href:
        return ""
    if href.startswith("//"):
        href = f"https:{href}"
    if "duckduckgo.com/l/" in href:
        parsed = urlparse(href)
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            return unquote(uddg[0])
    return href


class _DDGResultParser(HTMLParser):
    """Minimal stdlib HTML parser for DuckDuckGo HTML results."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._cur_title: list[str] = []
        self._cur_snippet: list[str] = []
        self._cur_url = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        cls = attr_map.get("class", "")
        if tag == "a" and "result__a" in cls:
            if self._cur_title and self._cur_url:
                self._flush()
            self._in_title = True
            self._cur_title = []
            self._cur_url = _clean_ddg_url(attr_map.get("href", ""))
        elif tag in ("a", "div", "span") and "result__snippet" in cls:
            self._in_snippet = True
            self._cur_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
        elif tag in ("a", "div", "span") and self._in_snippet:
            self._in_snippet = False
            if self._cur_title and self._cur_url:
                self._flush()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._cur_title.append(data)
        elif self._in_snippet:
            self._cur_snippet.append(data)

    def _flush(self) -> None:
        title = html.unescape(" ".join("".join(self._cur_title).split()))
        snippet = html.unescape(" ".join("".join(self._cur_snippet).split()))
        url = self._cur_url.strip()
        if title and url and url.startswith(("http://", "https://")):
            self.results.append({"title": title, "url": url, "snippet": snippet})
        self._cur_title = []
        self._cur_snippet = []
        self._cur_url = ""

    def finalize(self) -> list[dict[str, str]]:
        if self._cur_title and self._cur_url:
            self._flush()
        return self.results


def parse_ddg_html(raw_html: str, max_results: int = 5) -> list[dict[str, str]]:
    parser = _DDGResultParser()
    parser.feed(raw_html or "")
    return parser.finalize()[: max(1, max_results)]


def parse_searxng_json(payload: dict[str, Any], max_results: int = 5) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in (payload.get("results") or [])[: max(1, max_results)]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        if title and url:
            out.append({"title": title, "url": url, "snippet": str(item.get("content") or "").strip()[:320]})
    return out


def format_grounding_block(query: str, results: list[dict[str, str]]) -> str:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = [
        f"Live web search results (date: {today}) for query: {query}",
        "Use these up-to-date results to answer accurately. Cite relevant source numbers [1], [2] when helpful.",
        "",
    ]
    for idx, r in enumerate(results, start=1):
        lines.append(f"[{idx}] {r['title']} ({r['url']})")
        if r.get("snippet"):
            lines.append(f"    {r['snippet']}")
    return "\n".join(lines)


class WebSearchService:
    """Provides optional web grounding across DuckDuckGo, SearXNG, Brave, or Tavily."""

    def __init__(self, db: Database, vault: KeyVault) -> None:
        self.db = db
        self.vault = vault

    def _get_api_key(self) -> str:
        enc = str(self.db.get_setting("web_search_api_key_enc", "") or "").strip()
        if not enc:
            return ""
        try:
            return self.vault.decrypt(enc)
        except Exception:
            return ""

    async def search(
        self,
        query: str,
        *,
        engine_override: str = "",
        max_results_override: int | None = None,
    ) -> list[dict[str, str]]:
        q = (query or "").strip()
        if not q:
            return []
        engine = (engine_override or str(self.db.get_setting("web_search_engine", "duckduckgo"))).lower()
        max_results = int(max_results_override or self.db.get_setting("web_search_max_results", 5) or 5)
        max_results = max(1, min(10, max_results))

        try:
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
                if engine == "searxng":
                    base = str(self.db.get_setting("web_search_searxng_url", "") or "").strip().rstrip("/")
                    if not base:
                        return []
                    resp = await client.get(f"{base}/search", params={"q": q, "format": "json"})
                    if resp.status_code >= 400:
                        logger.warning("SearXNG returned HTTP %s", resp.status_code)
                        return []
                    return parse_searxng_json(resp.json(), max_results)

                if engine == "brave":
                    key = self._get_api_key()
                    if not key:
                        return []
                    resp = await client.get(
                        "https://api.search.brave.com/res/v1/web/search",
                        params={"q": q, "count": max_results},
                        headers={"X-Subscription-Token": key, "Accept": "application/json"},
                    )
                    if resp.status_code >= 400:
                        logger.warning("Brave Search returned HTTP %s", resp.status_code)
                        return []
                    web_items = ((resp.json().get("web") or {}).get("results")) or []
                    return [
                        {
                            "title": str(i.get("title") or "").strip(),
                            "url": str(i.get("url") or "").strip(),
                            "snippet": str(i.get("description") or "").strip()[:320],
                        }
                        for i in web_items[:max_results]
                        if i.get("title") and i.get("url")
                    ]

                if engine == "tavily":
                    key = self._get_api_key()
                    if not key:
                        return []
                    resp = await client.post(
                        "https://api.tavily.com/search",
                        json={"api_key": key, "query": q, "max_results": max_results},
                    )
                    if resp.status_code >= 400:
                        logger.warning("Tavily returned HTTP %s", resp.status_code)
                        return []
                    return [
                        {
                            "title": str(i.get("title") or "").strip(),
                            "url": str(i.get("url") or "").strip(),
                            "snippet": str(i.get("content") or "").strip()[:320],
                        }
                        for i in (resp.json().get("results") or [])[:max_results]
                        if i.get("title") and i.get("url")
                    ]

                # Default: free keyless DuckDuckGo HTML search
                resp = await client.get(
                    "https://html.duckduckgo.com/html/",
                    params={"q": q},
                    headers={"User-Agent": "Mozilla/5.0 (compatible; FreeAIManager/0.3)"},
                )
                if resp.status_code >= 400:
                    logger.warning("DuckDuckGo search returned HTTP %s", resp.status_code)
                    return []
                return parse_ddg_html(resp.text, max_results)
        except Exception as exc:
            logger.warning("Web search (%s) failed: %s", engine, exc)
            return []
