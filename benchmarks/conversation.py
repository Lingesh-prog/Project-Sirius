"""Measure first text and completion with an explicit installed Ollama model."""

import argparse
import statistics
import time

from app.ai.client import create_interactive_client
from app.core.assistant import handle_command
from app.core.conversation import ConversationContext


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen2.5:7b")
    parser.add_argument("--runs", type=int, choices=range(1, 11), default=3)
    options = parser.parse_args()
    provider = create_interactive_client({"SIRIUS_AI_PROVIDER": "ollama", "SIRIUS_OLLAMA_MODEL": options.model})
    first_times, totals = [], []
    for number in range(options.runs):
        start = time.perf_counter()
        chunks = []

        def observed(piece):
            if piece.strip() and not chunks:
                chunks.append(time.perf_counter() - start)

        handle_command("Explain why leaves look green in one short sentence.",
                       ai_client=provider, conversation=ConversationContext(), on_delta=observed)
        if not chunks:
            raise SystemExit("The local model did not stream text.")
        first_times.append(chunks[0])
        totals.append(time.perf_counter() - start)
        print(f"Run {number + 1}: {first_times[-1]:.3f} s first text, {totals[-1]:.3f} s complete.", flush=True)
    print(f"Median: {statistics.median(first_times):.3f} s first text; {statistics.median(totals):.3f} s complete.")


if __name__ == "__main__":
    main()
