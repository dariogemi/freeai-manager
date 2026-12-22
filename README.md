<div align="center">
  <img src="docs/hero-banner.png" alt="FreeAI Manager for Home Assistant" width="100%" />
  <h1>FreeAI Manager</h1>
  <p>
    <strong>The All-in-One Multi-Provider AI Gateway &amp; Hub for Home Assistant</strong><br />
    Free, Paid &amp; Local LLMs · Automatic 429 Failover · Bulk Key Import (100+ Keys) · Zero WeChat/+86 Friction · Built for Raspberry Pi 5
  </p>
  <p>
    <a href="https://github.com/dariogemi/freeai-manager/actions/workflows/ci.yml">
      <img src="https://img.shields.io/github/actions/workflow/status/dariogemi/freeai-manager/ci.yml?style=for-the-badge&label=CI" alt="CI Status" />
    </a>
    <a href="https://github.com/dariogemi/freeai-manager/actions/workflows/build-addon.yml">
      <img src="https://img.shields.io/github/actions/workflow/status/dariogemi/freeai-manager/build-addon.yml?style=for-the-badge&label=Docker%20GHCR" alt="Docker GHCR Build Status" />
    </a>
    <img src="https://img.shields.io/badge/Pi%205%20Ready-~70%20MB%20RAM-34d399?style=for-the-badge" alt="Pi 5 Ready ~70 MB RAM" />
    <img src="https://img.shields.io/badge/Arch-aarch64%20%7C%20amd64-38bdf8?style=for-the-badge" alt="Architectures aarch64 amd64" />
    <img src="https://img.shields.io/badge/UI-EN%20%7C%20ES-a78bfa?style=for-the-badge" alt="UI Languages EN ES" />
    <img src="https://img.shields.io/badge/License-MIT-gold?style=for-the-badge" alt="MIT License" />
  </p>
  <p>
    <a href="https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdariogemi%2Ffreeai-manager">
      <img src="https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg" alt="Add Add-on Repository to Home Assistant" />
    </a>
    &nbsp;
    <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=dariogemi&repository=freeai-manager&category=integration">
      <img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open HACS Repository in Home Assistant" />
    </a>
  </p>
  <p>
    <strong>English</strong> · <a href="README.es.md">Español</a> · <a href="freeai_manager/DOCS.md">App Docs</a> · <a href="freeai_manager/CHANGELOG.md">Changelog</a>
  </p>
</div>

---

## Two Pieces in One Repository (Same URL for App + HACS)

**FreeAI Manager** bundles both components in a single Home Assistant community repository so you can go from zero to a resilient multi-provider AI setup in under two minutes:

1. **Home Assistant App (Add-on)** *(Settings → Apps → App Store)*: Lightweight FastAPI + SQLite (WAL) gateway with prebuilt multi-arch GHCR images (`aarch64` / `amd64`), AES-256-GCM encrypted key vault, OpenAI & Anthropic compatible APIs, curated global catalog, bulk importer, and a sleek bilingual (`EN` / `ES`) Ingress dashboard.
2. **HACS Companion Integration (`freeai_manager`)** *(HACS → Integrations, same repo URL)*: Auto-detects the running App and registers native Home Assistant **`conversation`** entities (one per assistant defined in the UI), a modern **`ai_task`** entity (text, structured JSON, and image attachments), and live diagnostic sensors.

---

## Why FreeAI Manager?

Stop juggling a dozen separate AI integrations, expiring free quotas, and brittle YAML snippets.

| Feature | FreeAI Manager | Scattered HA AI Integrations | Standalone FreeLLMAPI |
| :--- | :---: | :---: | :---: |
| **AES-256-GCM Encrypted Multi-Key Vault** | ✅ | ❌ | ✅ |
| **Automatic `429` / `5xx` Failover & Backoff** | ✅ | ❌ | ✅ |
| **Curated Catalog with Direct `Get Key ↗` Links** | ✅ | ❌ | Partial |
| **Anti-China (`WeChat` / `+86`) Default Filter** | ✅ (25 blocked) | ❌ | ❌ |
| **100+ Key Bulk Import (JSON / CSV / `.env` / Folder)** | ✅ (4 modes) | ❌ | Config JSON only |
| **Native HA `conversation` + `ai_task` (Vision/JSON)** | ✅ | Fragmented | ❌ |
| **Frigate & Camera Vision Timeline + Alerts** | ✅ | Separate add-ons | ❌ |
| **Native WhatsApp Bridge Studio Connector** | ✅ | Custom scripts | ❌ |
| **Raspberry Pi 5 Passive-First Health Checks** | ✅ | N/A | Probes aggressively |

---

## Architecture

<p align="center">
  <img src="docs/architecture-visual.png" alt="FreeAI Manager Architecture" width="100%" />
</p>

