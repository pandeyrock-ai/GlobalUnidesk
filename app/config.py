import os
from dotenv import load_dotenv

load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


WHATSAPP_TOKEN = env("WHATSAPP_TOKEN")
WHATSAPP_PHONE_NUMBER_ID = env("WHATSAPP_PHONE_NUMBER_ID")
WHATSAPP_APP_SECRET = env("WHATSAPP_APP_SECRET")
WHATSAPP_VERIFY_TOKEN = env("WHATSAPP_VERIFY_TOKEN")
GRAPH_API_VERSION = env("GRAPH_API_VERSION", "v25.0")

OPENROUTER_API_KEY = env("OPENROUTER_API_KEY")
OPENROUTER_MODEL = env("OPENROUTER_MODEL", "anthropic/claude-sonnet-4.5")

CALCOM_API_KEY = env("CALCOM_API_KEY")
CALCOM_EVENT_TYPE_ID = env("CALCOM_EVENT_TYPE_ID")
TIMEZONE = env("TIMEZONE", "Asia/Kolkata")

OWNER_WHATSAPP_NUMBER = env("OWNER_WHATSAPP_NUMBER")
DB_PATH = env("DB_PATH", "data/agent.db")
KNOWLEDGE_PATH = env("KNOWLEDGE_PATH", "knowledge/business.md")
HISTORY_TURNS = int(env("HISTORY_TURNS", "20"))
