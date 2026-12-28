# HoyoVoice one-time setup (Windows). Run from the repo root:
#   powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = "Stop"
# Avoid a stream of changing progress bars in a screen reader's terminal.
$ProgressPreference = "SilentlyContinue"
$env:PYTHONUTF8 = "1"
# Windows PowerShell 5.1 can escape brackets in the current directory.
# Build literal paths from the script location even for temporary files.

function Write-SetupStep([int]$Number, [string]$Description) {
    $script:step = $Number
    Write-Host "Step $Number of 7. $Description"
}

trap {
    Write-Host "Setup stopped during step $step. $($_.Exception.Message)"
    Write-Host "Correct the error and run setup again. Verified model files are kept."
    exit 1
}

function Refresh-Path {
    # pull PATH changes made by installers into THIS session
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

function Install-Requirement([string]$Package) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Install App Installer from the Microsoft Store to get winget, then reopen this menu."
    }
    Write-Host "Installing $Package. Windows may ask for permission."
    & winget install --id $Package -e --accept-source-agreements --accept-package-agreements
    # "Already installed" can return nonzero if the launching terminal
    # predates the installer. Check the executable again in either case.
    if ($LASTEXITCODE -ne 0) { Write-Host "winget returned $LASTEXITCODE. Checking for an existing installation." }
    Refresh-Path
}

function Find-HoyoPython {
    # The new per-user interpreter can exist before either the shell or
    # the Python launcher has seen its PATH registration.
    $candidates = @("python3.13", "python3.12", "python3.11",
                    "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
                    "$env:ProgramFiles\Python313\python.exe", "python")
    foreach ($candidate in $candidates) {
        $cmd = Get-Command $candidate -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if (-not $cmd) { continue }
        # Don't launch the Microsoft Store stub when checking an empty PC.
        if ($cmd.Source -like "*\Microsoft\WindowsApps\python.exe" -and
            (Get-Item -LiteralPath $cmd.Source -ErrorAction SilentlyContinue).Length -eq 0) { continue }
        try {
            $v = & $cmd.Source -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v -eq "True") { return $cmd.Source }
        } catch { continue }
    }
}

Write-SetupStep 1 "Checking FFmpeg and Python."
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Install-Requirement "Gyan.FFmpeg"
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    # PATH refresh wasn't enough - locate the winget-installed binary and
    # add its bin dir to the user PATH (persistently) + this session
    $ffbin = Get-ChildItem -LiteralPath "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" `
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

$venv = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venv -PathType Leaf)) {
    $py = Find-HoyoPython
    if (-not $py) {
        Install-Requirement "Python.Python.3.13"
        $py = Find-HoyoPython
        if (-not $py) { throw "Python 3.11 or newer was not found. Check the winget result, then reopen this menu and run setup again." }
    }
    Write-Host "Using $py"
    & $py -m venv (Join-Path $PSScriptRoot ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment. Extract the ZIP to a writable folder first." }
}
Write-SetupStep 2 "Installing reader dependencies. This may take several minutes."
function Invoke-HoyoPython {
    # Windows PowerShell does not turn native nonzero exit codes into exceptions.
    & $venv @args
    if ($LASTEXITCODE -ne 0) { throw "Python failed (exit $LASTEXITCODE): $args" }
}
Invoke-HoyoPython -m pip install --upgrade pip -q
# kokoro-onnx bundles espeak-ng via espeakng-loader - no system install needed
Invoke-HoyoPython -m pip install -q `
    kokoro-onnx sounddevice soundfile pillow numpy `
    flask vaderSentiment rapidocr-onnxruntime wordfreq faster-whisper
Write-SetupStep 3 "Caching the English field dialogue recognizer, about 460 MB."
& $venv -c "from faster_whisper.utils import download_model; download_model('small.en')"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Field dialogue will read without VO matching until setup succeeds."
}

# The optional native OCR fallback has no winsdk wheel on some Python versions.
& $venv -m pip install -q --only-binary=:all: winsdk
if ($LASTEXITCODE -ne 0) {
    Write-Host "   (Windows native OCR unavailable - using RapidOCR)"
}

# The two wheels own the same files. A repeat setup can leave DirectML
# marked installed but missing its runtime after uninstalling the CPU wheel.
Write-SetupStep 4 "Checking optional GPU acceleration."
Invoke-HoyoPython -m pip uninstall -y -q onnxruntime
& $venv -m pip install -q --force-reinstall --no-deps onnxruntime-directml
$dml = $false
if ($LASTEXITCODE -eq 0) {
    & $venv -c "import onnxruntime as ort, sys; sys.exit(int('DmlExecutionProvider' not in ort.get_available_providers()))"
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
    $OutFile = Join-Path $PSScriptRoot $OutFile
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

Write-SetupStep 5 "Checking voice detection and speech models."
Get-Verified "https://github.com/snakers4/silero-vad/raw/bfdc0193023f121ea5b3cc7b176dbed570a68a59/src/silero_vad/data/silero_vad.onnx" `
    "tools\silero_vad.onnx" "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"

