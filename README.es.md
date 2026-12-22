<div align="center">
  <img src="docs/hero-banner.png" alt="FreeAI Manager para Home Assistant" width="100%" />
  <h1>FreeAI Manager</h1>
  <p>
    <strong>El Gateway y Hub de IA Multi-Proveedor Todo-en-Uno para Home Assistant</strong><br />
    LLMs Gratis, Pagos y Locales · Failover Automático 429 · Importación Masiva (100+ Keys) · Cero Fricción WeChat/+86 · Optimizado para Raspberry Pi 5
  </p>
  <p>
    <a href="https://github.com/dariogemi/freeai-manager/actions/workflows/ci.yml">
      <img src="https://img.shields.io/github/actions/workflow/status/dariogemi/freeai-manager/ci.yml?style=for-the-badge&label=CI" alt="Estado CI" />
    </a>
    <a href="https://github.com/dariogemi/freeai-manager/actions/workflows/build-addon.yml">
      <img src="https://img.shields.io/github/actions/workflow/status/dariogemi/freeai-manager/build-addon.yml?style=for-the-badge&label=Docker%20GHCR" alt="Estado Docker GHCR" />
    </a>
    <img src="https://img.shields.io/badge/Pi%205%20Ready-~70%20MB%20RAM-34d399?style=for-the-badge" alt="Listo para Pi 5 ~70 MB RAM" />
    <img src="https://img.shields.io/badge/Arch-aarch64%20%7C%20amd64-38bdf8?style=for-the-badge" alt="Arquitecturas aarch64 amd64" />
    <img src="https://img.shields.io/badge/UI-EN%20%7C%20ES-a78bfa?style=for-the-badge" alt="Idiomas UI EN ES" />
    <img src="https://img.shields.io/badge/License-MIT-gold?style=for-the-badge" alt="Licencia MIT" />
  </p>
  <p>
    <a href="https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdariogemi%2Ffreeai-manager">
      <img src="https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg" alt="Agregar Repositorio de Apps a Home Assistant" />
    </a>
    &nbsp;
    <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=dariogemi&repository=freeai-manager&category=integration">
      <img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Abrir Repositorio HACS en Home Assistant" />
    </a>
  </p>
  <p>
    <a href="README.md">English</a> · <strong>Español</strong> · <a href="freeai_manager/DOCS.md">Docs de la App</a> · <a href="freeai_manager/CHANGELOG.md">Changelog</a>
  </p>
</div>

---

## Dos piezas en un solo repositorio (la misma URL para App + HACS)

**FreeAI Manager** incluye ambos componentes en un único repositorio comunitario para que tengas toda la IA de Home Assistant unificada en menos de dos minutos:

1. **App (Add-on) de Home Assistant** *(Ajustes → Apps → Tienda de Apps)*: Gateway liviano en FastAPI + SQLite (WAL) con imágenes multi-arch precompiladas en GHCR (`aarch64` / `amd64`), bóveda cifrada AES-256-GCM, APIs compatibles con OpenAI y Anthropic, catálogo global curado, importador masivo y panel web en Ingress (`EN` / `ES`).
2. **Integración HACS (`freeai_manager`)** *(HACS → Integraciones, misma URL)*: Autodetecta la App en marcha y registra entidades nativas de **`conversation`** (una por cada asistente que crees en la UI), **`ai_task`** (texto, JSON estructurado e imágenes adjuntas) y sensores de diagnóstico.

---

## ¿Por qué FreeAI Manager?

Olvidate de tener diez integraciones de IA repartidas, cuotas gratuitas vencidas y archivos YAML difíciles de mantener.

| Característica | FreeAI Manager | Integraciones sueltas en HA | FreeLLMAPI externo |
| :--- | :---: | :---: | :---: |
| **Bóveda cifrada AES-256-GCM multi-key** | ✅ | ❌ | ✅ |
| **Failover automático ante `429` / `5xx`** | ✅ | ❌ | ✅ |
| **Catálogo curado con links directos `Obtener Key ↗`** | ✅ | ❌ | Parcial |
| **Filtro anti-China (`WeChat` / `+86`) por defecto** | ✅ (25 bloqueados) | ❌ | ❌ |
| **Importación masiva 100+ keys (JSON / CSV / `.env` / Carpeta)** | ✅ (4 modos) | ❌ | Solo JSON config |
| **Entidades nativas HA `conversation` + `ai_task` (Visión/JSON)** | ✅ | Fragmentado | ❌ |
| **Visión de Cámaras Frigate + Timeline + Alertas** | ✅ | Add-ons sueltos | ❌ |
| **Conector Nativo WhatsApp Bridge Studio** | ✅ | Scripts propios | ❌ |
| **Health checks pasivos amigables con Raspberry Pi 5** | ✅ | N/A | Sondeo agresivo |

---

## Arquitectura

<p align="center">
  <img src="docs/architecture-visual.png" alt="Arquitectura de FreeAI Manager" width="100%" />
