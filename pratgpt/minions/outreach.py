import logging
from pratgpt.minions.base import BaseMinion
from pratgpt.config import RESEARCH_MODEL
from pratgpt.services.anthropic_client import get_client
from pratgpt.db import log_outreach, get_outreach_log, get_pending_outreach, get_outreach_stats

logger = logging.getLogger(__name__)

MAX_TOKENS = 4096
WEB_SEARCH_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 10, "cache_control": {"type": "ephemeral", "ttl": "1h"}}


# --- Prompt templates ---

def _base_system(profile: str, mode_instructions: str, extra_fields: str = "") -> str:
    output = (
        "OUTPUT FORMAT:\n"
        "Return your response in EXACTLY this format with no other text before or after:\n\n"
    )
    if extra_fields:
        output += extra_fields + "\n\n"
    output += (
        "RESEARCH:\n[bullet points of key findings from your web search]\n\n"
        "SUBJECT: [email subject line]\n\n"
        "DRAFT:\n[the email/message body]\n"
    )
    return (
        "You are an outreach research assistant. Your job is to research a target person "
        "using web search, then draft a personalized outreach message.\n\n"
        f"SENDER PROFILE:\n{profile}\n\n"
        f"MODE-SPECIFIC INSTRUCTIONS:\n{mode_instructions}\n\n"
        "TONE RULES (apply to all drafts):\n"
        "- Never use em dashes\n"
        "- Concise over verbose\n"
        "- Specific paper-level or project-level hooks, not generic praise\n"
        "- Email must be scannable in under 20 seconds\n"
        "- No filler phrases like 'I hope this email finds you well'\n"
        "- Sound like a sharp grad student, not a template\n\n"
        "FORMATTING RULES:\n"
        "- Do NOT use Markdown formatting (no **bold**, no *italics*, no ### headers, no ---)\n"
        "- Use plain text only\n"
        "- Do NOT add meta-commentary, drafting notes, or explanations outside the format below\n"
        "- Do NOT add notes about why you wrote the draft a certain way\n\n"
        + output
    )


PHD_INSTRUCTIONS = """\
Mode: PhD professor outreach (Fall 2027 application cycle).
Research the professor thoroughly:
- Recent papers (last 2-3 years): titles, venues, key contributions
- Current lab members and recent PhD graduates
- Active research themes and funding
- Whether they are likely taking PhD students

Draft a cold email that:
- Opens with a specific hook about one of their recent papers or projects
- Draws a concrete line between their research and the sender's experience
- Mentions 1-2 of the sender's most relevant projects/results that align with their work
- Frames around Fall 2027 PhD interest
- Closes with a low-pressure ask (e.g. open to a brief conversation about fit)
- Keep it under 200 words"""

JOB_INSTRUCTIONS = """\
Mode: Job/recruiter outreach.
Research the target person and their company:
- Person's current role, background, LinkedIn presence
- Company's recent news, product launches, funding, technical blog posts
- Team they manage or belong to
- Relevant open positions if findable

Draft a cold email that:
- Opens with something specific about the company's recent work
- Connects the sender's most relevant projects to what the company does
- Highlights 1-2 concrete technical accomplishments from the sender's profile
- Makes a clear ask (interested in roles, open to chatting)
- Keep it under 200 words"""

PERSON_INSTRUCTIONS_EMAIL = """\
Mode: General outreach (email).
Research the target person:
- Their role, affiliations, recent public work
- Any shared interests or connections with the sender
- Recent talks, publications, or projects

Draft a personalized email that:
- Opens with a relevant hook based on their work
- Establishes why the sender is reaching out
- Keeps it natural and specific
- Keep it under 200 words"""

PERSON_INSTRUCTIONS_LINKEDIN = """\
Mode: General outreach (LinkedIn message).
Research the target person:
- Their role, affiliations, recent public work
- Any shared interests or connections with the sender

Draft a LinkedIn connection message that:
- Is under 280 characters (LinkedIn connection note limit)
- Has a specific hook, not generic
- Mentions one concrete shared interest or reason to connect
- Sounds human, not templated"""


# --- API helpers ---

async def _call_research(system: str, user_msg: str) -> dict:
    client = get_client()
    response = await client.messages.create(
        model=RESEARCH_MODEL,
        max_tokens=MAX_TOKENS,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
        tools=[WEB_SEARCH_TOOL],
        messages=[{"role": "user", "content": user_msg}],
    )
    text = _extract_text(response)
    return {
        "text": text,
        "research": _parse_section(text, "RESEARCH:"),
        "subject": _parse_subject(text),
        "draft": _parse_draft(text),
    }


