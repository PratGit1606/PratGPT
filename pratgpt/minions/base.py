from abc import ABC, abstractmethod


class BaseMinion(ABC):
    name: str = ""
    commands: list = []
    intents: list = []

    @abstractmethod
    def can_handle(self, intent: dict) -> bool:
        ...

    @abstractmethod
    async def handle(self, task: dict, profile: str, user_id: str) -> dict:
        """Returns: {"response": str, "requires_approval": bool, "payload": dict, ...}"""
        ...

    async def execute(self, payload: dict, user_id: str) -> dict:
        """Execute an approved action. Returns: {"response": str, "events": list}"""
        return {"response": "Execute not implemented.", "events": []}

    async def revise(self, payload: dict, instruction: str, user_id: str) -> dict:
        """Revise a pending draft. Returns: {"payload": dict}"""
        return {"payload": payload}

    async def handle_event(self, event_type: str, payload: dict, user_id: str):
        """Handle an event from the event bus. Returns: {"notifications": [str]} or None"""
        return None
