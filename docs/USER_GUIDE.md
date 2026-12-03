# SIRIUS user guide

For the R2 candidate on Windows, open `Start-SIRIUS-Companion.cmd`. Pair using
the console's one-time code. An already paired window can issue another code
under **Settings**. **Full** opens the dashboard, **Orb** collapses the
chat, and **Pin** keeps it above other windows. **Ctrl+Alt+Space** restores the
panel. The tray's **Exit completely** closes the companion's owned backend.

Run `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Setup-SIRIUS.ps1 -Model -NeuralVoice`
to enable the optional local voice
paths. Select Piper in **Settings → Voice and privacy**, save, and try the
preview. The R2 checklist includes a deliberate microphone and playback check.
See [R2 acceptance](R2_ACCEPTANCE.md).

## First launch

1. Open the repository folder and double-click **Start-SIRIUS.cmd**. Python 3.13
   must be installed. The launcher creates a project venv if it is missing.
2. Copy the one-time pairing code from the launcher console into the browser.
   The code expires in ten minutes. Ordinary sessions expire after 12 hours.
   Opt into **Remember this browser** for seven days of local trust across
   restarts. Sign out revokes trust. Saved conversation history is a separate
   opt-in and can be cleared under Conversation.
3. Use the Overview input. Try “Explain machine learning,” then “Make it
   simpler.” Settings can choose Ollama, Gemini or offline tools and test the
   connection. Cold local model loading may take several seconds. SIRIUS
   shows text as it arrives. Press **Stop** to cancel.

Keep the console open for reminder delivery. Press Ctrl+C there to stop the
server. If you sign out or the code expires, restart the launcher to obtain
a new code. The app and terminal share the database and cannot run their
schedulers against it at the same time.

## Talk to SIRIUS

In PowerShell run `.\Setup-SIRIUS.ps1 -Voice -Model` once if voice is missing.
The setup command keeps the existing venv and environment files. It installs
the optional microphone, recognizer and SAPI packages and downloads the
official English model to the ignored `models` directory. The selected model
is **vosk-model-small-en-us-0.15**, Apache 2.0, advertised as 40 MB. The observed
archive was 41,205,931 bytes, with SHA-256
`30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498`.
The publisher's model list supplies the license and download link. The installer
bounds download and extraction, verifies ZIP integrity on extraction, and
preserves an existing model. The hash above records the downloaded artifact.
[Official Vosk models](https://alphacephei.com/vosk/models)

On the Dashboard, select **Enable and start microphone** or **Start microphone**,
then say a short sentence. The button controls the microphone on the laptop
running SIRIUS. After processing, the response appears in the interface. Select
**Settings**, enable **Speak voice responses**, then save to hear the next
response. Select a microphone and preview your saved Windows voice in Settings.
Use **Hands-free conversation** for up to one minute of explicit half-duplex
follow-ups. **Stop conversation** ends the session. Ctrl+Shift+Space works
when this browser page has focus. Voice-to-AI and speaking full replies can
be enabled separately in Settings.

For a separate hardware check, run the following command and explicitly choose
`record` or `speak` in the terminal.

```powershell
.\.venv\Scripts\python.exe -B -m app.application --hardware
```

## Research and desktop control

Use **Research** to run a public search, compare the first readable sources,
or read one public URL. Select links to verify a result. Set
`SIRIUS_WEB_PROVIDER=brave` and provide `SIRIUS_BRAVE_SEARCH_KEY` for a general
web index. The default provider searches English Wikipedia. Gemini is optional.
Without it, the research view shows the actual excerpts and source links.

Use **Computer control** to inspect availability and manually enable desktop
access. Select one unique window, then request a supported action in the
conversation. Optional VS Code and default-browser launches are enabled
individually in Computer control and still require one-time approval.
Read the approval card and choose **Approve once** or **Cancel**.
Keep the intended window and foreground state steady while approving desktop
input. Voice cannot approve a pending action.

## Installation and diagnostics

In supported browsers, choose the browser's **Install SIRIUS** control to
install the local PWA. The launcher still runs the backend. Mobile-sized
layouts are supported, with remote pairing disabled for this release. For a
desktop shortcut, run `.\Create-SIRIUS-Shortcut.ps1` explicitly.

Run a synthetic demonstration with `.\.venv\Scripts\python.exe -B -m app.application --demo`.
It starts on loopback port 8766 and uses a disposable database and fake
providers. Run offline regression tests with
`.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v`.
