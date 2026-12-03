"use strict";

const $ = id => document.getElementById(id);
const el = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};

let csrf = "";
let view = "overview";
let pending = null;
let caps = null;
let voiceRunning = false;
let voiceAbort = null;
let voiceTurn = null;
let handsFreeUntil = 0;
let handsFreeTimer = null;
let commandRunning = false;
let commandAbort = null;
let commandTurn = null;
let seenReminders = new Set();
let latestResearch = null;
let retryQuestion = "";

async function api(path, method = "GET", data = null) {
  const options = { method, credentials: "same-origin", cache: "no-store", headers: {} };
  if (method !== "GET") {
    options.headers["Content-Type"] = "application/json";
    if (csrf) options.headers["X-Sirius-CSRF"] = csrf;
    options.body = JSON.stringify(data ?? {});
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch (_) {
    throw Error("The local SIRIUS backend is unavailable. Start the Windows launcher.");
  }
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    const error = Error(detail.detail || "SIRIUS could not complete this request.");
    error.status = response.status;
    if (response.status === 401 && csrf && path !== "/api/pair") disconnect();
    throw error;
  }
  return response.json();
}

function feedback(message, error = false) {
  const node = $("feedback");
  node.hidden = !message;
  node.textContent = message;
  node.classList.toggle("error", error);
  if (message) node.scrollIntoView({ block: "nearest" });
}

function connection(ready, label) {
  $("connection").textContent = label;
  $("connection-dot").classList.toggle("online", ready);
}

function disconnect() {
  csrf = "";
  stopVoiceSession();
  caps = null;
  latestResearch = null;
  seenReminders = new Set();
  setApproval(null);
  $("sign-out").hidden = true;
  $("extra-pairing-code").hidden = true;
  $("extra-pairing-code").textContent = "";
  $("mic").disabled = true;
  for (const id of ["messages", "home-messages", "tasks-list", "reminders-list", "memory-list", "research-results", "activity", "upcoming"]) {
    $(id).replaceChildren();
  }
  $("desktop-result").textContent = "";
  $("pending-count").textContent = "—";
  $("overdue-count").textContent = "—";
  $("settings-form").reset();
  for (const kind of ["tasks", "reminders", "memory"]) {
    const form = $(kind + "-form");
    form.reset();
    form.dataset.id = "";
    delete form.dataset.originalTime;
  }
  connection(true, "Browser pairing required");
  if (!$("pair-dialog").open) $("pair-dialog").showModal();
}

function setApproval(approval) {
  pending = approval || null;
  $("approval").hidden = !pending;
  $("approval-text").textContent = pending ? pending.summary : "";
}

function sourceList(sources) {
  const list = el("ol", undefined, "sources");
  for (const source of sources || []) {
    const row = el("li");
    try {
      const url = new URL(source.url);
      if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) continue;
      const link = el("a", source.title || url.hostname);
      link.href = url.href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      row.append(link);
    } catch (_) {
      continue;
    }
    if (source.snippet) row.append(el("p", source.snippet));
    list.append(row);
  }
  return list;
}

function formattedText(node, value) {
  const fence = String.fromCharCode(96).repeat(3);
  const fragments = value.split(fence);
  fragments.forEach((fragment, index) => {
    if (index % 2 === 1) {
      const content = fragment.replace(/^[a-z0-9_+-]+\n/i, "").trimEnd();
      const pre = el("pre");
      pre.append(el("code", content));
      node.append(pre);
    } else {
      for (const block of fragment.split(/\n{2,}/)) {
        if (!block.trim()) continue;
        const heading = /^#{1,4} (.+)$/.exec(block.trim());
        node.append(heading ? el("h3", heading[1]) : el("p", block));
      }
    }
  });
}

function displayResponse(node, result) {
  formattedText(node, result.text || "");
  if (result.analysis) {
    node.append(el("h3", "AI synthesis"));
    formattedText(node, result.analysis);
  }
  if (result.sources?.length) node.append(sourceList(result.sources));
}

