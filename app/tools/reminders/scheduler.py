"""Lightweight background scheduler that triggers due SIRIUS reminders."""

import logging
import sqlite3
import threading

from app.tools.reminders import repository, service


DEFAULT_INTERVAL_SECONDS = 1.0
MIN_INTERVAL_SECONDS = 0.01
MAX_DELIVERY_ATTEMPTS = 3
_DELIVERY_LOCK = threading.Lock()
_LOG = logging.getLogger(__name__)


def _print_reminder(reminder):
    """Default trigger action: announce the reminder on standard output."""
    print(f"\n[REMINDER] {reminder[1]} (scheduled for {reminder[2]})")


class ReminderScheduler:
    """Deliver pending reminders with bounded retries within this process."""

    def __init__(
        self,
        interval_seconds=DEFAULT_INTERVAL_SECONDS,
        database_path=None,
        on_trigger=None,
    ):
        """Configure polling; *on_trigger* replaces the default print action."""
        self._interval = max(float(interval_seconds), MIN_INTERVAL_SECONDS)
        self._database_path = database_path
        self._on_trigger = on_trigger if on_trigger is not None else _print_reminder
        self._stop_event = threading.Event()
        self._thread = None
        self._attempts = {}
        self._delivered = set()

    @property
    def is_running(self):
        """Report whether the background polling thread is alive."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self):
        """Start background polling; repeated calls while running are ignored."""
        if self.is_running:
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="reminder-scheduler", daemon=True
        )
        self._thread.start()

    def stop(self, timeout=2.0):
        """Ask the background thread to stop and wait for it to finish."""
        self._stop_event.set()

        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    def run_once(self, now=None):
        """Leave failed deliveries pending for retry or manual recovery."""
        triggered = []
        # Prevent simultaneous pollers in this process from delivering the same row.
        with _DELIVERY_LOCK:
            for reminder in service.get_due_reminders(now, self._database_path):
                reminder_id = reminder[0]
                if self._attempts.get(reminder_id, 0) >= MAX_DELIVERY_ATTEMPTS:
                    continue
                try:
                    delivered = repository.deliver_pending_reminder(
                        reminder_id,
                        lambda: self._deliver(reminder, triggered),
                        self._database_path,
                    )
                except sqlite3.Error:
                    _LOG.warning("Reminder %s status could not be saved. Retrying on a later pass.", reminder_id)
                    continue
                if delivered:
                    self._delivered.discard(reminder_id)
                    self._attempts.pop(reminder_id, None)
        return triggered

    def _deliver(self, reminder, triggered):
        reminder_id = reminder[0]
        if reminder_id in self._delivered:
            return True
        try:
            self._on_trigger(reminder)
        except Exception:
            attempt = self._attempts.get(reminder_id, 0) + 1
            self._attempts[reminder_id] = attempt
            _LOG.warning("Reminder %s delivery failed (attempt %s/%s).",
                         reminder_id, attempt, MAX_DELIVERY_ATTEMPTS)
            return False
        self._delivered.add(reminder_id)
        triggered.append(reminder)
        return True

    def _run(self):
        """Poll until stopped; a failing pass must not end the polling loop."""
        while not self._stop_event.wait(self._interval):
            try:
                self.run_once()
            except Exception:
                _LOG.warning("The reminder polling pass failed.")