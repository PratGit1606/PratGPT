import logging
from datetime import datetime, date
from pratgpt.minions.base import BaseMinion
from pratgpt.db import (
    add_phd_app,
    get_phd_apps,
    get_phd_app_by_university,
    update_phd_app_field,
    delete_phd_app,
    set_professor_contacted_by_university,
    set_professor_responded_by_university,
    find_university_from_outreach,
)

logger = logging.getLogger(__name__)

BOOL_FIELDS = {
    "sop_done", "sop_tailored", "lor_requested",
    "transcript_sent", "application_submitted",
    "professor_contacted", "professor_responded",
}
INT_FIELDS = {"lor_submitted"}
TEXT_FIELDS = {"notes", "sop_draft", "deadline", "type", "university"}

FIELD_LABELS = {
    "sop_done": "SOP done",
    "sop_tailored": "SOP tailored",
    "lor_requested": "LOR requested",
    "lor_submitted": "LORs submitted",
    "transcript_sent": "Transcript sent",
    "application_submitted": "Application submitted",
    "professor_contacted": "Professor contacted",
    "professor_responded": "Professor responded",
}


def _days_until(deadline_str):
    try:
        dl = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        return (dl - date.today()).days
    except (ValueError, TypeError):
        return None


def _check(val):
    return "x" if val else " "


def _format_checklist(app):
    uni = app["university"]
    app_type = app.get("type", "PhD")
    deadline = app.get("deadline", "?")
    days = _days_until(deadline)
    days_str = f" ({days} days)" if days is not None else ""

    lines = [
        f"{uni} - {app_type} - Deadline: {deadline}{days_str}",
        f"  [{_check(app['sop_done'])}] SOP done",
        f"  [{_check(app['sop_tailored'])}] SOP tailored",
        f"  [{_check(app['lor_requested'])}] LOR requested ({app.get('lor_submitted', 0)} submitted)",
        f"  [{_check(app['transcript_sent'])}] Transcript sent",
        f"  [{_check(app['application_submitted'])}] Application submitted",
        f"  [{_check(app['professor_contacted'])}] Professor contacted",
        f"  [{_check(app['professor_responded'])}] Professor responded",
    ]
    if app.get("notes"):
        lines.append(f"  Notes: {app['notes']}")
    return "\n".join(lines)


def _completion_pct(app):
    fields = ["sop_done", "sop_tailored", "lor_requested", "transcript_sent",
              "application_submitted", "professor_contacted"]
    done = sum(1 for f in fields if app.get(f))
    return int(done / len(fields) * 100)


