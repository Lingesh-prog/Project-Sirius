"""Own one reminder scheduler per database across supported entry points."""

import os
from pathlib import Path

from app.storage.database import DATABASE_PATH, initialize_database
from app.tools.reminders.scheduler import ReminderScheduler


class AssistantLifecycle:
    def __init__(self, database=None, on_trigger=None):
        self.database = Path(database or DATABASE_PATH).resolve()
        self.scheduler = ReminderScheduler(database_path=self.database, on_trigger=on_trigger)
        self._file = None

    def start(self):
        if self._file is not None:
            return
        self.database.parent.mkdir(parents=True, exist_ok=True)
        handle = self.database.with_name(self.database.name + ".lock").open("a+b")
        try:
            self._lock(handle)
        except OSError as error:
            handle.close()
            raise RuntimeError("Another SIRIUS session is using this database. Close it first.") from error
        self._file = handle
        try:
            initialize_database(self.database)
            self.scheduler.start()
        except BaseException:
            self.stop()
            raise

    @staticmethod
    def _lock(handle):
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def stop(self):
        if self._file is None:
            return
        self.scheduler.stop()
        if not self.scheduler.is_running:
            self._file.close()
            self._file = None