```mermaid
flowchart LR
    subgraph Providers["Global AI Providers"]
        FREE["Free Tier Pool\nGemini · Groq · Cerebras\nOpenRouter · Mistral · NIM"]
        PAID["Paid APIs\nOpenAI · Anthropic\nDeepSeek · xAI"]
        LOCAL["Local LAN\nOllama · LiteLLM · Custom"]
    end

    subgraph Hub["FreeAI Manager Add-on (Pi 5)"]
        GW["Gateway Router\n/v1/chat/completions\n/v1/messages · /v1/embeddings"]
        VAULT["AES-256-GCM Vault\nSQLite WAL · Hybrid Health"]
        POOLS["Task Pools\nassist_fast · vision\nagent_smart · ai_task"]
        UI["Ingress UI (EN / ES)\nCatalog · Bulk Import · Playground"]
    end

    subgraph HA["Home Assistant Ecosystem"]
        CONV["Assist & Voice Satellites\n(ConversationEntity)"]
        TASK["Automations & Vision\n(AITaskEntity)"]
        SENS["Diagnostic Sensors\n(/api/ha/bootstrap)"]
        EXT["Connected Stack\nFrigate · WhatsApp Bridge\nHA Notify · Webhooks · OpenCode"]
    end

    FREE --> GW
    PAID --> GW
    LOCAL --> GW
    VAULT --- GW
    GW --- POOLS
    UI --- VAULT
    GW --> CONV
    GW --> TASK
    VAULT --> SENS
    GW --> EXT
```

---

## Curated Global Free Providers (1-Click `Get Key ↗`)

Every provider in the built-in catalog links straight to its API key console — no hunting through dashboards.