function messages(rows) {
  for (const [list, visible] of [[$("messages"), rows], [$("home-messages"), rows.slice(-6)]]) {
    list.replaceChildren();
    if (!visible.length) {
      const empty = el("li", undefined, "chat-empty");
      empty.append(el("h3", "Ready when you are"), el("p", "Ask a question, make a plan, or pick up a task."));
      list.append(empty);
    }
    for (const message of visible) {
      const item = el("li", undefined, "message " + (message.role === "user" ? "user" : "assistant"));
      item.append(el("strong", message.role === "user" ? "You" : "SIRIUS"));
      displayResponse(item, message);
      if (message.role === "assistant" && navigator.clipboard) {
        item.append(button("Copy", async () => {
          await navigator.clipboard.writeText(message.text + (message.analysis ? "\n\n" + message.analysis : ""));
          feedback("Copied.");
        }, "text-button copy-message"));
      }
      list.append(item);
    }
    list.scrollTop = list.scrollHeight;
  }
}

function stamp(value) {
  if (!value) return "No deadline";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function capabilityList(values) {
  const list = $("capability-list");
  list.replaceChildren();
  for (const [name, status] of values) {
    const row = el("li");
    row.append(el("b", name), document.createTextNode(" · " + status));
    list.append(row);
  }
}

async function refreshCaps() {
  caps = await api("/api/capabilities");
  const web = caps.web.enabled ? caps.web.provider + " · " + caps.web.search : "Disabled";
  $("search-provider").textContent = web;
  $("overview-heading").textContent = "What are we working on?";
  $("greeting").textContent = caps.ai
    ? "Local services are ready. Intelligence: " + (caps.ai_provider || "configured") + "."
    : "Local services are ready. General conversation needs a configured provider.";
  $("desktop-status").textContent = caps.desktop.status + " · " + (caps.desktop.enabled ? "Enabled" : "Off") +
    (caps.desktop.target ? " · " + caps.desktop.target : "");
  $("desktop-toggle").textContent = caps.desktop.enabled ? "Disable desktop access" : "Enable desktop access";
  $("desktop-windows").disabled = !caps.desktop.enabled;
  $("screen-review").disabled = !caps.desktop.enabled || !caps.desktop.target;
  for (const name of ["vscode", "browser"]) $("approve-" + name).checked = caps.desktop.approved_apps.includes(name);
  $("desktop-target").querySelector("button").disabled = !caps.desktop.enabled;
  $("diagnostics").textContent = (caps.ai ? "Intelligence: " + (caps.ai_provider || "configured") : "Intelligence: offline tools") + " · " + web + " · " + caps.voice.available;
  $("mobile-status").textContent = caps.mobile;
  $("voice-caption").textContent = caps.voice.ready
    ? (caps.voice.enabled ? "Manual recording is ready." : "Starting voice enables the microphone for this session.")
    : caps.voice.available;
  $("mic").textContent = caps.voice.ready && !caps.voice.enabled ? "Enable and start microphone" : "Start microphone";
  $("mic").disabled = voiceRunning || !caps.voice.ready;
  $("continuous-voice").disabled = voiceRunning || !caps.voice.ready;
  setVoice(caps.voice.state);
  capabilityList([["AI", caps.ai ? "Configured" : "Unavailable"], ["Web", web],
    ["Voice", caps.voice.ready ? (caps.voice.enabled ? "Ready" : "Off") : "Unavailable"],
    ["Desktop", caps.desktop.enabled ? "Enabled" : "Off"]]);
}

async function refreshOverview() {
  const [data, history] = await Promise.all([api("/api/dashboard"), api("/api/conversation")]);
  $("pending-count").textContent = data.pending_tasks;
  $("overdue-count").textContent = data.overdue_tasks;
  $("upcoming").replaceChildren(...(data.upcoming.length
    ? data.upcoming.slice(0, 3).map(row => el("li", row.text + " · " + stamp(row.remind_at)))
    : [el("li", "No upcoming reminders.")]));
  messages(history);
  const recent = [...data.notifications.slice(0, 2).map(item => "Reminder delivered · " + item.text),
    ...history.filter(row => row.role === "assistant").slice(-3).reverse().map(row => row.text.slice(0, 140))];
  $("activity").replaceChildren(...(recent.length ? recent.map(text => el("p", text)) : [el("p", "No recent activity.")]));
}

async function refreshView() {
  if (!csrf) return;
  const { authorization } = await api("/api/authorization");
  setApproval(authorization);
  if (view === "overview") await Promise.all([refreshOverview(), refreshCaps()]);
  else if (view === "conversation") messages(await api("/api/conversation"));
  else if (["tasks", "reminders", "memory"].includes(view)) await refreshRecords(view);
  else if (view === "settings") await settings();
  else if (view === "desktop" || view === "research") await refreshCaps();
}

async function openView(next, refresh = true) {
  if (next !== "settings") {
    $("extra-pairing-code").hidden = true;
    $("extra-pairing-code").textContent = "";
  }
  view = next;
  for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== next;
  for (const button of document.querySelectorAll("[data-view]")) {
    if (button.dataset.view === next) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  window.scrollTo(0, 0);
  feedback("");
  if (!refresh) return;
  try {
    await refreshView();
  } catch (error) {
    feedback(error.message, true);
  }
}

async function streamEvents(path, payload, signal, receive) {
  const response = await fetch(path, {
    method: "POST", credentials: "same-origin", cache: "no-store", signal,
    headers: {"Content-Type": "application/json", "X-Sirius-CSRF": csrf},
    body: JSON.stringify(payload),
  });
  if (!response.ok || !response.body) {
    if (response.status === 401) disconnect();
    const error = await response.json().catch(() => ({}));
    throw Error(error.detail || "SIRIUS could not start the request.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const {value, done} = await reader.read();
      buffer += decoder.decode(value, {stream: !done});
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (line) receive(JSON.parse(line));
      }
      if (done) break;
    }
  } finally {
    reader.releaseLock();
  }
}

async function sendCommand(text, desktop = false) {
  if (commandRunning || voiceRunning) return;
  commandRunning = true;
  commandAbort = new AbortController();
  let result = null;
  let answer = null;
  let cancelled = false;
  if (!desktop) {
    if (view !== "overview") await openView("conversation", false);
    const list = $(view === "overview" ? "home-messages" : "messages");
    list.append(el("li", text, "message user"));
    const provisional = el("li", undefined, "message assistant");
    answer = el("p", "Working on it…");
    provisional.append(el("strong", "SIRIUS"), answer);
    list.append(provisional);
    list.scrollTop = list.scrollHeight;
    $(view === "overview" ? "stop-home-command" : "stop-command").hidden = false;
  }
  try {
    await streamEvents("/api/command/stream", {text}, commandAbort.signal, event => {
      if (event.type === "status") {
        if (event.turn_id) commandTurn = event.turn_id;
        setVoice(event.state);
      }
      if (event.type === "delta" && answer) {
        if (answer.textContent === "Working on it…") answer.textContent = "";
        answer.append(document.createTextNode(event.text));
        const list = $("messages");
        if (list.scrollHeight - list.scrollTop - list.clientHeight < 180) list.scrollTop = list.scrollHeight;
      }
      if (event.type === "final") result = event.result;
      if (event.type === "cancelled") cancelled = true;
      if (event.type === "error") throw Error(event.text);
    });
    if (cancelled) {
      if (answer) answer.textContent = "Stopped.";
      return;
    }
    if (!result) throw Error("The connection ended before SIRIUS finished.");
    setApproval(result.authorization);
    if (desktop) $("desktop-result").textContent = result.text;
    await refreshView();
    feedback("");
  } catch (error) {
    if (error.name === "AbortError") {
      if (answer) answer.textContent = "Stopped.";
    } else {
      feedback(error.message, true);
      if (answer) answer.textContent = error.message;
      if (/^(explain |can you explain |teach me |give me an example|what is the difference between )/i.test(text)) {
        retryQuestion = text;
        $("retry-question").hidden = false;
      }
    }
  } finally {
    commandRunning = false;
    commandAbort = null;
    commandTurn = null;
    $("stop-command").hidden = true;
    $("stop-home-command").hidden = true;
    setVoice(pending ? "awaiting approval" : "idle");
  }
}

function stopTypedCommand() {
  const controller = commandAbort;
  if (!controller) return;
  const turn_id = commandTurn;
  controller.abort();
  if (turn_id) api("/api/command/cancel", "POST", {turn_id}).catch(() => {});
}
for (const id of ["stop-command", "stop-home-command"]) $(id).addEventListener("click", stopTypedCommand);

function button(text, action, css = "secondary") {
  const node = el("button", text, css);
  node.type = "button";
  node.addEventListener("click", async () => {
    node.disabled = true;
    try {
      await action();
    } catch (error) {
      feedback(error.message, true);
    } finally {
      node.disabled = false;
    }
  });
  return node;
}

function localInput(value) {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return "";
  return new Date(date.valueOf() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function beginEdit(kind, data) {
  const form = $(kind + "-form");
  form.dataset.id = data.id;
  for (const field of Object.keys(data)) {
    const input = form.elements.namedItem(field);
    if (input) input.value = field === "remind_at" ? localInput(data[field]) : (data[field] ?? "");
  }
  if (kind === "reminders") form.dataset.originalTime = data.remind_at;
  form.querySelector("h2").textContent = "Edit " + ({tasks:"task",reminders:"reminder",memory:"memory"}[kind]);
  form.querySelector("[type=reset]").hidden = false;
  form.querySelector("input").focus();
  form.scrollIntoView({block:"nearest"});
}

async function refreshRecords(kind) {
  const filter = kind === "tasks" && $("task-filter").value;
  const data = await api("/api/" + kind + (filter ? "?status=" + encodeURIComponent(filter) : ""));
  const list = $(kind + "-list");
  list.replaceChildren();
  if (!data.length) list.append(el("p", "No records in this view.", "subtle"));
  for (const item of data) {
    const row = el("article", undefined, "panel row" + (item.overdue ? " overdue" : ""));
    const body = el("div");
    body.append(el("h2", item.title || item.text || item.key));
    if (kind === "tasks") {
      if (item.description) body.append(el("p", item.description));
      body.append(el("p", [item.status, item.priority, stamp(item.due_date), item.overdue && "Overdue"].filter(Boolean).join(" · "), "subtle"));
    } else if (kind === "reminders") body.append(el("p", item.status + " · " + stamp(item.remind_at), "subtle"));
    else body.append(el("p", item.value));
    const actions = el("div", undefined, "form-actions");
    if (kind !== "reminders" || item.status === "Pending") actions.append(button("Edit", () => beginEdit(kind, item)));
    if (item.status === "Pending") actions.append(button("Complete", async () => {
      await api("/api/" + kind + "/" + item.id + "/complete", "POST");
      await refreshView();
    }));
    actions.append(button("Delete", async () => {
      const result = await api("/api/" + kind + "/" + item.id, "DELETE");
      setApproval(result.authorization);
      if (result.authorization) $("approval").scrollIntoView({block:"nearest"});
    }));
    row.append(body, actions);
    list.append(row);
  }
}

for (const kind of ["tasks", "reminders", "memory"]) {
  const form = $(kind + "-form");
  form.addEventListener("reset", () => {
    form.dataset.id = "";
    delete form.dataset.originalTime;
    form.querySelector("h2").textContent = "New " + ({tasks:"task",reminders:"reminder",memory:"memory"}[kind]);
    form.querySelector("[type=reset]").hidden = true;
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form));
    if (kind === "tasks") data.due_date = data.due_date || null;
    if (kind === "reminders" && form.dataset.originalTime && localInput(form.dataset.originalTime) === data.remind_at) {
      data.remind_at = form.dataset.originalTime;
    }
    try {
      const id = form.dataset.id;
      await api("/api/" + kind + (id ? "/" + id : ""), id ? "PUT" : "POST", data);
      form.reset();
      await refreshView();
      feedback("Saved.");
    } catch (error) {
      feedback(error.message, true);
    }
  });
}

async function settings() {
  const [{voice, capabilities, persist_history, personality}, devices, intelligence] = await Promise.all([
    api("/api/settings"), api("/api/voice/devices"), api("/api/intelligence")
  ]);
  const choice = $("intelligence-form").elements;
  choice.provider.value = intelligence.selection;
  choice.local_fallback.checked = intelligence.local_fallback;
  choice.model.replaceChildren(new Option("Automatic model", ""), ...intelligence.models.map(model => new Option(model, model)));
  if (intelligence.active === "ollama") choice.model.value = intelligence.model;
  else if (intelligence.fallback_model) choice.model.value = intelligence.fallback_model;
  choice.keep_alive.value = intelligence.keep_alive ?? "";
  $("warm-provider").disabled = intelligence.active !== "ollama" || !intelligence.keep_alive;
  $("intelligence-status").textContent = (intelligence.active === "offline" ? "Offline tools active." : "Active: " + intelligence.active + (intelligence.model ? " · " + intelligence.model : "") + ".")
    + (intelligence.ollama_reachable ? " Ollama is reachable locally." : " Ollama is unavailable.")
    + (intelligence.gemini_key_configured ? " Gemini key is configured." : " Gemini key is unset.");
  const form = $("settings-form");
  await refreshCaps();
  form.elements.microphone.replaceChildren(new Option("Default system input", ""),
    ...devices.microphones.map(device => new Option(device.name, device.id)));
  $("system-voices").replaceChildren(...devices.voices.map(voiceName => new Option(voiceName, voiceName)));
  for (const name of ["enabled", "speech", "allow_ai", "speak_content", "speak_typed"]) form.elements[name].checked = Boolean(voice && voice[name]);
  form.elements.memory_sharing.checked = capabilities.memory_sharing;
  form.elements.persist_history.checked = persist_history;
  form.elements.personality.value = personality || "calm";
  for (const name of ["rate", "volume", "voice_name", "microphone", "silence", "tts_provider", "neural_voice", "piper_voice"]) {
    if (voice) form.elements[name].value = voice[name] ?? "";
  }
}

function setVoice(state, level = 0) {
  $("microphone-level").hidden = state !== "listening";
  $("microphone-level").value = level;
  $("voice-panel").dataset.state = state;
  $("voice-state").textContent = (state || "idle").toUpperCase();
  $("companion-status").textContent = state === "idle" ? "Ready" : state;
  $("local-mode").textContent = state && state !== "idle" ? state.toUpperCase() : "LOCAL SESSION";
}

async function startVoice() {
  if (voiceRunning || commandRunning || !csrf) return;
  voiceRunning = true;
  voiceAbort = new AbortController();
  let offerFollowup = false;
  $("mic").disabled = true;
  $("continuous-voice").disabled = true;
  $("cancel-mic").hidden = false;
  const poll = setInterval(async () => {
    try {
      if (voiceRunning) {
        const progress = await api("/api/voice");
        setVoice(progress.state, progress.level);
      }
    } catch (_) {
      // The start request reports the network result.
    }
  }, 500);
  try {
    if (caps && !caps.voice.enabled) await api("/api/settings", "PUT", {enabled: true});
    let result = null;
    let reply = null;
    const list = $(view === "overview" ? "home-messages" : "messages");
    await streamEvents("/api/voice/stream", {}, voiceAbort.signal, event => {
      if (event.type === "status") {
        if (event.turn_id) voiceTurn = event.turn_id;
        setVoice(event.state);
      }
      if (event.type === "transcription") {
        setVoice("thinking");
        list.append(el("li", event.text, "message user"));
        const row = el("li", undefined, "message assistant");
        reply = el("p", "");
        row.append(el("strong", "SIRIUS"), reply);
        list.append(row);
      }
      if (event.type === "delta" && reply) reply.append(document.createTextNode(event.text));
      if (event.type === "transcription" || event.type === "delta") list.scrollTop = list.scrollHeight;
      if (event.type === "final") result = event.result;
      if (event.type === "error") throw Error(event.text);
      if (event.type === "cancelled" && reply) reply.textContent = "Voice interaction stopped.";
    });
    if (!result) return;
    setApproval(result.authorization);
    offerFollowup = !result.authorization && !result.feedback && !/^(No speech|Voice |The local|Microphone)/i.test(result.text);
    feedback(result.feedback || result.text);
    if (view === "overview") await refreshOverview();
    if (view === "conversation") messages(await api("/api/conversation"));
  } catch (error) {
    if (error.name !== "AbortError") feedback(error.message, true);
  } finally {
    clearInterval(poll);
    voiceRunning = false;
    voiceAbort = null;
    voiceTurn = null;
    $("cancel-mic").hidden = true;
    if (csrf) await refreshCaps().catch(error => feedback(error.message, true));
    if (offerFollowup && !document.hidden && Date.now() < handsFreeUntil) {
      setTimeout(() => {
        if (handsFreeUntil > Date.now() && !document.hidden) startVoice();
      }, 180);
    } else if (handsFreeUntil) {
      stopVoiceSession();
    }
  }
}

for (const id of ["quick-command", "chat-command"]) {
  $(id).addEventListener("submit", event => {
    event.preventDefault();
    if (commandRunning || voiceRunning) return;
    const input = event.target.elements.text;
    const value = input.value.trim();
    if (!value) return;
    input.value = "";
    sendCommand(value);
  });
}
for (const node of document.querySelectorAll("[data-view], [data-jump]")) {
  node.addEventListener("click", () => openView(node.dataset.view || node.dataset.jump));
}
for (const node of document.querySelectorAll("[data-command]")) {
  node.addEventListener("click", () => sendCommand(node.dataset.command));
}
$("task-filter").addEventListener("change", () => refreshRecords("tasks").catch(error => feedback(error.message,true)));
$("mic").addEventListener("click", startVoice);
function stopVoiceSession() {
  handsFreeUntil = 0;
  clearTimeout(handsFreeTimer);
  $("stop-voice-session").hidden = true;
  if (voiceRunning && csrf) {
    const turn_id = voiceTurn;
    voiceAbort?.abort();
    if (turn_id) api("/api/voice/cancel", "POST", {turn_id}).catch(error => feedback(error.message,true));
  }
}

$("continuous-voice").addEventListener("click", () => {
  if (voiceRunning || !caps?.voice.ready) return;
  handsFreeUntil = Date.now() + 60000;
  handsFreeTimer = setTimeout(stopVoiceSession, 60000);
  $("stop-voice-session").hidden = false;
  startVoice();
});
$("cancel-mic").addEventListener("click", stopVoiceSession);
$("stop-voice-session").addEventListener("click", stopVoiceSession);
document.addEventListener("visibilitychange", () => {
  if (document.hidden && handsFreeUntil) stopVoiceSession();
});
window.addEventListener("pagehide", () => {
  if (!voiceRunning || !voiceTurn || !csrf) return;
  fetch("/api/voice/cancel", {method:"POST", keepalive:true, credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Sirius-CSRF":csrf}, body:JSON.stringify({turn_id: voiceTurn})}).catch(() => {});
});
document.addEventListener("keydown", event => {
  if (event.code !== "Space" || !event.ctrlKey || !event.shiftKey || event.repeat || event.altKey || !csrf) return;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
  event.preventDefault();
  if (voiceRunning) stopVoiceSession();
  else if (caps?.voice.ready) openView("overview", false).then(() => startVoice());
});
$("remember-browser").addEventListener("click", async () => {
  try {
    await api("/api/session/remember", "POST");
    $("remember-browser").disabled = true;
    feedback("This browser is trusted for seven days. Sign out to revoke its access.");
  } catch (error) {
    feedback(error.message, true);
  }
});
$("desktop-toggle").addEventListener("click", () => sendCommand(caps?.desktop.enabled ? "desktop off" : "desktop on", true));
$("desktop-windows").addEventListener("click", () => sendCommand("desktop windows", true));
for (const name of ["vscode", "browser"]) {
  $("approve-" + name).addEventListener("change", event =>
    sendCommand("desktop apps " + name + (event.target.checked ? " on" : " off"), true));
}
$("desktop-target").addEventListener("submit", event => {
  event.preventDefault();
  sendCommand("desktop select " + event.target.elements.title.value.trim(), true);
});
$("appearance").addEventListener("change", event => document.body.classList.toggle("quiet",event.target.value === "quiet"));

$("settings-form").addEventListener("submit", async event => {
  event.preventDefault();
  const controls = event.target.elements;
  try {
    await api("/api/settings", "PUT", {enabled: controls.enabled.checked, speech: controls.speech.checked,
      rate: Number(controls.rate.value), volume: Number(controls.volume.value),
      voice_name: controls.voice_name.value.trim() || null, memory_sharing: controls.memory_sharing.checked,
      tts_provider: controls.tts_provider.value, neural_voice: controls.neural_voice.value,
      piper_voice: controls.piper_voice.value,
      microphone: controls.microphone.value === "" ? null : Number(controls.microphone.value),
      silence: Number(controls.silence.value), allow_ai: controls.allow_ai.checked,
      speak_content: controls.speak_content.checked, speak_typed: controls.speak_typed.checked,
      persist_history: controls.persist_history.checked,
      personality: controls.personality.value});
    await settings();
    feedback("Settings saved for this session.");
  } catch (error) {
    feedback(error.message, true);
  }
});

$("preview-voice").addEventListener("click", async () => {
  $("preview-voice").disabled = true;
  $("stop-preview").hidden = false;
  try {
    feedback((await api("/api/voice/preview", "POST")).text);
  } catch (error) {
    feedback(error.message, true);
  } finally {
    $("preview-voice").disabled = false;
    $("stop-preview").hidden = true;
  }
});
$("stop-preview").addEventListener("click", () => {
  api("/api/voice/cancel", "POST").catch(error => feedback(error.message, true));
});

$("intelligence-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const config = Object.fromEntries(new FormData(event.target));
    config.gemini_model = config.gemini_model.trim() || null;
    config.gemini_key = config.gemini_key.trim() || null;
    config.keep_alive = config.keep_alive === "" ? null : Number(config.keep_alive);
    config.local_fallback = event.target.elements.local_fallback.checked;
    event.target.elements.gemini_key.value = "";
    await api("/api/intelligence", "PUT", config);
    await settings();
    feedback("Intelligence settings updated.");
  } catch (error) {
    feedback(error.message, true);
  }
});
$("warm-provider").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  feedback("Loading the selected local model…");
  try {
    const result = await api("/api/intelligence/warm", "POST");
    feedback(result.text);
  } catch (error) {
    feedback(error.message, true);
  } finally {
    button.disabled = false;
  }
});
$("test-provider").addEventListener("click", async () => {
  $("test-provider").disabled = true;
  feedback("Checking provider connection…");
  try {
    const result = await api("/api/intelligence/test", "POST");
    feedback(result.text, !result.ok);
  } catch (error) {
    feedback(error.message, true);
  } finally {
    $("test-provider").disabled = false;
  }
});
$("pair-another-window").addEventListener("click", async () => {
  try {
    const result = await api("/api/session/pair-code", "POST");
    if (view !== "settings") return;
    $("extra-pairing-code").textContent = result.code + " · One use in the next 10 minutes";
    $("extra-pairing-code").hidden = false;
  } catch (error) {
    feedback(error.message, true);
  }
});
$("clear-conversation").addEventListener("click", async () => {
  if (!window.confirm("Clear this conversation and its saved local history?")) return;
  try {
    await api("/api/conversation/clear", "POST");
    await refreshView();
  } catch (error) {
    feedback(error.message, true);
  }
});
$("retry-question").addEventListener("click", () => {
  if (retryQuestion) sendCommand(retryQuestion);
});

