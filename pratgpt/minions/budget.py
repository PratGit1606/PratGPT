import logging
from pratgpt.minions.base import BaseMinion

logger = logging.getLogger(__name__)


class BudgetMinion(BaseMinion):
    name = "budget"
    commands = ["budget"]
    intents = ["budget", "spending", "finance"]

    def __init__(self, event_bus):
        self.event_bus = event_bus

    def can_handle(self, intent: dict) -> bool:
        return intent.get("intent", "") in self.intents

    async def handle(self, task: dict, profile: str, user_id: str) -> dict:
        args = task.get("args", [])
        sub = args[0].lower() if args else "overview"
        labels = {
            "overview": "Budget overview",
            "week": "Weekly spending",
            "month": "Monthly spending",
            "alert": "Budget alerts",
        }
        label = labels.get(sub, "Budget")
        return {
            "response": f"{label} coming soon. Will connect via Plaid API.",
            "requires_approval": False,
            "payload": {},
        }

    async def handle_event(self, event_type: str, payload: dict, user_id: str):
        return None
