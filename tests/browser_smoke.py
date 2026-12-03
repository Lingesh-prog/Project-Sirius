"""Optional Edge CDP smoke test. Runs a disposable backend with simulated I/O."""

import argparse
import base64
import ctypes
import json
import os
import socket
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from threading import Thread
from urllib.request import ProxyHandler, build_opener

import uvicorn
from websockets.sync.client import connect

from app.application.api import create_app
from app.application.demo import demo_runtime


def wait_for(check, timeout=20):
    deadline = time.monotonic() + timeout
    error = None
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (OSError, ValueError, IndexError) as problem:
            error = problem
        time.sleep(0.12)
    raise AssertionError("Timed out waiting for the browser smoke step.") from error


class DevTools:
    def __init__(self, pipe):
        self.pipe = pipe
        self.number = 0
        self.errors = []

    def call(self, method, **params):
        self.number += 1
        self.pipe.send(json.dumps({"id": self.number, "method": method, "params": params}))
        while True:
            message = json.loads(self.pipe.recv(timeout=25))
            if message.get("method") == "Runtime.exceptionThrown":
                self.errors.append(message["params"]["exceptionDetails"].get("text"))
            if message.get("id") == self.number:
                if "error" in message:
                    raise RuntimeError(message["error"]["message"])
                return message.get("result", {})

    def value(self, code):
        response = self.call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in response:
            raise AssertionError("A browser evaluation failed.")
        return response.get("result", {}).get("value")

    def screenshot(self, output):
        screenshot = self.call("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        output.write_bytes(base64.b64decode(screenshot["data"]))


def process_working_set():
    if os.name != "nt":
        return None

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
            (name, ctypes.c_size_t) for name in (
                "peak", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile",
            )
        ]

    process = ctypes.windll.kernel32.GetCurrentProcess
    process.restype = ctypes.c_void_p
    memory = ctypes.windll.psapi.GetProcessMemoryInfo
    memory.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    return counters.working / 1024**2 if memory(process(), ctypes.byref(counters), counters.cb) else None