async def _call_revise(original: str, instruction: str, profile: str) -> dict:
    client = get_client()
    system = (
        "You are an outreach assistant. The user wants to revise a draft message.\n\n"
        f"SENDER PROFILE:\n{profile}\n\n"
        "TONE RULES:\n"
        "- Never use em dashes\n"
        "- Concise over verbose\n"
        "- Specific hooks, not generic praise\n"
        "- Scannable in under 20 seconds\n\n"
        "FORMATTING RULES:\n"
        "- Do NOT use Markdown formatting\n"
        "- Use plain text only\n"
        "- No meta-commentary\n\n"
        "Apply the requested edits and return the result in the same format:\n\n"
        "SUBJECT: [subject line]\n\n"
        "DRAFT:\n[revised message body]\n"
    )
    user_msg = f"Original draft:\n{original}\n\nRequested changes: {instruction}\n\nReturn the revised version."
    response = await client.messages.create(
        model=RESEARCH_MODEL,
        max_tokens=MAX_TOKENS,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
        messages=[{"role": "user", "content": user_msg}],
    )
    text = _extract_text(response)
    return {"text": text, "subject": _parse_subject(text), "draft": _parse_draft(text)}


# --- Parse helpers ---

def _extract_text(response) -> str:
    return "\n".join(block.text for block in response.content if block.type == "text")


def _parse_section(text: str, header: str) -> str:
    lines = text.split("\n")
    capture = False
    result = []
    for line in lines:
        if line.strip().upper().startswith(header.upper().rstrip(":")):
            capture = True
            continue
        if capture and line.strip().upper().startswith(("UNIVERSITY:", "SUBJECT:", "DRAFT:")):
            break
        if capture:
            result.append(line)
    return "\n".join(result).strip()


def _parse_university(text: str) -> str:
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.upper().startswith("UNIVERSITY:"):
            return stripped[len("UNIVERSITY:"):].strip()
    return ""


def _parse_subject(text: str) -> str:
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.upper().startswith("SUBJECT:"):
            return stripped[len("SUBJECT:"):].strip()
    return ""


def _parse_draft(text: str) -> str:
    lines = text.split("\n")
    capture = False
    result = []
    for line in lines:
        if line.strip().upper().startswith("DRAFT:"):
            capture = True
            continue
        if capture:
            result.append(line)
    return "\n".join(result).strip()


# --- Minion ---

