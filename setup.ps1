# HoyoVoice one-time setup (Windows). Run from the repo root:
#   powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Refresh-Path {
    # pull PATH changes made by installers into THIS session
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

Write-Host "== checking prerequisites"
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Host "winget required (ships with Windows 10/11 App Installer)"; exit 1
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
    Refresh-Path
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    # PATH refresh wasn't enough - locate the winget-installed binary and
    # add its bin dir to the user PATH (persistently) + this session
    $ffbin = Get-ChildItem -Path "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" `
        -Recurse -Filter "ffmpeg.exe" -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty DirectoryName
    if ($ffbin) {
        Write-Host "adding ffmpeg to PATH: $ffbin"
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        if ($userPath -notlike "*$ffbin*") {
            [Environment]::SetEnvironmentVariable("Path", "$userPath;$ffbin", "User")
        }
        $env:Path += ";$ffbin"
    }
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "ERROR: ffmpeg still not found after install. Install it manually"
    Write-Host "(https://www.gyan.dev/ffmpeg/builds/, add its bin folder to PATH),"
    Write-Host "then re-run setup.ps1 in a new terminal."
    exit 1
}
Write-Host "ffmpeg: $((Get-Command ffmpeg).Source)"

# find Python 3.11+ (3.13 preferred, matching the macOS setup)
$py = $null
foreach ($cand in @("python3.13", "python3.12", "python3.11", "python")) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if ($cmd) {
        $v = & $cand -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
        if ($v -eq "True") { $py = $cand; break }
    }
}
if (-not $py) {
    winget install --id Python.Python.3.13 -e --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) { throw "Python installation failed" }
    Write-Host "Python installed - open a NEW terminal and re-run setup.ps1"; exit 1
}
Write-Host "using $py"

Write-Host "== creating venv + installing python deps"
if (-not (Test-Path ".venv")) {
    & $py -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment" }
}
function Invoke-HoyoPython {
    # Windows PowerShell does not turn native nonzero exit codes into exceptions.
    & .venv\Scripts\python.exe @args
    if ($LASTEXITCODE -ne 0) { throw "Python failed (exit $LASTEXITCODE): $args" }
}
Invoke-HoyoPython -m pip install --upgrade pip -q
# kokoro-onnx bundles espeak-ng via espeakng-loader - no system install needed
Invoke-HoyoPython -m pip install -q `
    kokoro-onnx sounddevice soundfile pillow numpy `
    flask vaderSentiment rapidocr-onnxruntime wordfreq faster-whisper
Write-Host "== caching English field dialogue recognizer"
& .venv\Scripts\python.exe -c "from faster_whisper.utils import download_model; download_model('small.en')"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Field dialogue will read without VO matching until setup succeeds."
}

# The optional native OCR fallback has no winsdk wheel on some Python versions.
& .venv\Scripts\python.exe -m pip install -q --only-binary=:all: winsdk
if ($LASTEXITCODE -ne 0) {
    Write-Host "   (Windows native OCR unavailable - using RapidOCR)"
}

# The two wheels own the same files. A repeat setup can leave DirectML
# marked installed but missing its runtime after uninstalling the CPU wheel.
Write-Host "== installing DirectML (GPU OCR acceleration, optional)"
Invoke-HoyoPython -m pip uninstall -y -q onnxruntime
& .venv\Scripts\python.exe -m pip install -q --force-reinstall --no-deps onnxruntime-directml
$dml = $false
if ($LASTEXITCODE -eq 0) {
    & .venv\Scripts\python.exe -c "import onnxruntime as ort, sys; sys.exit(int('DmlExecutionProvider' not in ort.get_available_providers()))"
    $dml = $LASTEXITCODE -eq 0
}
if (-not $dml) {
    Write-Host "   (DirectML unavailable - installing CPU onnxruntime)"
    Invoke-HoyoPython -m pip uninstall -y -q onnxruntime-directml
    Invoke-HoyoPython -m pip install -q onnxruntime
}
Invoke-HoyoPython -c "import onnxruntime as ort; assert 'CPUExecutionProvider' in ort.get_available_providers()"
Write-Host "   DirectML active: $dml"

# Verify existing files too. An interrupted download used to pass on the
# next setup just because the destination existed.
function Get-Verified($Uri, $OutFile, $Sha256) {
    if ((Test-Path -LiteralPath $OutFile -PathType Leaf) -and
        ((Get-FileHash -Algorithm SHA256 -LiteralPath $OutFile).Hash -eq $Sha256)) {
        return
    }
    $part = "$OutFile.part.$([Guid]::NewGuid())"
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $Uri -OutFile $part
        $got = (Get-FileHash -Algorithm SHA256 -LiteralPath $part).Hash
        if ($got -ne $Sha256) {
            throw "$OutFile checksum mismatch - download corrupted or file changed upstream"
        }
        Move-Item -LiteralPath $part -Destination $OutFile -Force
    } finally {
        if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part }
    }
}

Write-Host "== downloading Silero VAD model"
Get-Verified "https://github.com/snakers4/silero-vad/raw/bfdc0193023f121ea5b3cc7b176dbed570a68a59/src/silero_vad/data/silero_vad.onnx" `
    "tools\silero_vad.onnx" "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"

Write-Host "== downloading Kokoro TTS model (~340 MB total)"
New-Item -ItemType Directory -Force -Path "models" | Out-Null
$kokoroBase = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
Get-Verified "$kokoroBase/kokoro-v1.0.onnx" "models\kokoro-v1.0.onnx" `
    "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"
Get-Verified "$kokoroBase/voices-v1.0.bin" "models\voices-v1.0.bin" `
    "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"

# English recognition model (en_PP-OCRv5_mobile_rec, ONNX, ~8 MB). The rec
# model bundled with RapidOCR is Chinese-trained and fuses English words
# ("fora"); this one restores spaces at the source. ocrd_win.py picks it up
# from models\ automatically; delete the files to fall back.
Write-Host "== downloading English OCR recognition model (~8 MB)"
$recBase = "https://huggingface.co/monkt/paddleocr-onnx/resolve/main/languages/english"
Get-Verified "$recBase/rec.onnx" "models\rec_en.onnx" `
    "4e16deb22c4da6468bdca539b2cd3c8687825538b67109177c47d359ab994cd7"
Get-Verified "$recBase/dict.txt" "models\rec_en_dict.txt" `
    "e025a66d31f327ba0c232e03f407ae8d105e1e709e7ccb3f408aa778c24e70d6"

New-Item -ItemType Directory -Force -Path "captures", "tts_out" | Out-Null
if (-not (Test-Path "voices.json")) { Copy-Item "voices.example.json" "voices.json" }

Write-Host "== verifying capture device"
# ffmpeg prints the device list to stderr; with ErrorActionPreference=Stop,
# PS 5.1 turns redirected native stderr into a terminating NativeCommandError.
# Route through cmd so the 2>&1 merge happens outside PowerShell.
$devs = (cmd /c "ffmpeg -hide_banner -f dshow -list_devices true -i dummy 2>&1") | Out-String
if ($devs -match "(?i)shadowcast") {
    Write-Host "capture card found"
} else {
    Write-Host "WARNING: no ShadowCast device found - plug in your capture card (any UVC device works; pick it in the dashboard)"
}

Write-Host ""
Write-Host "Setup complete. Start with: python hoyovoice.py start"
Write-Host "Local dashboard: http://127.0.0.1:8470  (no inbound firewall rule needed)"
