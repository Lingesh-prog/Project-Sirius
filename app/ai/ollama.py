"""Bounded, loopback-only Ollama chat. The application never pulls models."""

import http.client
import json
import socket
import time
from threading import Event, Thread

from app.ai.client import AIClient, AIConfigurationError, AIProviderError, AIRateLimitError, _compose_input


_MAX_REPLY = 65536
_MAX_LINE = 65536
_PORT = 11434
_CONTEXT_TOKENS = 3072


def _connection(timeout):
    return http.client.HTTPConnection("127.0.0.1", _PORT, timeout=timeout)


def installed_models(connection=_connection):
    client = connection(0.75)
    try:
        client.request("GET", "/api/tags")
        with client.getresponse() as reply:
            if reply.status != 200:
                raise AIConfigurationError("The local Ollama model list is unavailable.")
            raw = reply.read(262145)
            if len(raw) > 262144:
                raise ValueError("model list too large")
            models = json.loads(raw).get("models", [])
            return tuple(sorted({item["name"] for item in models
                                 if isinstance(item, dict) and isinstance(item.get("name"), str)
                                 and item.get("size", 0) > 0 and not item.get("remote_host")
                                 and not item.get("remote_model") and "cloud" not in item["name"].lower()}))
    except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError) as error:
        raise AIConfigurationError("Ollama is unavailable on this laptop.") from error
    finally:
        client.close()


def create_ollama(environment):
    models = installed_models()
    model = environment.get("SIRIUS_OLLAMA_MODEL", "").strip()
    if not model:
        model = next((name for name in ("qwen2.5:7b", "qwen2.5:3b", "qwen2.5:1.5b") if name in models), "")
    if model not in models:
        raise AIConfigurationError("Select an already installed local Ollama model in SIRIUS_OLLAMA_MODEL.")
    try:
        keep_alive = int(environment.get("SIRIUS_OLLAMA_KEEP_ALIVE_SECONDS", "120"))
        return OllamaClient(model, keep_alive=keep_alive)
    except ValueError as error:
        raise AIConfigurationError("Ollama keep-alive must be between 0 and 600 seconds.") from error


class OllamaClient(AIClient):
    provider = "ollama"

    def __init__(self, model, *, timeout=60, keep_alive=120, connection=_connection):
        if not 0 <= keep_alive <= 600:
            raise ValueError("Invalid Ollama keep-alive duration.")
        self.model = model
        self.keep_alive = keep_alive
        self._timeout = timeout
        self._connect = connection

    def warm_up(self):
        """Load the selected model without transmitting a prompt or history."""
        if not self.keep_alive:
            raise AIConfigurationError("Set a positive Ollama keep-alive before warming the model.")
        client = self._connect(self._timeout)
        try:
            payload = json.dumps({"model": self.model, "keep_alive": self.keep_alive, "stream": False,
                                  "options": {"num_ctx": _CONTEXT_TOKENS}})
            client.request("POST", "/api/generate", payload, {"Content-Type": "application/json"})
            with client.getresponse() as reply:
                data = reply.read(_MAX_LINE + 1)
                item = json.loads(data) if reply.status == 200 and len(data) <= _MAX_LINE else {}
                if item.get("done") is not True or item.get("error"):
                    raise AIProviderError("Ollama could not warm the selected model.")
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as error:
            raise AIProviderError("Ollama could not warm the selected model.") from error
        finally:
            client.close()

    def generate_text(self, prompt, system_prompt=None, conversation_history=None, relevant_memories=None):
        return "".join(self.stream_text(prompt, system_prompt, conversation_history, relevant_memories))

    def stream_text(self, prompt, system_prompt=None, conversation_history=None, relevant_memories=None, *, cancel=None):
        if cancel is not None and cancel.is_set():
            return
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": _compose_input(prompt, conversation_history, relevant_memories)})
        body = json.dumps({"model": self.model, "messages": messages, "stream": True,
                           "keep_alive": self.keep_alive, "options": {"num_ctx": _CONTEXT_TOKENS, "num_predict": 448}})
        client = self._connect(self._timeout)
        stopped = Event()
        monitor = None
        try:
            client.connect()
            sock = client.sock
            deadline = time.monotonic() + self._timeout

            def interrupt():
                while not stopped.wait(0.05):
                    if (cancel is not None and cancel.is_set()) or time.monotonic() >= deadline:
                        try:
                            sock.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        return

            monitor = Thread(target=interrupt, daemon=True)
            monitor.start()
            client.request("POST", "/api/chat", body, {"Content-Type": "application/json"})
            with client.getresponse() as reply:
                if reply.status == 429:
                    raise AIRateLimitError("The local provider is rate-limited.")
                if reply.status != 200:
                    raise AIProviderError("Ollama could not run the selected local model.")
                size = 0
                while True:
                    if cancel is not None and cancel.is_set():
                        return
                    line = reply.readline(_MAX_LINE + 1)
                    if not line or len(line) > _MAX_LINE:
                        raise AIProviderError("Ollama returned an incomplete response.")
                    item = json.loads(line)
                    if item.get("error"):
                        raise AIProviderError("The local model failed to generate a response.")
                    chunk = item.get("message", {}).get("content", "")
                    if not isinstance(chunk, str):
                        raise ValueError("invalid content")
                    size += len(chunk)
                    if size > _MAX_REPLY:
                        raise AIProviderError("The local model response exceeded its limit.")
                    if chunk:
                        yield chunk
                    if item.get("done") is True:
                        return
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as error:
            if cancel is None or not cancel.is_set():
                raise AIProviderError("Ollama disconnected or timed out.") from error
        finally:
            stopped.set()
            client.close()
            if monitor is not None:
                monitor.join()
