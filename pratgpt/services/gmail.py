import asyncio
import base64
import logging
import os
import threading
from email.mime.text import MIMEText
from functools import partial
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from pratgpt.config import GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_TOKEN_PATH

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
]

AUTH_PORT = 8090
REDIRECT_URI = f"http://localhost:{AUTH_PORT}"

# Holds the auth code captured by the local server
_auth_result = {"code": None, "error": None, "event": None}


def _client_config():
    return {
        "installed": {
            "client_id": GMAIL_CLIENT_ID,
            "client_secret": GMAIL_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [REDIRECT_URI],
        }
    }


class _AuthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        qs = parse_qs(urlparse(self.path).query)
        if "code" in qs:
            _auth_result["code"] = qs["code"][0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Authorization successful! You can close this tab and return to Telegram.")
        else:
            _auth_result["error"] = qs.get("error", ["unknown"])[0]
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Authorization failed. Return to Telegram and try /gmailauth again.")
        if _auth_result["event"]:
            _auth_result["event"].set()

    def log_message(self, format, *args):
        pass


def _load_creds():
    if not os.path.exists(GMAIL_TOKEN_PATH):
        return None
    creds = Credentials.from_authorized_user_file(GMAIL_TOKEN_PATH, SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(GMAIL_TOKEN_PATH, "w") as f:
            f.write(creds.to_json())
    if creds and creds.valid:
        return creds
    return None


def _save_creds(creds):
    with open(GMAIL_TOKEN_PATH, "w") as f:
        f.write(creds.to_json())


def is_authorized():
    return _load_creds() is not None


def get_auth_url():
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES, redirect_uri=REDIRECT_URI)
    auth_url, _ = flow.authorization_url(prompt="consent", access_type="offline")
    return auth_url


def start_auth_server() -> threading.Event:
    _auth_result["code"] = None
    _auth_result["error"] = None
    done_event = threading.Event()
    _auth_result["event"] = done_event

    server = HTTPServer(("localhost", AUTH_PORT), _AuthHandler)
    server.timeout = 300

    def _serve():
        server.handle_request()
        server.server_close()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    return done_event


def complete_auth() -> bool:
    code = _auth_result.get("code")
    if not code:
        logger.error("Gmail OAuth: no code received (error: %s)", _auth_result.get("error"))
        return False
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES, redirect_uri=REDIRECT_URI)
    try:
        flow.fetch_token(code=code)
        _save_creds(flow.credentials)
        return True
    except Exception as e:
        logger.error("Gmail OAuth exchange failed: %s", e)
        return False


def _get_service():
    creds = _load_creds()
    if not creds:
        raise RuntimeError("Gmail not authorized. Run /gmailauth first.")
    return build("gmail", "v1", credentials=creds)


def _send_sync(to: str, subject: str, body: str) -> dict:
    service = _get_service()
    message = MIMEText(body)
    message["to"] = to
    message["subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    return service.users().messages().send(userId="me", body={"raw": raw}).execute()


async def send_email(to: str, subject: str, body: str) -> dict:
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, partial(_send_sync, to, subject, body))
    logger.info("Gmail sent to %s (id: %s)", to, result.get("id", "?"))
    return result


def _check_replies_sync(sent_addresses: list[str], max_results: int = 20) -> list[dict]:
    service = _get_service()
    replies = []
    for addr in sent_addresses:
        query = f"from:{addr} is:unread newer_than:1d"
        try:
            result = service.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
            messages = result.get("messages", [])
            for msg_meta in messages:
                msg = service.users().messages().get(userId="me", id=msg_meta["id"], format="metadata").execute()
                headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
                replies.append({
                    "from": headers.get("from", addr),
                    "subject": headers.get("subject", ""),
                    "date": headers.get("date", ""),
                    "message_id": msg_meta["id"],
                })
        except Exception as e:
            logger.error("Gmail poll error for %s: %s", addr, e)
    return replies


async def check_replies(sent_addresses: list[str]) -> list[dict]:
    if not sent_addresses:
        return []
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, partial(_check_replies_sync, sent_addresses))
