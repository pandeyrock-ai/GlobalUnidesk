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

OWNER_WHATSAPP_NUMBER = env("OWNER_WHATSAPP_NUMBER").lstrip("+")
DB_PATH = env("DB_PATH", "data/agent.db")
KNOWLEDGE_PATH = env("KNOWLEDGE_PATH", "knowledge/business.md")
HISTORY_TURNS = int(env("HISTORY_TURNS", "20"))
MESSAGES_PATH = env("MESSAGES_PATH", "knowledge/messages.json")

# Noida office hours, in TIMEZONE. Closed dates: comma-separated YYYY-MM-DD.
OFFICE_DAYS = {d.strip().lower() for d in env("OFFICE_DAYS", "mon,tue,wed,thu,fri,sat").split(",") if d.strip()}
OFFICE_OPEN = env("OFFICE_OPEN", "10:00")
OFFICE_CLOSE = env("OFFICE_CLOSE", "18:00")
OFFICE_CLOSED_DATES = {d.strip() for d in env("OFFICE_CLOSED_DATES").split(",") if d.strip()}
BOOKING_URL = env("BOOKING_URL")  # leave empty until the booking page is live

# Optional: email a handoff alert when WhatsApp cannot deliver it to the owner's number.
RESEND_API_KEY = env("RESEND_API_KEY")
ALERT_EMAIL_TO = env("ALERT_EMAIL_TO")
ALERT_EMAIL_FROM = env("ALERT_EMAIL_FROM")