</p>

```mermaid
flowchart LR
    subgraph Providers["Proveedores de IA Globales"]
        FREE["Pool Gratuito\nGemini · Groq · Cerebras\nOpenRouter · Mistral · NIM"]
        PAID["APIs Pagas\nOpenAI · Anthropic\nDeepSeek · xAI"]
        LOCAL["LAN Local\nOllama · LiteLLM · Custom"]
    end

    subgraph Hub["App FreeAI Manager (Pi 5)"]
        GW["Router Gateway\n/v1/chat/completions\n/v1/messages · /v1/embeddings"]
        VAULT["Bóveda AES-256-GCM\nSQLite WAL · Salud Híbrida"]
        POOLS["Pools por Tarea\nassist_fast · vision\nagent_smart · ai_task"]
        UI["UI Ingress (EN / ES)\nCatálogo · Importador · Playground"]
    end

    subgraph HA["Ecosistema Home Assistant"]
        CONV["Assist y Satélites de Voz\n(ConversationEntity)"]
        TASK["Automatizaciones y Visión\n(AITaskEntity)"]
        SENS["Sensores de Diagnóstico\n(/api/ha/bootstrap)"]
        EXT["Stack Conectado\nFrigate · WhatsApp Bridge\nHA Notify · Webhooks · OpenCode"]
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

## Proveedores Globales Gratuitos (`Obtener Key ↗`)

Cada tarjeta del catálogo enlaza directamente a la consola donde se crea la API key.

| Proveedor | Visión | Tools | Acceso | API Key |
| :--- | :---: | :---: | :--- | :---: |
| **Google AI Studio (Gemini)** | ✅ | ✅ | Google | [Obtener Key ↗](https://aistudio.google.com/apikey) |
| **Groq** | ✅ | ✅ | Google / GitHub / Email | [Obtener Key ↗](https://console.groq.com/keys) |
| **Cerebras** | — | ✅ | Google / GitHub / Email | [Obtener Key ↗](https://cloud.cerebras.ai/) |
| **OpenRouter** (`:free`) | ✅ | ✅ | Google / GitHub / Email | [Obtener Key ↗](https://openrouter.ai/settings/keys) |
| **Mistral AI** | ✅ | ✅ | Google / GitHub / Email | [Obtener Key ↗](https://console.mistral.ai/api-keys) |
| **GitHub Models** | ✅ | ✅ | GitHub | [Obtener Key ↗](https://github.com/settings/tokens) |
| **NVIDIA NIM** | ✅ | ✅ | Email / Google | [Obtener Key ↗](https://build.nvidia.com/settings/api-keys) |
| **Cohere** | — | ✅ | Google / GitHub / Email | [Obtener Key ↗](https://dashboard.cohere.com/api-keys) |
| **Hugging Face Router** | ✅ | ✅ | Email / Google / GitHub | [Obtener Key ↗](https://huggingface.co/settings/tokens) |
| **SambaNova Cloud** | ✅ | ✅ | Google / GitHub / Email | [Obtener Key ↗](https://cloud.sambanova.ai/apis) |
| **Cloudflare Workers AI** | ✅ | ✅ | Google / GitHub / Email | [Obtener Key ↗](https://dash.cloudflare.com/profile/api-tokens) |
| **Chutes AI** | ✅ | ✅ | Email / Google / GitHub | [Obtener Key ↗](https://chutes.ai/app/api) |

> [!TIP]
> **Filtro Anti-China activo por defecto:** 25 proveedores y dominios que exigen **WeChat, Alipay, SMS `+86` o KYC chino** quedan ocultos en el catálogo y bloqueados en la importación masiva. Las APIs pagas globales (OpenAI, Anthropic, DeepSeek Global, xAI, Together, Fireworks) y locales (Ollama, LiteLLM, Custom) tienen sus propias pestañas limpias.

Los metadatos (`visión`, `tools`, `context_window`, gratuidad) se enriquecen automáticamente con **`models.dev`** y descubrimiento `/v1/models` en vivo, más un [radar diario](scripts/catalog_radar.py) en GitHub Actions.

---

## Importá cientos de keys en segundos (compatible con FreeLLMAPI)

¿Ya venís de **FreeLLMAPI** o manejás decenas/cientos de keys? FreeAI Manager incluye un **importador masivo de 4 canales** con vista previa (*dry-run*) y **deduplicación SHA-256**:

1. **Pegar Texto / JSON:** Configuraciones de FreeLLMAPI, JSON genérico, CSV, `.env` o listas crudas (una key por línea).
2. **Subir Archivos:** Uno o decenas de `.json`, `.env`, `.csv` o `.txt` en lote.
3. **Elegir Carpeta (Navegador):** Escaneo recursivo local usando `webkitdirectory`.
4. **Carpeta `/share` de Home Assistant:** Dejá archivos en `/share/freeai_manager/import/`, revisá la vista previa y activá **Eliminar archivos tras importar** para no dejar keys en texto plano en disco.

- **Auto-detección:** Reconoce variables `.env` y prefijos (`gsk_`, `AIza`, `sk-or-`, `nvapi-`, `csk-`, `hf_`, `github_pat_`, `ghp_`, `sk-ant-`, `sk-proj-`, `xai-`).
- **Arranque declarativo:** También soporta importación idempotente al iniciar vía `FREEAI_CONFIG_PATH` / `FREEAI_CONFIG_JSON`.
- **Backups cifrados:** Exportación JSON compatible con FreeLLMAPI o **backup cifrado AES-256-GCM con contraseña** (incluye pools y asistentes).

```json
{
  "keys": [
    { "platform": "groq", "key": "gsk_tu_key_aqui", "label": "principal-rapida" },
    { "platform": "google", "key": "AIza_tu_key_aqui", "label": "gemini-vision" },
    { "platform": "ollama", "baseUrl": "http://192.168.1.50:11434/v1", "key": "", "label": "lan" }
  ],
  "routing": { "strategy": "balanced" }
}
```

---

## Pensado para Raspberry Pi 5

- **Imágenes multi-arch precompiladas en GHCR** (`ghcr.io/dariogemi/freeai-manager-aarch64` y `-amd64`): instalación en segundos sin compilar en la Pi.
- **Consumo muy bajo (~70 MB RAM en reposo):** FastAPI + `httpx` + SQLite en modo **WAL** con purga automática de logs (14 días por defecto).
- **Health checks pasivos:** Actualiza salud, latencia EMA y cooldowns con el tráfico real. Los probes en segundo plano solo validan keys nuevas o cuyo cooldown venció, con límite de tasa por proveedor (`>= 1 req/s`).

---

## Instalación en 1 minuto

### 1. App (Add-on) de Home Assistant
Tocá el botón o agregá `https://github.com/dariogemi/freeai-manager` en **Ajustes → Apps → Tienda de Apps → ⋮ → Repositorios**:

