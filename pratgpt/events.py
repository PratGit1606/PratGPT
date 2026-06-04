import json
import logging
from datetime import datetime
from pratgpt.db import get_connection

logger = logging.getLogger(__name__)

SUBSCRIPTIONS = {
    "professor_emailed": ["phd_tracker"],
    "professor_replied": ["phd_tracker"],
    "deadline_approaching": ["outreach"],
    "60_days_out": ["content"],
}


class EventBus:
    def fire(self, user_id: str, source_minion: str, event_type: str, payload: dict):
        conn = get_connection()
        conn.execute(
            "INSERT INTO events (user_id, source_minion, event_type, payload, created_at, processed) VALUES (?, ?, ?, ?, ?, 0)",
            (user_id, source_minion, event_type, json.dumps(payload), datetime.now().isoformat()),
        )
        conn.commit()
        conn.close()
        logger.info("Event fired: %s from %s for %s", event_type, source_minion, user_id)

    async def process_pending(self, minions: dict, user_id: str) -> list[str]:
        conn = get_connection()
        rows = conn.execute(
            "SELECT * FROM events WHERE user_id=? AND processed=0 ORDER BY id", (user_id,)
        ).fetchall()

        notifications = []
        for row in rows:
            event_type = row["event_type"]
            payload = json.loads(row["payload"]) if row["payload"] else {}
            subscribers = SUBSCRIPTIONS.get(event_type, [])

            for minion_name in subscribers:
                if minion_name in minions:
                    try:
                        result = await minions[minion_name].handle_event(event_type, payload, user_id)
                        if result and result.get("notifications"):
                            notifications.extend(result["notifications"])
                    except Exception as e:
                        logger.error("Event handler error: %s.handle_event(%s): %s", minion_name, event_type, e)

            conn.execute("UPDATE events SET processed=1 WHERE id=?", (row["id"],))

        conn.commit()
        conn.close()
        return notifications
