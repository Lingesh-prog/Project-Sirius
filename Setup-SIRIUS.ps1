param(
    [switch]$Voice,
    [switch]$Model,
    [switch]$AI,
    [switch]$Companion,
    [switch]$NeuralVoice,
    [switch]$KokoroVoice
)

$ErrorActionPreference = 'Stop'

function Install-SiriusVoiceAsset($Url, $OutputPath, $Checksum) {
    if ((Test-Path -LiteralPath $OutputPath) -and (Get-FileHash -LiteralPath $OutputPath).Hash -eq $Checksum) {
        return
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutputPath) | Out-Null
    $partial = $OutputPath + '.part'
    & curl.exe --fail --location --silent --show-error --max-time 650 --continue-at - --output $partial $Url
    if ($LASTEXITCODE -ne 0) { throw 'An optional speech download was interrupted. Rerun setup to resume.' }
    if ((Get-FileHash -LiteralPath $partial).Hash -ne $Checksum) {
        throw "The optional speech download did not match its published checksum. Check $partial before retrying."
    }
    Move-Item -LiteralPath $partial -Destination $OutputPath -Force
}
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
    if ($Companion) {
        & $python -m pip install --disable-pip-version-check -r requirements-companion.txt
        if ($LASTEXITCODE -ne 0) { throw "The optional Windows companion dependencies could not be installed." }
    }
    if ($Voice -or $NeuralVoice -or $KokoroVoice) {
        & $python -m pip install --disable-pip-version-check -r requirements-voice.txt
        if ($LASTEXITCODE -ne 0) { throw 'Optional voice dependencies could not be installed.' }
    }
    if ($NeuralVoice) {
        $piper = Join-Path $PSScriptRoot 'models\piper-runtime\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $piper)) {
            & $python -m venv 'models/piper-runtime'
            if ($LASTEXITCODE -ne 0) { throw 'The separate Piper runtime could not be created.' }
        }
        & $piper -m pip install --disable-pip-version-check piper-tts==1.8.0
        if ($LASTEXITCODE -ne 0) { throw 'The optional Piper runtime could not be installed.' }
        $source = 'https://huggingface.co/rhasspy/piper-voices/resolve/3ec800d/en/en_US/libritts_r/medium'
        $piperModelFile = 'en_US-libritts_r-medium.onnx'
        Install-SiriusVoiceAsset "$source/$piperModelFile" "models/piper/$piperModelFile" '10bb85e071d616fcf4071f369f1799d0491492ab3c5d552ec19fb548fac13195'
        Install-SiriusVoiceAsset "$source/$piperModelFile.json" "models/piper/$piperModelFile.json" 'b471dc60d2d8335e819c393d196d6fbf792817f40051257b269878505bc9afb3'
    }
    if ($KokoroVoice) {
        & $python -m pip install --disable-pip-version-check -r requirements-neural-voice.txt
        if ($LASTEXITCODE -ne 0) { throw 'The optional Kokoro runtime could not be installed.' }
        $source = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1'
        Install-SiriusVoiceAsset "$source/kokoro-v1.0.int8.onnx" 'models/kokoro/kokoro-v1.0.int8.onnx' 'ae315a79b623f244700e4afb9246c46a26066782e049ba174bf3ba433970ee9c'
        Install-SiriusVoiceAsset "$source/voices-v1.0.bin" 'models/kokoro/voices-v1.0.bin' 'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d'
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
    Write-Host 'Setup complete. Open Start-SIRIUS-Companion.cmd on Windows or Start-SIRIUS.cmd for the browser.'
} finally {
    Pop-Location
}