def smoke(edge, output):
    request = build_opener(ProxyHandler({}))
    with tempfile.TemporaryDirectory(prefix="sirius-browser-") as directory:
        root = Path(directory)
        runtime = demo_runtime(root / "demo.db")
        code = runtime.sessions.new_code()
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(uvicorn.Config(create_app(runtime, port=port), host="127.0.0.1",
                                              port=port, access_log=False, proxy_headers=False, log_level="error"))
        thread = Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
        start = time.perf_counter()
        thread.start()
        browser = None
        try:
            def health():
                with request.open(origin + "/health", timeout=0.5) as response:
                    return json.load(response)["ready"]

            wait_for(health)
            elapsed = time.perf_counter() - start
            idle_start = time.process_time()
            time.sleep(2)
            idle_cpu = time.process_time() - idle_start
            memory = process_working_set()
            print(f"Loopback ready in {elapsed:.3f} s. Idle CPU {idle_cpu:.3f} s over 2 seconds.")
            if memory is not None:
                print(f"Server harness working set {memory:.1f} MiB.")
            profile = root / "edge"
            browser = subprocess.Popen([
                str(edge), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
                "--disable-background-networking", "--disable-sync", "--remote-debugging-port=0",
                f"--user-data-dir={profile}", "about:blank",
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            debug = wait_for(lambda: (profile / "DevToolsActivePort").read_text().splitlines()[0])
            with request.open(f"http://127.0.0.1:{debug}/json/list", timeout=2) as reply:
                page = next(entry for entry in json.load(reply) if entry["type"] == "page")
            with connect(page["webSocketDebuggerUrl"], proxy=None, max_size=16 * 1024 * 1024) as pipe:
                client = DevTools(pipe)
                client.call("Runtime.enable")
                client.call("Page.enable")
                size = {"width": 1440, "height": 1050, "deviceScaleFactor": 1, "mobile": False}
                client.call("Emulation.setDeviceMetricsOverride", **size)
                client.call("Page.navigate", url=origin)
                wait_for(lambda: client.value("document.querySelector('#pair-dialog')?.open"))
                client.value("document.querySelector('[name=code]').value=" + json.dumps(code)
                             + ";document.querySelector('#pair-form').requestSubmit()")
                wait_for(lambda: client.value("document.querySelector('#pending-count').textContent === '3'"))
                client.screenshot(output / "sirius-desktop.png")
                acknowledgements = []
                for _ in range(9):
                    elapsed_ms = client.value("(async () => {"
                        "const start = performance.now();"
                        "document.querySelector('#quick-text').value = 'list tasks';"
                        "document.querySelector('#quick-command').requestSubmit();"
                        "await new Promise(requestAnimationFrame);"
                        "return document.querySelector('#home-messages .user') ? performance.now() - start : null;"
                        "})()")
                    if elapsed_ms is None:
                        raise AssertionError("The pending message was not visible by the next frame.")
                    acknowledgements.append(elapsed_ms)
                    wait_for(lambda: client.value("document.querySelector('#stop-home-command').hidden"))
                print(f"Browser acknowledgement: {statistics.median(acknowledgements):.1f} ms median, "
                      f"{max(acknowledgements):.1f} ms p95 over nine scripted turns.")
                client.value("document.querySelector('[data-view=tasks]').click()")
                wait_for(lambda: client.value("document.querySelector('#tasks-list').textContent.includes('Outline')"))
                client.value("document.querySelector('#tasks-form [name=title]').value='Browser regression';"
                             "document.querySelector('#tasks-form').requestSubmit()")
                wait_for(lambda: client.value("document.querySelector('#tasks-list').textContent.includes('Browser regression')"))
                client.value("[...document.querySelectorAll('#tasks-list button')].filter(b=>b.textContent==='Delete')[1]?.click()")
                wait_for(lambda: client.value("!document.querySelector('#approval').hidden"))
                client.value("document.querySelector('#decline').click()")
                wait_for(lambda: client.value("document.querySelector('#approval').hidden"))
                client.value("document.querySelector('[data-view=reminders]').click()")
                wait_for(lambda: client.value("document.querySelector('#reminders-list').textContent.includes('agenda')"))
                client.value("document.querySelector('#reminders-form [name=text]').value='Browser reminder';"
                             "document.querySelector('#reminders-form [name=remind_at]').value='2099-01-03T10:00';"
                             "document.querySelector('#reminders-form').requestSubmit()")
                wait_for(lambda: client.value("document.querySelector('#reminders-list').textContent.includes('Browser reminder')"))
                client.value("document.querySelector('[data-view=memory]').click()")
                wait_for(lambda: client.value("document.querySelector('#memory-list').textContent.includes('Evening study')"))
                client.value("document.querySelector('#memory-form [name=key]').value='Browser memory';"
                             "document.querySelector('#memory-form [name=value]').value='Synthetic value';"
                             "document.querySelector('#memory-form').requestSubmit()")
                wait_for(lambda: client.value("document.querySelector('#memory-list').textContent.includes('Browser memory')"))
                client.value("document.querySelector('[data-view=research]').click();"
                             "document.querySelector('#research-form [name=topic]').value='Python';"
                             "document.querySelector('#research-form').requestSubmit()")
                wait_for(lambda: client.value("document.querySelector('#research-results a')?.host === 'docs.python.org'"))
                client.value("document.querySelector('[data-view=overview]').click()")
                wait_for(lambda: client.value("!document.querySelector('#mic').disabled"))
                client.value("document.querySelector('#mic').click()")
                wait_for(lambda: client.value("document.querySelector('#voice-state').textContent === 'LISTENING'"))
                wait_for(lambda: client.value("document.querySelector('#cancel-mic').hidden"))
                client.value("document.querySelector('#quick-text').value='list tasks';"
                             "document.querySelector('#quick-command').requestSubmit()")
                wait_for(lambda: client.value("document.querySelector('#messages').textContent.includes('Browser regression')"))
                client.value("document.querySelector('[data-view=overview]').click()")
                client.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
                wait_for(lambda: client.value("window.innerWidth === 390 && document.documentElement.scrollWidth <= 390"))
                client.screenshot(output / "sirius-mobile.png")
                if client.errors:
                    raise AssertionError(client.errors)
                client.call("Browser.close")
            print("Browser flows passed at 1440x1050 and 390x844. Screenshots contain synthetic data.")
        finally:
            if browser is not None and browser.poll() is None:
                try:
                    browser.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    browser.terminate()
                    browser.wait(timeout=5)
            server.should_exit = True
            thread.join(10)
            listener.close()
            if thread.is_alive() or runtime.ready:
                raise RuntimeError("The synthetic server failed to shut down.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--edge", type=Path, default=Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    smoke(args.edge, args.output)
