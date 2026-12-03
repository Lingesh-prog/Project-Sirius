"""Opt-in browser-scoped conversation snapshots."""

import json
from contextlib import closing

from app.storage.database import get_connection


class InteractionHistory:
    def __init__(self, database):
        self.database = database

    def load(self, profile):
        with closing(get_connection(self.database)) as connection:
            row = connection.execute(
                "SELECT transcript FROM interaction_history WHERE profile = ?", (profile,)
            ).fetchone()
        return None if row is None else json.loads(row[0])

    def save(self, profile, context):
        payload = json.dumps(context.get_messages(), ensure_ascii=False)
        with closing(get_connection(self.database)) as connection, connection:
            connection.execute(
                """INSERT INTO interaction_history (profile, transcript) VALUES (?, ?)
                   ON CONFLICT(profile) DO UPDATE SET transcript = excluded.transcript""",
                (profile, payload),
            )

    def remove(self, profile):
        with closing(get_connection(self.database)) as connection, connection:
            connection.execute("DELETE FROM interaction_history WHERE profile = ?", (profile,))
