# Changelog

## 0.5.1
- **Encrypted FreeLLMAPI Credentials in App Settings:** Persist FreeLLMAPI URL, Admin Email, AES-256-GCM encrypted Admin Password, and encrypted Proxy API Key (`Bearer Token`) in app settings (manageable from **Settings → FreeLLMAPI Connection** or auto-saved from **Import / Export → FreeLLMAPI Live**). **1-Click FreeLLMAPI Models** in **Pools & Models** now reuses the saved credentials automatically without re-entering them.

## 0.5.0
- **Auto-Resolve 55+ FreeLLMAPI Platforms & Native `agnes` Provider:** Upgraded `catalog/providers.json` to `1.1.0` with **Agnes AI** (`agnes-2.5-flash` vision) as a first-class global free provider, automatic OpenAI-compatible base URL mapping (`freellmapi_compat_urls`) for 58 global FreeLLMAPI platforms (`airforce`, `pollinations`, `requesty`, `navy`, `novai`, `lucidity`, `orcarouter`, etc.), clean skipping of non-chat search/TTS/media platforms (`tavily`, `firecrawl`, `speechify`, etc.), and expanded China-gated blocklist (`radeon`, `longcat`, `zhipu`).
- **True 1-Click Unmasked FreeLLMAPI Export (`x-reauth-password`):** Live migrator now sends FreeLLMAPI's official `x-reauth-password` header to `GET /api/keys/export?format=json&healthy=...` when Admin Email + Password are provided, importing unmasked keys directly without manually pasting JSON.
- **Import UI Improvements:** Added a `.json` file loader in the **FreeLLMAPI Live (1-Click)** tab, raw platform badges on unknown rows, resolved `base_url` previews for `custom` rows, and skip reasons on non-chat rows.
- **Home Assistant Quality Parity:** `ai_task.py` now serializes `task.structure` into the JSON Schema via `voluptuous_openapi.convert()` and retries once without `response_format` when an upstream rejects `json_object`; default `max_tokens` raised to `1536` (Assistants) and `2048` (AI Task).

## 0.4.3
- **Fixed silent `401` on FreeLLMAPI Live Migrator:** When only a Proxy API Key is passed in `Bearer Token`, `/v1/models` succeeds while `/api/keys` returns `401 Unauthorized` (requiring Admin Email + Password). Previously the migrator hid the warning when a Bearer token was present, leaving the UI silent. Now it separates proxy vs. admin session auth (supporting cookie-based logins cleanly), always surfaces clear `401` guidance, avoids noisy `/api/models` warnings when `/v1/models` succeeds, and always displays connection feedback in the UI.

## 0.4.2
- **1-Click FreeLLMAPI Model & Profile Sync (`POST /api/migrate/freellmapi/sync-models`):** Pull all chat/vision/tool models and virtual `auto:*` profiles directly from a running FreeLLMAPI instance (auto-discovering `http://local-freellmapi-gateway:3001` or any saved/custom URL) with a single click from **Pools & Models** or **Import / Export → FreeLLMAPI Live (1-Click)**. Merges metadata (context window, vision, tools, JSON, free tier), maps custom platforms (e.g. `agnes`) to `custom`, blocks `china_gated` providers, and keeps paid OpenRouter models disabled by default to prevent `402` errors.

## 0.4.1
- **Fixed blank white screen after Ingress updates:** Serve `index.html` with strict `Cache-Control: no-store, no-cache, must-revalidate, max-age=0` headers (plus HTML meta directives and dark fallback body styling) so browsers never load stale HTML referencing deleted Vite hashed CSS/JS assets after upgrading the add-on.

## 0.4.0 (Phase 2)
- **Frigate & HA Camera Vision Rules:** Auto-discover Home Assistant `camera.*` entities and Frigate cameras (`homeassistant_api: true`), configure rules with camera/label/zone filters, schedules (including overnight wrap-around), minimum severity, and cooldowns, plus an async Frigate `/api/events` poller with event deduplication.
- **Pi 5-Friendly Snapshot Pipeline & Visual Timeline:** Automatically resize snapshots to `max_width` (default `1024px`) JPEG via Pillow, enforce disk retention caps (`snapshot_max_files`), bound concurrent vision analyses with a semaphore, analyze frames into structured JSON (`title`, `summary`, `severity`, `should_alert`, `objects`), and browse/filter events in the new **Cameras & Timeline** tab with safe snapshot serving.
- **Smart Alert Channels:** Create and test alert channels for **WhatsApp Bridge Studio**, **Home Assistant Notify** (`persistent_notification` or `notify.*`), and **Webhooks**, routed with severity, schedule, and cooldown checks.
- **Native WhatsApp Bridge Studio Connector:** Seamless integration with `dariogemi/ha-whatsapp-bridge-app` (`GET /api/groups`, `GET /api/chats`, `POST /api/send` with `media_base64` snapshots, `POST /api/ha-send` text replies, optional WebSocket listener `/api/ws`, and `POST /api/whatsapp/inbound` webhook). Includes an allowlist-protected inbound multimodal AI bot (`!ai` prefix, safe-by-default reject-all when allowlist is empty) and encrypted API key storage.
- **HACS `freeai_manager.analyze_camera` Action:** Call camera vision analysis directly from Home Assistant automations and scripts with optional response data (`services.yaml`).

## 0.3.0
- **Direct 1-Click FreeLLMAPI Migrator:** Connect straight to a running FreeLLMAPI instance (`POST /api/migrate/freellmapi/preview` & `/commit`) to resolve real provider `baseUrl`s (including non-standard platforms like `agnes`/`anyapi`), skip unhealthy/402 keys, block `china_gated` platforms, pair exported JSON if keys are masked, and auto-create detected `auto:*` profiles as Pools.
- **Smart Prompt Router (Classifier + Contextual Bandit):** Lightweight `<1 ms` classifier (`vision`, `json_task`, `voice_fast`, `coding_reasoning`, `general`) combined with per-category UCB1 bandit stats (`model_bandit_stats`) so `auto` automatically picks fast models for voice/HA commands and smarter high-context models for coding/reasoning.
- **Built-in Web Search Grounding:** Free keyless **DuckDuckGo** search out of the box plus optional **SearXNG**, **Brave Search**, and **Tavily** support, configurable per Pool, Assistant, and Playground (`off` / `auto` / `always`). Smart `auto` mode skips local Home Assistant device commands and triggers automatically for fresh news, weather, prices, and web questions — returning clickable source links in Playground.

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
