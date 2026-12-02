"""SQLite persistence operations for SIRIUS reminders."""

from app.storage.database import get_connection


def insert_reminder(text, remind_at, status, created_at, database_path=None):
    """Insert a reminder and return its database identifier."""
    connection = get_connection(database_path)

    try:
        cursor = connection.execute("""
            INSERT INTO reminders (text, remind_at, status, created_at)
            VALUES (?, ?, ?, ?)
        """, (text, remind_at, status, created_at))
        connection.commit()
        return cursor.lastrowid
    finally:
        connection.close()


def fetch_reminders(database_path=None):
    """Return all reminders ordered by their reminder time."""
    connection = get_connection(database_path)

    try:
        cursor = connection.execute("""
            SELECT id, text, remind_at, status, created_at
            FROM reminders
            ORDER BY remind_at ASC, id ASC
        """)
        return cursor.fetchall()
    finally:
        connection.close()


def update_pending_reminder(reminder_id, text, remind_at, database_path=None):
    connection = get_connection(database_path)
    try:
        result = connection.execute(
            "UPDATE reminders SET text = ?, remind_at = ? WHERE id = ? AND status = 'Pending'",
            (text, remind_at, reminder_id),
        )
        connection.commit()
        return result.rowcount > 0
    finally:
        connection.close()


def update_reminder_status(reminder_id, status, database_path=None):
    """Update a reminder status and report whether it was found."""
    connection = get_connection(database_path)

    try:
        cursor = connection.execute("""
            UPDATE reminders
            SET status = ?
            WHERE id = ?
        """, (status, reminder_id))
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def delete_reminder_by_id(reminder_id, database_path=None):
    """Delete a reminder and report whether it was found."""
    connection = get_connection(database_path)

    try:
        cursor = connection.execute("""
            DELETE FROM reminders
            WHERE id = ?
        """, (reminder_id,))
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def fetch_pending_reminders(database_path=None):
    """Return reminders still pending, ordered by their reminder time."""
    connection = get_connection(database_path)

    try:
        cursor = connection.execute("""
            SELECT id, text, remind_at, status, created_at
            FROM reminders
            WHERE status = 'Pending'
            ORDER BY remind_at ASC, id ASC
        """)
        return cursor.fetchall()
    finally:
        connection.close()


def complete_pending_reminder(reminder_id, database_path=None):
    """Complete a reminder only while it is still pending.

    Returns True only for the single Pending -> Completed transition so
    concurrent callers can never claim the same reminder twice.
    """
    connection = get_connection(database_path)

    try:
        cursor = connection.execute("""
            UPDATE reminders
            SET status = 'Completed'
            WHERE id = ? AND status = 'Pending'
        """, (reminder_id,))
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()



def deliver_pending_reminder(reminder_id, deliver, database_path=None):
    """Serialize delivery across processes and complete only after callback success."""
    connection = get_connection(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        pending = connection.execute(
            "SELECT 1 FROM reminders WHERE id = ? AND status = 'Pending'", (reminder_id,)
        ).fetchone()
        if not pending:
            return False
        if not deliver():
            return False
        connection.execute(
            "UPDATE reminders SET status = 'Completed' WHERE id = ?", (reminder_id,)
        )
        connection.commit()
        return True
    finally:
        connection.close()
