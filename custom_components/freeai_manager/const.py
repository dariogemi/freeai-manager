"""Constants for the FreeAI Manager integration."""

DOMAIN = "freeai_manager"

CONF_BASE_URL = "base_url"
CONF_API_KEY = "api_key"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_LLM_HASS_API = "llm_hass_api"

DEFAULT_SCAN_INTERVAL = 60
DEFAULT_CANDIDATE_URLS = (
    "http://local-freeai-manager:8099",
    "http://homeassistant.local:8099",
    "http://127.0.0.1:8099",
)

PLATFORMS = ["conversation", "ai_task", "sensor"]
MAX_TOOL_ITERATIONS = 10
