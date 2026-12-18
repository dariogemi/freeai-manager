# FreeAI Manager

**FreeAI Manager** is an open-source, Raspberry Pi 5-friendly **Home Assistant App (Add-on) + HACS Custom Integration** that unifies all your free, paid, and local AI providers behind a single intuitive dashboard and OpenAI/Anthropic-compatible gateway.

> Built for the Home Assistant community to replace scattered LLM integrations with one simple, reliable hub.

## Phase 1 Features (Available Now)

- **Multi-Provider AI Gateway & Automatic Failover**
  - AES-256-GCM encrypted key vault stored in lightweight SQLite (WAL mode).
  - OpenAI-compatible (`/v1/chat/completions`, `/v1/models`, `/v1/embeddings`) and Anthropic-compatible (`/v1/messages`) endpoints.
  - Transparent failover on HTTP `429`, `5xx`, `401/403`, and timeouts with exponential backoff.
  - Hybrid **Pi 5-friendly health checker**: passive updates from real traffic + rate-limited background probe queue for new/recovering keys (never hammers dozens of healthy keys every few minutes).
- **Curated Global Catalog with Direct `↗` Links & Anti-China Filter**
  - Built-in catalog of easy global free-tier providers (Google AI Studio, Groq, Cerebras, OpenRouter, Mistral, GitHub Models, NVIDIA NIM, Cohere, Hugging Face Router, SambaNova, Cloudflare Workers AI, Chutes), plus Paid and Local (Ollama, LiteLLM, Custom).
  - Every provider card includes a direct **`Get Key ↗`** button linking straight to its API key console.
  - Strictly hides providers gated behind WeChat, Alipay, `+86` phone verification, or mainland China KYC by default.
  - Refreshes capabilities (`vision`, `tools`, `context_window`, `free`) via `models.dev` and live `/models` discovery.
- **Bulk Key Importer & Exporter (FreeLLMAPI Compatible)**
  - **FreeLLMAPI JSON** (`keys`, `routing`, `models`) supported both via UI and declarative startup (`FREEAI_CONFIG_PATH` / `FREEAI_CONFIG_JSON`).
  - **4 import modes**: Paste text/JSON/CSV/`.env`, Upload multiple files, Browser folder picker (`webkitdirectory`), and Home Assistant `/share/freeai_manager/import/` folder scan with optional **delete files after import**.
  - Auto-detection by `.env` variable names and key prefixes (`gsk_`, `AIza`, `sk-or-`, `nvapi-`, `csk-`, `hf_`, `github_pat_`, `ghp_`, `sk-ant-`, `sk-proj-`, `xai-`).
  - **Dry-run preview** with SHA-256 deduplication, bulk provider assignment for unknown keys, and anti-China blocking before anything is saved.
  - Export as FreeLLMAPI-compatible JSON or **AES-256-GCM passphrase-encrypted backup**.
- **HA Task Pools & Visual Assistants**
  - Preconfigured pools: `auto`, `auto:assist_fast` (low latency + tools), `auto:vision` (multimodal), `auto:agent_smart`, and `auto:ai_task` (JSON).
  - Create custom pools and assistants directly from the Ingress UI (`EN` / `ES` bilingual).
- **Companion HACS Integration (`freeai_manager`)**
  - Auto-detects the local add-on (`http://local-freeai-manager:8099`).
  - Registers modern `conversation` entities (one per assistant for Home Assistant Assist & voice satellites), a modern `ai_task` entity (text, structured JSON, and image attachments), and diagnostic sensors.

## Roadmap (Phase 2)

- **Cameras & Vision Rules**: Direct Frigate (MQTT/API) and `camera.*` integration with Pillow resizing, concurrency cap for Raspberry Pi 5, and timeline view.
- **Smart Alerts Engine**: Presence/schedule/cooldown-aware filtering across HA Notify, TTS, and **WhatsApp Bridge Studio**.
- **WhatsApp Bridge Studio Integration**: Outbound camera alerts with snapshots and bidirectional bot (text, voice notes, images) with sender allowlist and confirmation for critical actions — natively connecting with [ha-whatsapp-bridge-app](https://github.com/dariogemi/ha-whatsapp-bridge-app).

## Installation

### 1. Home Assistant App (Add-on)
1. Go to **Settings → Add-ons → Add-on Store → ⋮ → Repositories**.
2. Add this repository URL: `https://github.com/dariogemi/freeai-manager`.
3. Install and start **FreeAI Manager**, then open it from the sidebar via Ingress.

> Prebuilt multi-arch Docker images (`aarch64` / `amd64`) are published to GHCR (`ghcr.io/dariogemi/freeai-manager-{arch}`) for fast Raspberry Pi 5 installs without local compiling.

### 2. Companion Integration (HACS)
1. Open **HACS → Custom repositories** and add `https://github.com/dariogemi/freeai-manager` as category **Integration**.
2. Install **FreeAI Manager** and restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration → FreeAI Manager** (auto-detects `http://local-freeai-manager:8099`).

## Development & Local Testing

### Backend
```bash
cd freeai_manager/backend
python -m venv ../../.venv
pip install -r requirements.txt -r requirements-dev.txt
pytest -v
```

### Frontend
```bash
cd freeai_manager/frontend
npm install
npx tsc --noEmit
npm run build
```

## License

MIT
