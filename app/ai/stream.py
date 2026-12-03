"""Bounded generation with optional provisional plain-text delivery."""

from app.ai.client import AIProviderError


CANCELLED = "Request cancelled."
MAX_REPLY_CHARS = 32768


def cancelled(event):
    return event is not None and event.is_set()


def collect_reply(client, prompt, *, emit=None, cancel=None, **options):
    if cancelled(cancel):
        return ""
    if (emit is None and cancel is None) or not hasattr(type(client), "stream_text"):
        return client.generate_text(prompt, **options)
    chunks = client.stream_text(prompt, cancel=cancel, **options)
    parts = []
    size = 0
    plain = None
    sent = 0
    try:
        for piece in chunks:
            if cancelled(cancel):
                break
            if not isinstance(piece, str):
                raise AIProviderError("The provider returned invalid text.")
            parts.append(piece)
            size += len(piece)
            if size > MAX_REPLY_CHARS:
                raise AIProviderError("The provider response exceeded its size limit.")
            if emit is None:
                continue
            if plain is None and (significant := piece.lstrip()):
                plain = significant[0] not in "{[" + chr(96)
            if plain:
                for delta in parts[sent:]:
                    emit(delta)
                sent = len(parts)
    finally:
        if hasattr(chunks, "close"):
            chunks.close()
    return "".join(parts)