[![Agregar Repositorio de Apps a Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fdariogemi%2Ffreeai-manager)

1. Instalá **FreeAI Manager**, activá **Mostrar en la barra lateral** e inicialo.
2. Abrilo desde la barra lateral (Ingress) y agregá tus keys o importá tu JSON de FreeLLMAPI.

### 2. Integración compañera (HACS)
Tocá el botón o agregá `https://github.com/dariogemi/freeai-manager` (categoría **Integración**) en **HACS → ⋮ → Repositorios personalizados**:

[![Abrir Repositorio HACS en Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dariogemi&repository=freeai-manager&category=integration)

1. Descargá **FreeAI Manager** y reiniciá Home Assistant.
2. Andá a **Ajustes → Dispositivos y servicios → Añadir integración → FreeAI Manager**.
3. Detecta automáticamente `http://local-freeai-manager:8099` y crea:
   - Entidades **`conversation.*`** para cada asistente creado en la UI (listas para Assist y satélites de voz)
   - Entidad **`ai_task.*`** con soporte de JSON estructurado e imágenes adjuntas
   - Acción **`freeai_manager.analyze_camera`** para analizar snapshots de cámaras desde automatizaciones con respuesta estructurada opcional
   - **5 sensores de diagnóstico** (keys activas, saludables, cooldown, peticiones 24h y latencia promedio)

---

## Ecosistema y Funciones de Fase 2 (Disponible en `v0.4.0`)

FreeAI Manager se integra de forma nativa con toda tu suite de Home Assistant:

- **[WhatsApp Bridge Studio](https://github.com/dariogemi/ha-whatsapp-bridge-app)** *(disponible en `v0.4.0`)*: Alertas de cámaras con snapshot redimensionado directo a chats/grupos de WhatsApp y bot multimodal bidireccional (`!ai`) con lista blanca de remitentes segura por defecto.
- **Frigate y Reglas de Visión** *(disponible en `v0.4.0`)*: Autodetección de cámaras `camera.*` de HA y Frigate, polling de eventos con deduplicación, redimensionamiento con Pillow (`1024px`), límite de concurrencia para Pi 5, horarios/cooldowns y Timeline Visual filtrable.
- **Motor de Alertas Inteligentes** *(disponible en `v0.4.0`)*: Enrutamiento por severidad, horario y cooldown hacia WhatsApp, HA Notify (`persistent_notification` / `notify.*`) y Webhooks.
- **STT / TTS unificado** *(próximamente)*: Transcripción de notas de voz y síntesis de voz centralizadas.

---

## Desarrollo y Licencia

```bash
# Tests del backend
cd freeai_manager/backend
python -m venv ../../.venv
pip install -r requirements.txt -r requirements-dev.txt
pytest -v

# Build del frontend (Ingress)
cd freeai_manager/frontend
npm install
npx tsc --noEmit
npm run build
```

Publicado bajo [Licencia MIT](LICENSE) © 2026 Dario Gemi.
