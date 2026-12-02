param(
    [switch]$Voice,
    [switch]$Model,
    [switch]$AI
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        & py -3.13 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python 3.13 virtual environment.' }
    }
    & $python -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 13))'
    if ($LASTEXITCODE -ne 0) { throw 'The existing virtual environment does not use Python 3.13. It was preserved.' }
    & $python -m pip install --disable-pip-version-check -r requirements-app.txt
    if ($LASTEXITCODE -ne 0) { throw 'The local application dependencies could not be installed.' }
    if ($Voice) {
        & $python -m pip install --disable-pip-version-check -r requirements-voice.txt
        if ($LASTEXITCODE -ne 0) { throw 'Optional voice dependencies could not be installed.' }
    }
    if ($AI) {
        & $python -m pip install --disable-pip-version-check -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw 'Optional Gemini dependencies could not be installed.' }
    }
    if ($Model) {
        & $python -B -m app.voice.model_setup
        if ($LASTEXITCODE -ne 0) { throw 'The optional official speech model could not be installed.' }
    }
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'The virtual environment has dependency conflicts.' }
    & $python -B -c 'from app.voice.service import VoiceSession; print(VoiceSession.from_environment().status())'
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Voice configuration is unavailable. Offline text still works.' }
    Write-Host 'Setup complete. Double-click Start-SIRIUS.cmd to open the assistant.'
} finally {
    Pop-Location
}
