"""Read a bounded set of visible UI Automation control names in one approved window."""

import json
import os
import re
import time
from collections import deque
from pathlib import Path

from app.tools.desktop import service as desktop


_CONTROL_TYPES = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50018, 50031}
_MAX_NODES = 96
_QUERY = re.compile(r"find (?:(?:a|an|the) )?(?:(?:visible|approved) )*control(?: (?:named|called) (.+))?", re.I)


def control_request(command, actions, trusted_text):
    match = _QUERY.fullmatch(command.strip().rstrip(".!?"))
    if not match:
        return None
    query = (match[1] or "").strip(' "')
    if len(query) > 120 or any(not char.isprintable() for char in query):
        return "Use a visible control name of at most 120 characters."
    if not trusted_text or actions is None or not actions.desktop_enabled:
        return "Enable desktop access and request the control lookup through trusted text."
    target = actions.desktop_target
    if target is None:
        return "Select the intended window under Computer control first."

    def execute():
        if not actions.desktop_enabled or actions.desktop_target != target:
            return "The approved desktop target changed. No controls were inspected."
        try:
            with desktop.use_target(target):
                choices = desktop.read_controls(_read_controls)
        except ImportError:
            return "Control lookup requires the optional Windows accessibility dependency."
        except ValueError as error:
            return str(error)
        except (OSError, RuntimeError, AttributeError):
            return "Windows could not read the approved window's accessibility controls."
        return format_controls(choices, query)

    return actions.propose("desktop.inspect_controls",
                           f"Read available control names in {json.dumps(target.title)} once?", execute)


def format_controls(choices, query):
    needle = query.casefold()
    if needle:
        exact = [item for item in choices if needle in (item[0].casefold(), item[1].casefold())]
        choices = exact or [item for item in choices if needle in item[0].casefold()]
    if not choices:
        return "No matching visible accessibility control was found in the approved window."
    lines = ["Multiple controls match:" if query and len(choices) > 1 else "Visible controls:"]
    lines.extend(f"• {name}" + (f" (automation ID {identity})" if identity else "")
                 for name, identity in choices[:10])
    return "\n".join(lines)


def _read_controls(target):
    from comtypes import COMError, CoInitialize, CoUninitialize
    from comtypes.client import CreateObject, GetModule

    CoInitialize()
    try:
        library = GetModule(str(Path(os.environ["SystemRoot"]) / "System32" / "UIAutomationCore.dll"))
        automation = CreateObject(library.CUIAutomation8, interface=library.IUIAutomation2)
        automation.ConnectionTimeout = 1000
        automation.TransactionTimeout = 1200
        root = automation.ElementFromHandle(target.handle)
        pid = root.CurrentProcessId
        walker = automation.ControlViewWalker
        nodes = deque([walker.GetFirstChildElement(root)])
        controls = []
        deadline = time.monotonic() + 2.5
        for _ in range(_MAX_NODES):
            if not nodes or time.monotonic() >= deadline:
                break
            node = nodes.popleft()
            if not node:
                continue
            nodes.append(walker.GetNextSiblingElement(node))
            if node.CurrentProcessId != pid or node.CurrentIsPassword:
                continue
            nodes.append(walker.GetFirstChildElement(node))
            if node.CurrentIsOffscreen or node.CurrentControlType not in _CONTROL_TYPES:
                continue
            name = _clean(node.CurrentName)
            if name:
                controls.append((name, _clean(node.CurrentAutomationId)))
        return controls
    except COMError:
        raise RuntimeError("The accessibility provider is unavailable.") from None
    finally:
        CoUninitialize()


def _clean(value):
    return "".join(char for char in (value or "") if char.isprintable()).strip()[:120]