$("research-form").addEventListener("submit", async event => {
  event.preventDefault();
  const submit = event.target.querySelector("[type=submit]");
  submit.disabled = true;
  const output = $("research-results");
  output.replaceChildren(el("p", "Retrieving public sources…"));
  try {
    latestResearch = await api("/api/research", "POST", Object.fromEntries(new FormData(event.target)));
    const result = el("article", undefined, "panel");
    displayResponse(result, latestResearch);
    output.replaceChildren(result);
  } catch (error) {
    output.replaceChildren(el("p", error.message));
  } finally {
    submit.disabled = false;
  }
});

async function decide(approve) {
  if (!pending) return;
  const token = pending.token;
  const reviewing = approve && pending.name === "screen.review";
  setApproval(null);
  if (reviewing) {
    setVoice("capturing approved window");
    feedback("Reading the approved window locally…");
  }
  try {
    const result = await api("/api/authorization/" + (approve ? "confirm" : "cancel"), "POST", approve ? {code:token} : {});
    if (view === "desktop") $("desktop-result").textContent = result.text;
    await refreshView();
    feedback(result.text);
  } catch (error) {
    feedback(error.message, true);
    await refreshView().catch(() => {});
  } finally {
    if (reviewing) setVoice("idle");
  }
}
$("screen-review").addEventListener("click", () => sendCommand("Explain the approved window.", true));
$("approve").addEventListener("click", () => decide(true));
$("decline").addEventListener("click", () => decide(false));
$("pair-dialog").addEventListener("cancel", event => event.preventDefault());
$("pair-form").addEventListener("submit", async event => {
  event.preventDefault();
  const submit = event.target.querySelector("[type=submit]");
  submit.disabled = true;
  try {
    const result = await api("/api/pair", "POST", {code:event.target.elements.code.value, remember:event.target.elements.remember.checked});
    event.target.reset();
    $("pair-feedback").textContent = "";
    await connected(result);
  } catch (error) {
    $("pair-feedback").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
$("sign-out").addEventListener("click", async () => {
  try {
    await api("/api/logout", "POST");
    disconnect();
    $("pair-feedback").textContent = "Signed out. Restart the launcher for a fresh pairing code.";
  } catch (error) {
    feedback(error.message, true);
  }
});

async function connected(session) {
  csrf = session.csrf;
  $("remember-browser").disabled = Boolean(session.remembered);
  if ($("pair-dialog").open) $("pair-dialog").close();
  $("sign-out").hidden = false;
  connection(true, "Local backend connected");
  await refreshView();
  const reminders = await api("/api/notifications");
  seenReminders = new Set(reminders.map(item => item.id));
}

async function start() {
  try {
    const health = await api("/health");
    if (!health.ready) throw Error("SIRIUS is starting. Refresh when the launcher reports ready.");
    try {
      await connected(await api("/api/session"));
    } catch (error) {
      if (error.status === 401) disconnect();
      else throw error;
    }
  } catch (error) {
    connection(false, "Local backend offline");
    setVoice("offline");
    $("overview-heading").textContent = "SIRIUS";
    $("greeting").textContent = "The interface is available. Start the local backend to use your assistant.";
    feedback(error.message, true);
  }
}

setInterval(() => {
  if (!csrf || document.hidden || $("workspace").hidden || commandRunning || voiceRunning) return;
  api("/api/notifications").then(items => {
    const delivered = items.find(item => !seenReminders.has(item.id));
    seenReminders = new Set(items.map(item => item.id));
    if (delivered) feedback("Reminder delivered · " + delivered.text);
    if (view === "overview") return refreshOverview();
  }).catch(() => connection(false, "Local backend unavailable"));
}, 30000);
function companionMode() {
  const controls = window.pywebview.api;
  let layout = "panel";
  document.body.classList.add("companion", "companion-panel");
  $("companion-bar").hidden = false;
  $("companion-dashboard").hidden = false;
  controls.pinned().then(value => $("companion-pin").setAttribute("aria-pressed", String(value)));

  function changeLayout(next) {
    layout = next;
    document.body.classList.toggle("companion-panel", next !== "full");
    $("companion-bar").hidden = next === "orb";
    $("companion-orb").hidden = next !== "orb";
    $("workspace").hidden = next === "orb";
    $("companion-layout").textContent = next === "full" ? "Panel" : "Full";
    if (next === "orb") stopVoiceSession();
    controls.layout(next);
  }

  $("companion-pin").addEventListener("click", async event => {
    const button = event.currentTarget;
    button.setAttribute("aria-pressed", String(await controls.pin()));
  });
  $("companion-collapse").addEventListener("click", () => changeLayout("orb"));
  $("companion-expand").addEventListener("click", () => changeLayout("panel"));
  $("companion-layout").addEventListener("click", () => changeLayout(layout === "full" ? "panel" : "full"));
  $("companion-minimize").addEventListener("click", () => {
    stopVoiceSession();
    controls.minimize();
  });
  $("companion-dashboard").addEventListener("click", () => changeLayout("full"));
  function openPanel() {
    if (layout === "orb") changeLayout("panel");
  }

  async function nativeExit() {
    stopVoiceSession();
    stopTypedCommand();
    if (voiceRunning && voiceTurn && csrf) {
      await Promise.race([api("/api/voice/cancel", "POST", {turn_id: voiceTurn}).catch(() => {}),
                          new Promise(resolve => setTimeout(resolve, 600))]);
    }
    controls.close();
  }

  $("companion-exit").addEventListener("click", nativeExit);
  window.addEventListener("sirius-native-open", openPanel);
  window.addEventListener("sirius-native-listen", () => {
    openPanel();
    if (!csrf || !caps?.voice.ready) {
      feedback("Pair SIRIUS and configure local voice input to start a recording.");
      return;
    }
    startVoice();
  });
  window.addEventListener("sirius-native-stop", () => {
    stopTypedCommand();
    stopVoiceSession();
    if (csrf && !voiceRunning) api("/api/voice/cancel", "POST").catch(() => {});
  });
  window.addEventListener("sirius-native-mute", async () => {
    stopVoiceSession();
    if (!csrf) return;
    try {
      await api("/api/voice/cancel", "POST");
      await api("/api/settings", "PUT", {enabled: false});
      await refreshCaps();
      feedback("Microphone muted. Start microphone deliberately to enable it again.");
    } catch (error) {
      feedback(error.message, true);
    }
  });
  window.addEventListener("sirius-native-status", () => {
    openPanel();
    feedback($("connection").textContent + " · " + $("voice-state").textContent);
  });
  window.addEventListener("sirius-native-exit", nativeExit);
  window.siriusNativeReady = true;
}

if (new URLSearchParams(location.search).get("companion") === "1") {
  window.addEventListener("pywebviewready", companionMode, {once: true});
} else if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
start();
