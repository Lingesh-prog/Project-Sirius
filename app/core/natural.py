"""Conservative offline interpretation for common personal requests."""

import re
from datetime import datetime, timedelta

from app.tools.memory import service as memory
from app.tools.reminders import service as reminders
from app.tools.tasks import service as tasks


def is_explanatory(command):
    text = command.casefold().strip()
    return text.startswith(("explain ", "can you explain ", "teach me ", "give me an example",
                            "give me a python example", "make it simpler", "what should i learn",
                            "i'm learning ", "i am learning ", "hey sirius", "hello sirius",
                            "how's it going", "what is the difference between ", "why ", "how does ", "can you describe "))


def local_reply(command, database, context, *, now=None, offline=True):
    """Return None for turns that need the existing conversational provider."""
    text = command.strip().rstrip(".?!").strip()
    lower = text.casefold().replace(chr(0x2019), "'")
    now = now if now is not None else datetime.now()
    if lower in {"what's pending", "what is pending", "what do i have to do today",
                 "what have i got to do today", "what's on my list today"}:
        return _agenda(database, now, today="today" in lower)
    if offline and (match := re.fullmatch(r"(?:create|add) (?:a )?task to (.+)", text, re.I)):
        title = match[1]
        if len(title) > 240:
            return "Give the task a shorter title."
        identifier = tasks.add_task(title, database_path=database)
        if context is not None:
            context.last_task = identifier
        return f"Added “{title}” to your tasks."
    if lower in {"make it high priority", "make it medium priority", "make it low priority"}:
        if context is not None and context.last_task is not None:
            priority = lower.split()[-2].capitalize()
            if tasks.update_task(context.last_task, database, priority=priority):
                return f"Made that task {priority.lower()} priority."
            return "That task is no longer available."
    if match := re.fullmatch(r"remind me to (.+?) (?:at )?(\d{1,2}(?::\d\d)?\s*[ap]m)(?: (today|tomorrow))?", text, re.I):
        title = match[1]
        day = (match[3] or "").lower()
        if not day and title.casefold().endswith(" tomorrow"):
            title, day = title[:-9].rstrip(), "tomorrow"
        return _schedule(title, match[2], database, context, now, day)
    if context is not None and context.reminder_draft is not None:
        title, day, expires = context.reminder_draft
        if now > expires:
            context.reminder_draft = None
        elif match := re.fullmatch(r"(?:(?:actually,? )?make (?:it|that) |at )?(\d{1,2}(?::\d\d)?\s*[ap]m)", text, re.I):
            return _schedule(title, match[1], database, context, now, day)
    if match := re.fullmatch(r"(?:actually,? )?make (?:it|that) (\d{1,2}(?::\d\d)?\s*[ap]m)", text, re.I):
        return _change_reminder(database, context, now, match[1])
    if lower in {"move that reminder to tomorrow", "move it to tomorrow", "move the previous reminder to tomorrow"}:
        return _change_reminder(database, context, now, None)
    if match := re.fullmatch(r"remind me to (.+?) (this evening|later|tomorrow|tonight)", text, re.I):
        if context is not None:
            when = {"this evening": "today", "tonight": "today", "tomorrow": "tomorrow"}.get(match[2].lower(), "")
            context.reminder_draft = (match[1], when, now + timedelta(minutes=5))
        return "What time should I use? Please include AM or PM."
    if match := re.fullmatch(r"remember that i prefer (.+)", text, re.I):
        if len(match[1]) > 500:
            return "Keep the preference to 500 characters or fewer."
        memory.save_memory("response preference", match[1], database)
        return "I saved that preference. Enable memory sharing if you want your AI provider to use it."
    if lower in {"what were we discussing earlier", "what did we discuss earlier"}:
        previous = [value for role, value in context.get_messages() if role == "user"] if context is not None else []
        return f"Most recently, you asked about “{previous[-1]}”." if previous else "There’s no earlier conversation in this session."
    return None


def _schedule(title, clock, database, context, now, day):
    at = _time(clock, now, tomorrow=day == "tomorrow")
    if at is None:
        return "What time should I use? For example, 7 PM."
    if at <= now and day == "today":
        return "That time has already passed. What future time should I use?"
    if at <= now:
        at += timedelta(days=1)
    identifier = reminders.create_reminder(title, at.isoformat(timespec="minutes"), database)
    if context is not None:
        context.last_reminder = identifier
        context.reminder_draft = None
    return f"I’ll remind you to {title} on {at:%A} at {_display_time(at)}."


def _time(value, base, tomorrow=False):
    match = re.fullmatch(r"(\d{1,2})(?::(\d\d))?\s*([ap])m", value, re.I)
    hour, minute = int(match[1]), int(match[2] or "0")
    if not 1 <= hour <= 12 or minute > 59:
        return None
    return base.replace(hour=hour % 12 + 12 * (match[3].lower() == "p"), minute=minute, second=0,
                        microsecond=0) + timedelta(days=int(tomorrow))


def _display_time(at):
    return at.strftime("%I:%M %p").lstrip("0")


def _change_reminder(database, context, now, clock):
    if context is None or context.last_reminder is None:
        return "Which reminder do you want to change?"
    row = next((row for row in reminders.list_reminders(database)
                if row[0] == context.last_reminder and row[3] == "Pending"), None)
    if row is None:
        return "That reminder is no longer pending. Which one should I change?"
    at = datetime.fromisoformat(row[2])
    if clock is not None:
        at = _time(clock, at)
        if at is None:
            return "What time should I use? For example, 8 PM."
    else:
        tomorrow = now.date() + timedelta(days=1)
        at = datetime.combine(tomorrow, at.timetz())
    if at.astimezone() <= now.astimezone():
        return "That time has passed. What future time should I use?"
    if not reminders.update_reminder(row[0], row[1], at.isoformat(timespec="minutes"), database):
        return "That reminder was already completed or removed."
    return f"Moved “{row[1]}” to {at:%A} at {_display_time(at)}."


def _agenda(database, now, today):
    def on_today(value):
        try:
            return datetime.fromisoformat(value).astimezone().date() == now.date()
        except (ValueError, TypeError, OSError, OverflowError):
            return False

    task_rows = [row for row in tasks.get_tasks(database) if row[5] == "Pending"
                 and (not today or row[3] is None or row[3] == now.date().isoformat()
                      or tasks.is_overdue(row[3], row[5], today=now.date()))]
    reminder_rows = [row for row in reminders.list_reminders(database) if row[3] == "Pending"
                     and (not today or on_today(row[2]))]
    if not (task_rows or reminder_rows):
        return "You’re all clear. There are no pending tasks or reminders for that view."
    counts = f"You have {len(task_rows)} pending task(s) and {len(reminder_rows)} reminder(s)."
    lines = [f"• {row[1]}" for row in task_rows[:6]]
    lines.extend(f"• {row[1]} — {row[2]}" for row in reminder_rows[:6])
    return "\n".join([counts, *lines])
