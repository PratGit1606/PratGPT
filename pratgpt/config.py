import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
PERMITTED_USERS = [u.strip() for u in os.environ.get("PERMITTED_USERS", "PrathamHegde16").split(",")]
DB_PATH = os.environ.get("DB_PATH", "pratgpt.db")
ROUTER_MODEL = "claude-haiku-4-5-20251001"
RESEARCH_MODEL = "claude-sonnet-4-6"

GMAIL_CLIENT_ID = os.environ.get("GMAIL_CLIENT_ID", "")
GMAIL_CLIENT_SECRET = os.environ.get("GMAIL_CLIENT_SECRET", "")
GMAIL_TOKEN_PATH = os.environ.get("GMAIL_TOKEN_PATH", "gmail_token.json")
