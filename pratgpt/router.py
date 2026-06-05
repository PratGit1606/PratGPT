import json
import logging
from pratgpt.config import ROUTER_MODEL
from pratgpt.services.anthropic_client import get_client

logger = logging.getLogger(__name__)

ROUTER_SYSTEM = """\
Classify the user's message into exactly one intent. Return ONLY valid JSON, nothing else.

Intents:
- outreach_phd: research a professor, draft PhD outreach email
- outreach_job: research a person/company for job outreach
- outreach_person: general outreach to a person
- phd_tracker: check deadlines, application status, checklist
- content: social media content drafting or management
- budget: spending, budget tracking, financial info
- general: does not match any specific category

Response format: {"intent": "<intent>", "entities": {"name": "", "company": ""}}
Only include entity values if explicitly mentioned in the message. Use empty string for missing entities."""


async def classify_intent(text: str) -> dict:
    client = get_client()
    response = await client.messages.create(
        model=ROUTER_MODEL,
        max_tokens=256,
        system=[{"type": "text", "text": ROUTER_SYSTEM, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": text}],
    )

    raw = response.content[0].text.strip()
    # Strip markdown code fences if present
    if raw.startswith("```"):
        lines = raw.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        raw = "\n".join(lines).strip()
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Router returned invalid JSON: %s", raw)
        return {"intent": "general", "entities": {}}

    if "intent" not in result:
        return {"intent": "general", "entities": {}}

    return result