class PHDTrackerMinion(BaseMinion):
    name = "phd_tracker"
    commands = ["deadlines", "checklist", "update", "appstatus", "addapp", "removeapp"]
    intents = ["phd_tracker", "deadlines", "checklist", "appstatus"]

    def __init__(self, event_bus):
        self.event_bus = event_bus

    def can_handle(self, intent: dict) -> bool:
        return intent.get("intent", "") in self.intents

    async def handle(self, task: dict, profile: str, user_id: str) -> dict:
        command = task.get("command", "")
        args = task.get("args", [])

        if command in ("deadlines", "phd_tracker"):
            return self._handle_deadlines(user_id)
        elif command == "checklist":
            return self._handle_checklist(args, user_id)
        elif command == "update":
            return self._handle_update(args, user_id)
        elif command == "appstatus":
            return self._handle_appstatus(user_id)
        elif command == "addapp":
            return self._handle_addapp(args, user_id)
        elif command == "removeapp":
            return self._handle_removeapp(args, user_id)

        return {"response": "Unknown PhD Tracker command.", "requires_approval": False, "payload": {}}

    async def handle_event(self, event_type: str, payload: dict, user_id: str):
        if event_type == "professor_emailed":
            university = payload.get("university", "")
            name = payload.get("name", "unknown")
            if not university:
                university = find_university_from_outreach(user_id, name)
            if university:
                updated = set_professor_contacted_by_university(user_id, university)
                if updated:
                    logger.info("PHDTracker: marked professor_contacted for %s", university)
            else:
                logger.warning("PHDTracker: professor_emailed but no university found for %s", name)
            return None

        if event_type == "professor_replied":
            university = payload.get("university", "")
            name = payload.get("name", "someone")
            if not university:
                university = find_university_from_outreach(user_id, name)
            if university:
                set_professor_responded_by_university(user_id, university)
            return {"notifications": [f"Professor {name} replied to your outreach!"]}

        return None

    def _handle_deadlines(self, user_id):
        apps = get_phd_apps(user_id)
        if not apps:
            return {"response": "No applications tracked yet. Use /addapp <university>, <type>, <deadline> to add one.", "requires_approval": False, "payload": {}}

        lines = ["UPCOMING DEADLINES", "=" * 30]
        for app in apps:
            days = _days_until(app.get("deadline"))
            days_str = f"{days} days" if days is not None else "no date"
            flag = " !!!" if days is not None and days <= 30 else ""
            status = "SUBMITTED" if app.get("application_submitted") else f"{_completion_pct(app)}% complete"
            lines.append(f"\n{app['university']} ({app.get('type', 'PhD')})")
            lines.append(f"  Deadline: {app.get('deadline', '?')} ({days_str}){flag}")
            lines.append(f"  Status: {status}")

        return {"response": "\n".join(lines), "requires_approval": False, "payload": {}}

    def _handle_checklist(self, args, user_id):
        if args:
            university = " ".join(args)
            app = get_phd_app_by_university(user_id, university)
            if not app:
                return {"response": f"No application found for '{university}'.", "requires_approval": False, "payload": {}}
            return {"response": _format_checklist(app), "requires_approval": False, "payload": {}}

        apps = get_phd_apps(user_id)
        if not apps:
            return {"response": "No applications tracked yet. Use /addapp to add one.", "requires_approval": False, "payload": {}}

        lines = ["APPLICATION CHECKLISTS", "=" * 30]
        for app in apps:
            lines.append(f"\n{_format_checklist(app)}")

        return {"response": "\n".join(lines), "requires_approval": False, "payload": {}}

    def _handle_update(self, args, user_id):
        if len(args) < 2:
            fields = ", ".join(sorted(BOOL_FIELDS | INT_FIELDS | {"notes"}))
            return {
                "response": (
                    "Usage: /update <university> <field> [value]\n\n"
                    f"Fields: {fields}\n\n"
                    "Boolean fields toggle on/off. Examples:\n"
                    "  /update NTU sop_done\n"
                    "  /update NTU lor_submitted 2\n"
                    "  /update NTU notes Waiting on response"
                ),
                "requires_approval": False,
                "payload": {},
            }

        university = args[0]
        field = args[1].lower()
        app = get_phd_app_by_university(user_id, university)

        if not app:
            return {"response": f"No application found for '{university}'.", "requires_approval": False, "payload": {}}

        if field in BOOL_FIELDS:
            new_val = 0 if app.get(field) else 1
            update_phd_app_field(app["id"], field, new_val)
            label = FIELD_LABELS.get(field, field)
            status = "done" if new_val else "not done"
            return {"response": f"{app['university']}: {label} -> {status}", "requires_approval": False, "payload": {}}

        if field in INT_FIELDS:
            if len(args) < 3:
                return {"response": f"Usage: /update {university} {field} <number>", "requires_approval": False, "payload": {}}
            try:
                val = int(args[2])
            except ValueError:
                return {"response": f"'{args[2]}' is not a valid number.", "requires_approval": False, "payload": {}}
            update_phd_app_field(app["id"], field, val)
            label = FIELD_LABELS.get(field, field)
            return {"response": f"{app['university']}: {label} -> {val}", "requires_approval": False, "payload": {}}

        if field in TEXT_FIELDS:
            if len(args) < 3:
                return {"response": f"Usage: /update {university} {field} <text>", "requires_approval": False, "payload": {}}
            val = " ".join(args[2:])
            update_phd_app_field(app["id"], field, val)
            return {"response": f"{app['university']}: {field} updated.", "requires_approval": False, "payload": {}}

        return {"response": f"Unknown field '{field}'. Use /update to see available fields.", "requires_approval": False, "payload": {}}

    def _handle_appstatus(self, user_id):
        apps = get_phd_apps(user_id)
        if not apps:
            return {"response": "No applications tracked yet. Use /addapp to add one.", "requires_approval": False, "payload": {}}

        lines = ["APPLICATION STATUS", "=" * 30]
        for app in apps:
            days = _days_until(app.get("deadline"))
            days_str = f"{days}d" if days is not None else "?"
            pct = _completion_pct(app)
            submitted = "SUBMITTED" if app.get("application_submitted") else f"{pct}%"
            prof = ""
            if app.get("professor_responded"):
                prof = " | prof responded"
            elif app.get("professor_contacted"):
                prof = " | prof contacted"

            missing = []
            if not app.get("sop_done"):
                missing.append("SOP")
            if not app.get("lor_requested"):
                missing.append("LOR")
            if not app.get("transcript_sent"):
                missing.append("transcript")
            missing_str = f" | missing: {', '.join(missing)}" if missing and not app.get("application_submitted") else ""

            lines.append(f"\n{app['university']} ({app.get('type', 'PhD')}) [{days_str}]")
            lines.append(f"  {submitted}{prof}{missing_str}")

        return {"response": "\n".join(lines), "requires_approval": False, "payload": {}}

    def _handle_addapp(self, args, user_id):
        raw = " ".join(args) if args else ""
        if not raw or raw.count(",") < 2:
            return {
                "response": "Usage: /addapp <university>, <type>, <deadline>\nExample: /addapp NTU, PhD, 2026-12-15",
                "requires_approval": False,
                "payload": {},
            }

        parts = [p.strip() for p in raw.split(",", 2)]
        university, app_type, deadline = parts[0], parts[1], parts[2]

        try:
            datetime.strptime(deadline, "%Y-%m-%d")
        except ValueError:
            return {"response": f"Invalid date format '{deadline}'. Use YYYY-MM-DD.", "requires_approval": False, "payload": {}}

        existing = get_phd_app_by_university(user_id, university)
        if existing:
            return {"response": f"Application for '{university}' already exists. Use /removeapp first to replace.", "requires_approval": False, "payload": {}}

        add_phd_app(user_id, university, app_type, deadline)
        days = _days_until(deadline)
        return {
            "response": f"Added: {university} ({app_type}) - deadline {deadline} ({days} days)",
            "requires_approval": False,
            "payload": {},
        }

    def _handle_removeapp(self, args, user_id):
        if not args:
            return {"response": "Usage: /removeapp <university>", "requires_approval": False, "payload": {}}

        university = " ".join(args)
        deleted = delete_phd_app(user_id, university)
        if deleted:
            return {"response": f"Removed application for '{university}'.", "requires_approval": False, "payload": {}}
        return {"response": f"No application found for '{university}'.", "requires_approval": False, "payload": {}}
