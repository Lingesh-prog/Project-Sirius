"""Measure disposable, credential-free application paths with monotonic clocks."""

import asyncio
import statistics
import time

from app.core.assistant import handle_command
from app.tools.tasks.service import get_tasks
from tests.test_application import ApplicationTests


def measure(fn, count=35):
    samples = []
    for _ in range(count):
        start = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - start) / 1e6)
    report(samples)


def report(samples):
    samples = sorted(samples)
    p95 = samples[(95 * len(samples) + 99) // 100 - 1]
    print(f"{statistics.median(samples):.3f} ms median, {p95:.3f} ms p95 ({len(samples)} runs)")


async def main():
    fixture = ApplicationTests()
    start = time.perf_counter()
    await fixture.asyncSetUp()
    try:
        print(f"ASGI startup: {(time.perf_counter() - start)*1000:.1f} ms (imports excluded)")
        await fixture.pair()
        await fixture.call("/api/tasks", "POST", {"title": "Synthetic benchmark"})
        print("SQLite task read: ", end="")
        measure(lambda: get_tasks(fixture.path if hasattr(fixture, "path") else fixture.runtime.database))
        for label, command in (("Local command", "list tasks"), ("Conversation fallback", "Explain recursion"),
                               ("Memory read", "memory list"), ("Desktop disabled", "desktop windows")):
            print(label + ": ", end="")
            measure(lambda: handle_command(command, fixture.runtime.database))
        for label, route, payload in (
            ("ASGI local command", "/api/command", {"text": "list tasks"}),
            ("ASGI synthetic research", "/api/research", {"mode": "search", "topic": "Python"}),
            ("ASGI fake voice", "/api/voice/start", {}),
        ):
            samples = []
            for _ in range(25):
                start = time.perf_counter_ns()
                status, _, _ = await fixture.call(route, "POST", payload)
                if status != 200:
                    raise RuntimeError(f"{label} returned HTTP {status}")
                samples.append((time.perf_counter_ns() - start) / 1e6)
            print(label + ": ", end="")
            report(samples)
    finally:
        await fixture.lifespan.__aexit__(None, None, None)
        fixture.doCleanups()


if __name__ == "__main__":
    asyncio.run(main())