Write-Host "== downloading Kokoro TTS model (~340 MB total)"
[void][IO.Directory]::CreateDirectory((Join-Path $PSScriptRoot "models"))
$kokoroBase = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
Get-Verified "$kokoroBase/kokoro-v1.0.onnx" "models\kokoro-v1.0.onnx" `
    "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"
Get-Verified "$kokoroBase/voices-v1.0.bin" "models\voices-v1.0.bin" `
    "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"

# English recognition model (en_PP-OCRv5_mobile_rec, ONNX, ~8 MB). The rec
# model bundled with RapidOCR is Chinese-trained and fuses English words
# ("fora"); this one restores spaces at the source. ocrd_win.py picks it up
# from models\ automatically; delete the files to fall back.
Write-SetupStep 6 "Checking English text recognition, about 8 MB."
$recBase = "https://huggingface.co/monkt/paddleocr-onnx/resolve/main/languages/english"
Get-Verified "$recBase/rec.onnx" "models\rec_en.onnx" `
    "4e16deb22c4da6468bdca539b2cd3c8687825538b67109177c47d359ab994cd7"
Get-Verified "$recBase/dict.txt" "models\rec_en_dict.txt" `
    "e025a66d31f327ba0c232e03f407ae8d105e1e709e7ccb3f408aa778c24e70d6"

foreach ($dir in "captures", "tts_out") {
    [void][IO.Directory]::CreateDirectory((Join-Path $PSScriptRoot $dir))
}
Write-SetupStep 7 "Preparing the first session and checking capture devices."
$voices = Join-Path $PSScriptRoot "voices.json"
if (-not (Test-Path -LiteralPath $voices)) {
    # A failed merge must not look like an existing installation on retry.
    $starter = Join-Path $PSScriptRoot ".voices-starter-$([Guid]::NewGuid()).json"
    try {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot "voices.example.json") -Destination $starter
        Invoke-HoyoPython (Join-Path $PSScriptRoot "tools\pronounce_names.py") --voices $starter --write --offline
        Move-Item -LiteralPath $starter -Destination $voices
    } finally {
        if (Test-Path -LiteralPath $starter) { Remove-Item -LiteralPath $starter -Force }
    }
} else {
    Write-Host "Keeping existing settings, casting and pronunciations."
}
# ffmpeg prints the device list to stderr; with ErrorActionPreference=Stop,
# PS 5.1 turns redirected native stderr into a terminating NativeCommandError.
# Route through cmd so the 2>&1 merge happens outside PowerShell.
$devs = (cmd /c "ffmpeg -hide_banner -f dshow -list_devices true -i dummy 2>&1") | Out-String
if ($devs -match "(?i)shadowcast") {
    Write-Host "Found a ShadowCast device. Confirm the inputs in the browser."
} else {
    Write-Host "No ShadowCast listed. You can choose another HDMI card in the setup guide."
    Write-Host "Without a card, open preview\index.html for the offline preview."
}

Write-Host "Setup complete. Open HoyoVoice.cmd and press 3, or run:"
Write-Host ".\.venv\Scripts\python.exe hoyovoice.py guide"
