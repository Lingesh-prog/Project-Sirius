"""Run Windows WebView2 smoke checks and capture only the synthetic app content."""

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from threading import Event
from unittest.mock import patch

from app.application.demo import demo_runtime
from app.application.security import SessionStore
from app.companion import __main__ as companion


def wait_for(check, description, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError(description)


def in_ui(window, callback):
    from System import Action
    from webview.platforms.winforms import BrowserView

    result = []
    ready = Event()
    form = BrowserView.instances[window.uid]

    def capture():
        try:
            result.append(callback(form.webview.CoreWebView2))
        except Exception as error:
            result.append(error)
        finally:
            ready.set()

    form.BeginInvoke(Action(capture))
    if not ready.wait(10):
        raise TimeoutError("WebView2 did not respond.")
    if isinstance(result[0], Exception):
        raise result[0]
    return result[0]


def screenshot(window, output):
    task = in_ui(window, lambda core: core.CallDevToolsProtocolMethodAsync("Page.captureScreenshot", "{}"))
    result = task.GetAwaiter().GetResult()
    output.write_bytes(base64.b64decode(json.loads(result)["data"]))


def resources(window):
    from System.Diagnostics import Process

    child_ids = in_ui(window, lambda core: [item.ProcessId for item in core.Environment.GetProcessInfos()])
    processes = [Process.GetCurrentProcess(), *(Process.GetProcessById(pid) for pid in set(child_ids))]
    return [process.WorkingSet64 / (1024 ** 2) for process in processes], [
        process.TotalProcessorTime.TotalSeconds for process in processes
    ]


def main():
    import webview

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18768)
    options = parser.parse_args()
    options.output.mkdir(parents=True, exist_ok=True)
    start = webview.start
    new_code = SessionStore.new_code
    code = None
    errors = []
    completed = Event()
    launched = time.monotonic()

    def fixture_code(store):
        nonlocal code
        code = new_code(store)
        return code

    class DemoAssistant:
        provider = "demo"

        def stream_text(self, prompt, *, cancel, **options):
            yield "Here’s a simple approach. "
            yield "Start with one clear goal, then write down the smallest next step. "
            yield "If it takes more than ten minutes, split it into two steps."

    def demo(database):
        runtime = demo_runtime(database)
        runtime._ai_option = DemoAssistant()
        return runtime

    def wrapped(background, **kwargs):
        def probe():
            window = webview.windows[0]
            presence = background.__self__
            try:
                background()
                wait_for(lambda: window.evaluate_js("Boolean(window.siriusNativeReady)"), "Native bridge did not load.")
                print(f"Companion DOM and bridge ready in {time.monotonic() - launched:.3f} s")
                assert webview.renderer == "edgechromium"
                wait_for(lambda: window.evaluate_js("document.getElementById('pair-dialog').open"),
                         "Unpaired companion did not request pairing.")
                window.evaluate_js(
                    f"document.getElementById('pair-form').elements.code.value = {json.dumps(code)};"
                    "document.getElementById('pair-form').requestSubmit();"
                )
                wait_for(lambda: window.evaluate_js("!document.getElementById('sign-out').hidden"),
                         "Disposable pairing did not succeed.")
                window.evaluate_js("document.getElementById('quick-text').value = 'Explain how to plan my next step.';"
                                   "document.getElementById('quick-command').requestSubmit();")
                wait_for(lambda: window.evaluate_js("document.getElementById('home-messages').innerText.includes('split it')"),
                         "The authenticated native conversation did not show the synthetic streamed reply.")
                screenshot(window, options.output / "companion-panel.png")
                window.evaluate_js("document.getElementById('companion-collapse').click()")
                wait_for(lambda: window.width < 200, "The orb did not resize the window.")
                screenshot(window, options.output / "companion-orb.png")
                begin_ram, begin_cpu = resources(window)
                time.sleep(2)
                _, end_cpu = resources(window)
                print(f"Orb working set Python {begin_ram[0]:.1f} MiB, WebView2 {sum(begin_ram[1:]):.1f} MiB")
                print(f"Orb idle CPU Python {end_cpu[0] - begin_cpu[0]:.3f} s, "
                      f"WebView2 {sum(end_cpu[1:]) - sum(begin_cpu[1:]):.3f} s per 2 s")
                assert presence.tray.visible
                assert presence.shortcut.registered
                kernel, handle = presence.activation
                kernel.SetEvent(handle)
                wait_for(lambda: window.width >= 400, "The duplicate launch signal did not restore the panel.")
                window.evaluate_js("document.getElementById('companion-layout').click()")
                wait_for(lambda: window.width >= 900, "Full dashboard did not resize the companion.")
                screenshot(window, options.output / "companion-dashboard.png")
                presence.exit()
            except Exception as error:
                errors.append(error)
                window.destroy()
            finally:
                completed.set()

        return start(probe, **kwargs)

    arguments = ["companion", "--demo", "--port", str(options.port), "--hotkey", "Ctrl+Alt+F9"]
    with patch.object(webview, "start", wrapped), patch.object(SessionStore, "new_code", fixture_code), patch.object(
        sys, "argv", arguments
    ), patch.object(companion, "print", create=True), patch("app.application.demo.demo_runtime", demo):
        companion.main()
    if errors:
        raise errors[0]
    assert completed.is_set()
    assert not companion._ready(f"http://127.0.0.1:{options.port}"), "The owned backend survived exit."
    print("Native companion smoke passed.")


if __name__ == "__main__":
    main()