| Provider | Vision | Tools | Auth | API Key |
| :--- | :---: | :---: | :--- | :---: |
| **Google AI Studio (Gemini)** | ✅ | ✅ | Google | [Get Key ↗](https://aistudio.google.com/apikey) |
| **Groq** | ✅ | ✅ | Google / GitHub / Email | [Get Key ↗](https://console.groq.com/keys) |
| **Cerebras** | — | ✅ | Google / GitHub / Email | [Get Key ↗](https://cloud.cerebras.ai/) |
| **OpenRouter** (`:free`) | ✅ | ✅ | Google / GitHub / Email | [Get Key ↗](https://openrouter.ai/settings/keys) |
| **Mistral AI** | ✅ | ✅ | Google / GitHub / Email | [Get Key ↗](https://console.mistral.ai/api-keys) |
| **GitHub Models** | ✅ | ✅ | GitHub | [Get Key ↗](https://github.com/settings/tokens) |
| **NVIDIA NIM** | ✅ | ✅ | Email / Google | [Get Key ↗](https://build.nvidia.com/settings/api-keys) |
| **Cohere** | — | ✅ | Google / GitHub / Email | [Get Key ↗](https://dashboard.cohere.com/api-keys) |
| **Hugging Face Router** | ✅ | ✅ | Email / Google / GitHub | [Get Key ↗](https://huggingface.co/settings/tokens) |
| **SambaNova Cloud** | ✅ | ✅ | Google / GitHub / Email | [Get Key ↗](https://cloud.sambanova.ai/apis) |
| **Cloudflare Workers AI** | ✅ | ✅ | Google / GitHub / Email | [Get Key ↗](https://dash.cloudflare.com/profile/api-tokens) |
| **Chutes AI** | ✅ | ✅ | Email / Google / GitHub | [Get Key ↗](https://chutes.ai/app/api) |

> [!TIP]
> **Anti-China Friction Filter (Enabled by Default):** 25 mainland-gated providers and domains requiring **WeChat, Alipay, `+86` phone verification, or China KYC** are automatically hidden in the catalog and blocked during bulk imports. Paid global APIs (OpenAI, Anthropic, DeepSeek Global, xAI, Together, Fireworks) and local engines (Ollama, LiteLLM, Custom) live in their own clean tabs.

Live model metadata (`vision`, `tools`, `context_window`, free pricing) is automatically enriched from **`models.dev`** and each provider's `/v1/models` endpoint, backed by a daily GitHub Actions [catalog radar](scripts/catalog_radar.py).

---

## Import Hundreds of Keys in Seconds (FreeLLMAPI Drop-In)

Migrating from **FreeLLMAPI** or managing a large pool of keys? FreeAI Manager includes a **4-channel Bulk Importer** with dry-run preview and **SHA-256 deduplication**:

1. **Paste Text / JSON:** Paste FreeLLMAPI configs, generic JSON, CSV, `.env` lines, or raw keys (one per line).
2. **Upload Files:** Drop one or dozens of `.json`, `.env`, `.csv`, or `.txt` files at once.
3. **Select Folder (Browser):** Recursively scan a local folder via `webkitdirectory`.
4. **HA `/share` Folder Scan:** Place files in `/share/freeai_manager/import/`, preview everything, and optionally **delete scanned files after importing** so no plaintext keys linger on disk.

- **Auto-detection:** Recognizes `.env` variable names and prefixes (`gsk_`, `AIza`, `sk-or-`, `nvapi-`, `csk-`, `hf_`, `github_pat_`, `ghp_`, `sk-ant-`, `sk-proj-`, `xai-`).
- **Declarative Startup:** Also supports boot-time idempotent imports via `FREEAI_CONFIG_PATH` / `FREEAI_CONFIG_JSON`.
- **Encrypted Backups:** Export as FreeLLMAPI-compatible JSON or **AES-256-GCM passphrase-encrypted backup** (including custom pools and assistants).

```json
{
  "keys": [
    { "platform": "groq", "key": "gsk_your_key_here", "label": "main-fast" },
    { "platform": "google", "key": "AIza_your_key_here", "label": "gemini-vision" },
    { "platform": "ollama", "baseUrl": "http://192.168.1.50:11434/v1", "key": "", "label": "lan" }
  ],
  "routing": { "strategy": "balanced" }
}
```

---

## Built for Raspberry Pi 5

- **Prebuilt multi-arch GHCR images** (`ghcr.io/dariogemi/freeai-manager-aarch64` & `-amd64`) — installs in seconds with zero on-device Node/Docker compilation.
- **Lean footprint (~70 MB RAM idle):** FastAPI + `httpx` + SQLite in **WAL mode** with automatic request log retention (default 14 days).
- **Passive-first health checks:** Updates key health, latency EMA, and backoff cooldowns from real traffic. Background probes only validate newly imported or cooldown-expired keys, rate-limited per provider (`>= 1 req/s`) so your Pi and free quotas stay cool.

---

## 1-Minute Installation

### 1. Home Assistant App (Add-on)
Click the badge below, or go to **Settings → Apps → App Store → ⋮ → Repositories** and add `https://github.com/dariogemi/freeai-manager`:

[![Add Add-on Repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdariogemi%2Ffreeai-manager)

1. Install **FreeAI Manager**, toggle **Show in sidebar**, and click **Start**.
2. Open **FreeAI Manager** from the sidebar via Ingress and add keys (or import your FreeLLMAPI JSON).

### 2. Companion Integration (HACS)
Click the badge below, or open **HACS → ⋮ → Custom repositories** and add `https://github.com/dariogemi/freeai-manager` as category **Integration**:

[![Open HACS Repository in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dariogemi&repository=freeai-manager&category=integration)

1. Download **FreeAI Manager** and restart Home Assistant.
2. Go to **Settings → Devices & Services → Add Integration → FreeAI Manager**.
3. It auto-detects `http://local-freeai-manager:8099` and immediately exposes:
   - **`conversation.*`** entities for every assistant created in the UI (ready for Assist & voice satellites)
   - **`ai_task.*`** entity with structured JSON and camera image attachment support
   - **`freeai_manager.analyze_camera`** service action to analyze camera snapshots from automations with optional structured response
   - **5 diagnostic sensors** (active, healthy, cooldown keys, 24h requests, average latency)

---

## Companion Ecosystem & Phase 2 Features (Shipped in `v0.4.0`)

FreeAI Manager pairs natively with the rest of your Home Assistant stack:

- **[WhatsApp Bridge Studio](https://github.com/dariogemi/ha-whatsapp-bridge-app)** *(shipped in `v0.4.0`)*: Send AI-analyzed camera alerts with resized snapshots straight to WhatsApp chats/groups, and chat with your Home Assistant assistant via an allowlisted `!ai` multimodal bot (text and images).
- **Frigate & Camera Vision Rules** *(shipped in `v0.4.0`)*: Auto-discovers HA `camera.*` entities and Frigate cameras, polls Frigate events with deduplication, resizes frames with Pillow (`1024px` max), enforces Pi 5 concurrency/cooldown/schedule limits, and stores a filterable Visual Timeline.
- **Smart Alerts Engine** *(shipped in `v0.4.0`)*: Severity-, schedule-, and cooldown-aware routing to WhatsApp, Home Assistant Notify (`persistent_notification` / `notify.*`), and Webhooks.
- **Unified STT / TTS** *(roadmap)*: Centralize audio transcription for voice notes and local/cloud speech synthesis.

---

## Development & Contributing

```bash
# Backend tests (FastAPI + SQLite WAL + Failover + Importer)
cd freeai_manager/backend
python -m venv ../../.venv
pip install -r requirements.txt -r requirements-dev.txt
pytest -v

# Frontend build (React + Vite + Tailwind, Ingress-ready)
cd freeai_manager/frontend
npm install
npx tsc --noEmit
npm run build
```

PRs for new `global_easy` free providers (no WeChat/`+86`), translations, and Phase 2 modules are warmly welcome!

## License

Released under the [MIT License](LICENSE) © 2026 Dario Gemi.
