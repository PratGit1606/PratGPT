import logging
from pratgpt.minions.base import BaseMinion

logger = logging.getLogger(__name__)


class ContentMinion(BaseMinion):
    name = "content"
    commands = ["content"]
    intents = ["content", "tweet", "post"]

    def __init__(self, event_bus):
        self.event_bus = event_bus

    def can_handle(self, intent: dict) -> bool:
        return intent.get("intent", "") in self.intents

    async def handle(self, task: dict, profile: str, user_id: str) -> dict:
        args = task.get("args", [])
        sub = args[0].lower() if args else "help"
        labels = {
            "on": "Content autopilot: ON",
            "off": "Content autopilot: OFF",
            "preview": "Content preview",
            "now": "Generate content now",
            "posted": "Posted content log",
        }
        label = labels.get(sub, "Content")
        return {
            "response": f"{label} coming soon.",
            "requires_approval": False,
            "payload": {},
        }

    async def handle_event(self, event_type: str, payload: dict, user_id: str):
        if event_type == "60_days_out":
            logger.info("Content: 60_days_out event (would bias toward research-heavy content)")
        return None
