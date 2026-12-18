"""Daily catalog radar script for FreeAI Manager.

Checks open machine-readable model feeds (models.dev and OpenRouter free models),
filters out all China-gated providers/domains, and prints a markdown report.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = REPO_ROOT / "catalog" / "providers.json"


def fetch_json(url: str, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "FreeAI-Manager-Catalog-Radar/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    known_ids = {p["id"].lower() for p in catalog["providers"]}
    for p in catalog["providers"]:
        for a in p.get("aliases", []):
            known_ids.add(a.lower())
    block_ids = {x.lower() for x in catalog.get("china_blocklist_ids", [])}
    block_domains = [x.lower() for x in catalog.get("china_blocklist_domains", [])]

    lines = ["# FreeAI Manager Catalog Radar Report", ""]

    # 1. OpenRouter free models snapshot
    try:
        or_data = fetch_json("https://openrouter.ai/api/v1/models")
        free_models = []
        for m in or_data.get("data", []):
            pricing = m.get("pricing") or {}
            try:
                if float(pricing.get("prompt", 1)) == 0.0 and float(pricing.get("completion", 1)) == 0.0:
                    free_models.append(m.get("id", ""))
            except (TypeError, ValueError):
                continue
        lines.append(f"## OpenRouter Live Free Models: {len(free_models)}")
        for mid in sorted(free_models)[:20]:
            lines.append(f"- `{mid}`")
        lines.append("")
    except Exception as exc:
        lines.append(f"> OpenRouter radar failed: {exc}")
        lines.append("")

    # 2. models.dev candidate providers (excluding blocklisted CN providers)
    try:
        md = fetch_json("https://models.dev/api.json")
        candidates = []
        for pid, pval in md.items():
            low = pid.lower()
            if low in known_ids or low in block_ids:
                continue
            api_url = str((pval or {}).get("api", "")).lower()
            if any(d in api_url for d in block_domains):
                continue
            if any(tok in low for tok in ("cn", "baidu", "tencent", "aliyun", "iflytek", "modelscope", "volc")):
                continue
            candidates.append(pid)
        lines.append(f"## New Global Provider Candidates in models.dev: {len(candidates)}")
        for pid in sorted(candidates)[:25]:
            lines.append(f"- `{pid}`")
        lines.append("")
    except Exception as exc:
        lines.append(f"> models.dev radar failed: {exc}")
        lines.append("")

    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
