"""Synthetic data and simulated local I/O for explicit demo mode."""

from datetime import date, timedelta

from app.application.runtime import Runtime
from app.tools.memory import service as memory
from app.tools.reminders import service as reminders
from app.tools.tasks import service as tasks
from app.tools.web.research import ResearchResult, Source
from app.voice.config import VoiceConfig
from app.voice.service import VoiceSession


class DemoResearch:
    def status(self):
        return {"enabled": True, "provider": "Synthetic provider", "search": "demo"}

    def run(self, mode, topic, ai_client=None, limit=5):
        return ResearchResult("Simulated research response.", (
            Source("Python documentation", "https://docs.python.org/3/",
                   "Demonstration source. No external page was retrieved."),))


class DemoVoice:
    def status(self):
        return "available"

    def record(self, seconds, cancel):
        cancel.wait(1)
        return b"demo"

    def transcribe(self, pcm, timeout, cancel):
        cancel.wait(0.7)
        return "list tasks"

    def speak(self, text, timeout, cancel):
        cancel.wait(0.7)


def _voice(**kwargs):
    backend = DemoVoice()
    return VoiceSession(VoiceConfig(enabled=True), backend, backend, backend, **kwargs)


class DemoRuntime(Runtime):
    def start(self):
        super().start()
        tomorrow = date.today() + timedelta(days=1)
        tasks.add_task("Outline the presentation", due_date=tomorrow.isoformat(), priority="High", database_path=self.database)
        tasks.add_task("Review the reading list", priority="Medium", database_path=self.database)
        tasks.add_task("Send the meeting notes", due_date=(date.today() - timedelta(days=1)).isoformat(),
                       priority="High", database_path=self.database)
        reminders.create_reminder("Review tomorrow's agenda", f"{tomorrow.isoformat()}T09:00", self.database)
        memory.save_memory("Study preference", "Evening study sessions", self.database)


def demo_runtime(database):
    return DemoRuntime(database, ai=None, research=DemoResearch(), voice_factory=_voice)
