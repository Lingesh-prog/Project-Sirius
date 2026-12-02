"""Demonstrate SIRIUS offline with disposable data and simulated I/O."""

import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.core.assistant import handle_command
from app.core.conversation import ConversationContext
from app.storage.database import initialize_database
from app.tools.desktop import service as desktop
from app.voice.config import VoiceConfig
from app.voice.service import VoiceSession


class FakeProvider:
    def __init__(self, tool, **arguments):
        self.reply = json.dumps({"tool": tool, "arguments": arguments})

    def generate_text(self, *_args, **_kwargs):
        return self.reply


class FakeDesktop:
    def list_windows(self):
        return [("Synthetic editor", 1)]

    def window_identity(self, handle):
        return ("fake editor", handle)

    def active_handle(self):
        return 1

    def guard_input(self, verify):
        verify()
        return nullcontext()

    def press_key(self, key):
        print(f"[simulated desktop] Pressed {key}")
        return True


class FakeVoice:
    def status(self):
        return "available"

    def record(self, seconds, cancel):
        print("[simulated microphone] No audio sampled")
        return b"simulated audio"

    def transcribe(self, pcm, timeout, cancel):
        return "add task Task from simulated voice"

    def speak(self, text, timeout, cancel):
        print(f"[simulated playback] {text}")


def main():
    print("Offline demonstration using synthetic data and simulated providers.")
    with TemporaryDirectory() as directory:
        database = Path(directory) / "demo.db"
        initialize_database(database)
        conversation = ConversationContext()

        def send(command, provider=None):
            result = handle_command(command, database, provider, conversation)
            print(result)
            return result

        send("add task Draft a sample report")
        send("add reminder Check the sample at 2027-01-15T14:00")
        send("memory save sample location = desk")
        send("list tasks")
        send("list reminders")
        send("memory list")
        send("Add a subtitled sample task.", FakeProvider("tasks.add", title="Sample subtitle"))
        with patch.object(desktop, "_backend", FakeDesktop()):
            send("desktop on")
            send("desktop select Synthetic editor")
            proposal = send("Press Enter in the synthetic editor.", FakeProvider("desktop.press_key", key="enter"))
            token = proposal.split("type confirm ", 1)[1].split(".", 1)[0]
            send(f"confirm {token}")
        adapter = FakeVoice()
        session = VoiceSession(
            VoiceConfig(enabled=True), adapter, adapter, adapter,
            conversation=conversation, database_path=database,
        )
        session.speech_enabled = True
        print(session.run_turn().text)
        session.shutdown()


if __name__ == "__main__":
    main()