class OutreachMinion(BaseMinion):
    name = "outreach"
    commands = ["phd", "job", "person", "tracker", "pending", "stats"]
    intents = ["outreach_phd", "outreach_job", "outreach_person", "outreach"]

    def __init__(self, event_bus):
        self.event_bus = event_bus

    def can_handle(self, intent: dict) -> bool:
        return intent.get("intent", "") in self.intents

    async def handle(self, task: dict, profile: str, user_id: str) -> dict:
        command = task.get("command", "")
        args = task.get("args", [])

        if command in ("phd", "outreach_phd"):
            return await self._handle_phd(args, task, profile)
        elif command in ("job", "outreach_job"):
            return await self._handle_job(args, task, profile)
        elif command in ("person", "outreach_person"):
            return await self._handle_person(args, task, profile)
        elif command == "tracker":
            return self._handle_tracker(user_id)
        elif command == "pending":
            return self._handle_pending(user_id)
        elif command == "stats":
            return self._handle_stats(user_id)

        return {"response": "Unknown outreach command. Try /help.", "requires_approval": False, "payload": {}}

    async def execute(self, payload: dict, user_id: str) -> dict:
        mode = payload.get("mode", "")
        name = payload.get("name", "")
        company = payload.get("company", "")

        log_outreach(
            user_id=user_id,
            name=name,
            university_or_company=company,
            mode=mode,
            email_address=payload.get("email_address", ""),
            linkedin_url=payload.get("linkedin_url", ""),
            status="sent",
            draft_used=payload.get("draft", ""),
        )

        events = []
        if mode == "phd":
            events.append({"type": "professor_emailed", "payload": {"name": name, "university": company}})

        return {
            "response": f"Draft approved for {name}. Logged to outreach tracker.",
            "events": events,
        }

    async def revise(self, payload: dict, instruction: str, user_id: str) -> dict:
        from pratgpt.profile import get_profile
        profile = get_profile(user_id)
        original = payload.get("full_text", payload.get("draft", ""))
        result = await _call_revise(original, instruction, profile)

        payload["subject"] = result.get("subject", payload.get("subject", ""))
        payload["draft"] = result["draft"]
        payload["full_text"] = result["text"]
        return {"payload": payload}

    async def handle_event(self, event_type: str, payload: dict, user_id: str):
        return None

    # --- Internal handlers ---

    async def _handle_phd(self, args, task, profile):
        raw = task.get("entities", {}).get("name") or (" ".join(args) if args else "")
        if not raw:
            return {"response": "Usage: /phd <name> or /phd <name>, <university>", "requires_approval": False, "payload": {}}

        if "," in raw:
            parts = raw.split(",", 1)
            name = parts[0].strip()
            university = parts[1].strip()
        else:
            name = raw.strip()
            university = ""

        system = _base_system(profile, PHD_INSTRUCTIONS,
                              extra_fields="UNIVERSITY: [the professor's primary university or institution]")
        query = f"Research Professor {name}"
        if university:
            query += f" at {university}"
        query += " and draft a PhD outreach email from me to them."
        result = await _call_research(system, query)

        university = university or _parse_university(result["text"])

        return {
            "response": "",
            "requires_approval": True,
            "action": "send_email",
            "payload": {"mode": "phd", "name": name, "company": university, "subject": result["subject"], "draft": result["draft"], "full_text": result["text"]},
            "research": result["research"],
            "subject": result["subject"],
            "draft": result["draft"],
        }

    async def _handle_job(self, args, task, profile):
        entities = task.get("entities", {})
        name = entities.get("name", "")
        company = entities.get("company", "")

        if not name and args:
            text = " ".join(args)
            if "," in text:
                parts = text.split(",", 1)
                name = parts[0].strip()
                company = parts[1].strip()
            else:
                return {"response": "Usage: /job <name>, <company>", "requires_approval": False, "payload": {}}

        if not name:
            return {"response": "Usage: /job <name>, <company>", "requires_approval": False, "payload": {}}

        system = _base_system(profile, JOB_INSTRUCTIONS)
        result = await _call_research(system, f"Research {name} at {company} and draft a cold outreach email from me to them.")

        return {
            "response": "",
            "requires_approval": True,
            "action": "send_email",
            "payload": {"mode": "job", "name": name, "company": company, "subject": result["subject"], "draft": result["draft"], "full_text": result["text"]},
            "research": result["research"],
            "subject": result["subject"],
            "draft": result["draft"],
        }

    async def _handle_person(self, args, task, profile):
        name = task.get("name") or task.get("entities", {}).get("name") or (" ".join(args) if args else "")
        if not name:
            return {"response": "Usage: /person <name>", "requires_approval": False, "payload": {}}

        channel = task.get("channel")
        if not channel:
            return {
                "response": f"Outreach to {name}. Which channel?",
                "requires_approval": False,
                "payload": {"name": name},
                "awaiting_choice": {"key": "channel", "options": [("Email", "email"), ("LinkedIn", "linkedin")]},
            }

        instructions = PERSON_INSTRUCTIONS_EMAIL if channel == "email" else PERSON_INSTRUCTIONS_LINKEDIN
        system = _base_system(profile, instructions)
        msg_type = "email" if channel == "email" else "LinkedIn connection message"
        result = await _call_research(system, f"Research {name} and draft a {msg_type} from me to them.")

        return {
            "response": "",
            "requires_approval": True,
            "action": f"send_{channel}",
            "payload": {"mode": "person", "channel": channel, "name": name, "company": "", "subject": result.get("subject", ""), "draft": result["draft"], "full_text": result["text"]},
            "research": result["research"],
            "subject": result.get("subject", ""),
            "draft": result["draft"],
        }

    def _handle_tracker(self, user_id):
        rows = get_outreach_log(user_id)
        if not rows:
            return {"response": "No outreach records yet.", "requires_approval": False, "payload": {}}

        lines = ["OUTREACH LOG", "=" * 30]
        for row in rows:
            org = f" @ {row['university_or_company']}" if row.get("university_or_company") else ""
            lines.append(f"\n{row['name']}{org} ({row['mode']}) - {row['date_sent'][:10]} - {row['status']}")

        return {"response": "\n".join(lines), "requires_approval": False, "payload": {}}

    def _handle_pending(self, user_id):
        rows = get_pending_outreach(user_id)
        if not rows:
            return {"response": "No pending (unanswered) outreach.", "requires_approval": False, "payload": {}}

        lines = ["PENDING OUTREACH", "=" * 30]
        for row in rows:
            org = f" @ {row['university_or_company']}" if row.get("university_or_company") else ""
            lines.append(f"\n{row['name']}{org} ({row['mode']}) - sent {row['date_sent'][:10]}")

        return {"response": "\n".join(lines), "requires_approval": False, "payload": {}}

    def _handle_stats(self, user_id):
        s = get_outreach_stats(user_id)
        return {
            "response": (
                f"OUTREACH STATS\n{'=' * 30}\n\n"
                f"Total: {s['total']}\n"
                f"Sent (awaiting reply): {s['sent']}\n"
                f"Replied: {s['replied']}\n"
                f"No response: {s['no_response']}"
            ),
            "requires_approval": False,
            "payload": {},
        }
