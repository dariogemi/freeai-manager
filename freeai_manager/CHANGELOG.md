# Changelog

## 0.2.0
- **Smart Model Set Builder (FreeLLMAPI-style):** Configure every pool with **Min Context (Tokens)** (`32K+` to `1M+`), **Max Speed (Latency)**, **Capabilities** (`Vision`, `Tools`, `JSON`, `Free Only`), **Feasibility** (`Verified Only`, `Min Success Rate`), **Provider Include / Exclude** chips, and **Lock to Selected Set Only** (`strict_models`).
- **Live Feasibility Verifier (`POST /api/models/verify-batch`):** 1-click tiny real chat probes across providers to mark working models as `verified` with real latency, quarantine dead `404`/`410` models, and put exhausted `402` keys in cooldown.
- **Auto-Select Best Set (`POST /api/pools/{id}/auto-select`):** Automatically picks the highest-feasibility, provider-diversified model set for any pool.
- **`HTTP 410 Gone` Auto-Quarantine:** Deprecated/removed models (like retired NVIDIA NIM models) are quarantined for 24h without banning the key, with a 1-click **Reset / Unquarantine** button in the UI.
- **Feasibility Score (`0–100`):** Combines health status, real success rate, free tier, provider reliability, and observed latency.
- **Idempotent SQLite Migrations:** Existing `0.1.x` installations upgrade seamlessly without losing keys, pools, or assistants.

## 0.1.1
- **Fixed `HTTP 402 Payment Required` aborting failover:** Router now transparently fails over on `402` (exhausted credits/balance) and `400`/`404`/`422` (model unavailable/incompatible), and skips any key that already failed with a key-level error during the same request.
- **Prevented `/models` probe from resurrecting `402` keys:** Keys hitting payment/credit errors enter a 6-hour cooldown and are excluded from `GET /models` recovery probes. Probe latency no longer pollutes chat `latency_ema_ms` or `requests_ok`.
- **Provider diversification & free-model priority:** Always prioritizes `is_free` models across every routing strategy (`balanced`, `fastest`, `smartest`, `most_reliable`, `round_robin`), interleaves failover round-robin across distinct providers, ranks reliable free providers ahead of tight-credit routers (like Hugging Face), and increases default `max_failover_attempts` to `10`.
- **OpenRouter `:free`-only auto-enablement:** Live model discovery now only auto-enables zero-cost models when providers expose per-model pricing, and startup automatically disables previously discovered paid OpenRouter live models.
- **Better non-standard `/models` handling:** Repeated `404` probes back off cleanly instead of retrying every 30s; strips Google `models/` prefixes and skips additional non-chat model families.

## 0.1.0 (Phase 1 MVP)
- Multi-provider AI gateway with AES-256-GCM key vault and automatic failover (`429`, `5xx`, `401/403`, timeouts).
- OpenAI-compatible (`/v1/chat/completions`, `/v1/models`, `/v1/embeddings`) and Anthropic-compatible (`/v1/messages`) proxy endpoints.
- Curated global provider catalog (`global_easy` free, `paid`, `local`) with direct `↗` API key console links and strict default anti-China filter (`WeChat`/`+86`/`CN KYC`).
- Bulk importer supporting FreeLLMAPI JSON, generic JSON, CSV, `.env`, raw prefix-detected key lists, browser folder picker, and Home Assistant `/share/freeai_manager/import` scanning with optional delete-after-import.
- Hybrid Pi 5-friendly health checker (passive updates + rate-limited async probe queue).
- Visual React Ingress UI (`EN`/`ES`) with Dashboard, Providers & Keys, Import/Export, Pools & Models, Assistants, Playground (text + image), and Settings.
- Companion HACS custom integration (`freeai_manager`) implementing modern `ConversationEntity`, `AITaskEntity` (with image attachments & JSON structure), and diagnostic sensors.
