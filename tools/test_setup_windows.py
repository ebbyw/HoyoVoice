"""Exercise setup in a disposable folder without installing packages or opening devices."""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Shadow external commands in the child process. Keep the installer in charge
# of file moves, checksum verification, retries and preserving the user's cast.
SHIM = r'''
$global:havePython = $false
function Get-Command {
    param([string]$Name, $CommandType, $ErrorAction)
    if ($Name -eq 'ffmpeg') { return [pscustomobject]@{Source='Test ffmpeg'} }
    if ($Name -eq 'winget' -and $env:SCENARIO -ne 'missing') {
        return [pscustomobject]@{Source='Test winget'}
    }
    if ($Name -eq 'python3.13' -and ($global:havePython -or $env:SCENARIO -eq 'installed')) {
        return [pscustomobject]@{Source='Invoke-TestPython'}
    }
}
function winget {
    Write-Host "Test install $args"
    $global:LASTEXITCODE = 0
    $global:havePython = ($env:SCENARIO -ne 'nopath')
}
function cmd { if ($env:SCENARIO -eq 'installed') { Write-Output 'ShadowCast' } }
function Invoke-TestPython {
    $global:LASTEXITCODE = 0
    if ($args -match 'version_info') { return 'True' }
    if ($args -match 'pronounce_names') {
        if ($args -notcontains '--offline' -or $args -notcontains '--write') { throw 'Invalid seed' }
        $starter = $args[([array]::IndexOf($args, '--voices') + 1)]
        if (-not [IO.Path]::IsPathRooted($starter) -or -not [IO.File]::Exists($starter)) {
            throw 'Missing absolute starter file'
        }
        if ($env:SCENARIO -eq 'merge') { $global:LASTEXITCODE = 1 }
        Write-Host 'Seed pronunciations'
    }
    if ($env:SCENARIO -eq 'pip' -and $args -match 'kokoro-onnx') { $global:LASTEXITCODE = 1 }
    if ($env:SCENARIO -eq 'cpu' -and $args -contains 'install' -and $args -match 'onnxruntime-directml') {
        $global:LASTEXITCODE = 1
    }
}
function Invoke-WebRequest {
    param([switch]$UseBasicParsing, [string]$Uri, [string]$OutFile)
    Write-Host 'Test download'
    if (-not [IO.Path]::IsPathRooted($OutFile)) { throw 'Download needs an absolute path' }
    $data = if ($env:SCENARIO -eq 'corrupt') { 'damaged' } else { 'placeholder' }
    [IO.File]::WriteAllText($OutFile, $data, [Text.Encoding]::ASCII)
    if ($env:SCENARIO -eq 'interrupted') { throw 'Interrupted download' }
}
'''


def run(shell, folder, scenario, error=None):
    args = [shell, "-NonInteractive", "-NoProfile"]
    if os.name == "nt":
        args += ["-ExecutionPolicy", "Bypass"]
    args += ["-File", str(folder / "setup.ps1")]
    cwd = folder.parent if scenario == "installed" else folder
    result = subprocess.run(args, cwd=cwd, env=dict(os.environ, SCENARIO=scenario,
                            LOCALAPPDATA=str(folder), ProgramFiles=str(folder),
                            POWERSHELL_TELEMETRY_OPTOUT="1"), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace", timeout=30)
    log = result.stdout
    leftovers = list(folder.rglob("*.part.*")) + list(folder.glob(".voices-starter-*"))
    assert not leftovers, (scenario, leftovers, log)
    if error:
        assert result.returncode and "Setup stopped during step" in log, log
        assert error in log and "Setup complete" not in log, log
        assert not (folder / "voices.json").exists()
    else:
        assert result.returncode == 0 and "Setup complete" in log, log
        assert all(log.count(f"Step {step} of 7.") == 1 for step in range(1, 8)), log
        assert (folder / "voices.json").exists()
    return log


def check_installer(shell):
    source = (ROOT / "setup.ps1").read_text(encoding="ascii")
    (ROOT / "HoyoVoice.cmd").read_text(encoding="ascii")
    if not shell:
        print("skip  PowerShell not installed. Checked launcher encoding only.")
        return
    # PowerShell 5.1 can replace a Get-FileHash shim when it imports its
    # utility module. Exercise the real verifier with a tiny local payload.
    digest = hashlib.sha256(b"placeholder").hexdigest()
    source, downloads = re.subn(r'"[0-9a-f]{64}"', '"' + digest + '"', source)
    assert downloads == 5
    assert "& $venv " in source
    script = SHIM + source.replace("& $venv ", "& Invoke-TestPython ")
    cases = dict(new=None, installed=None, cpu=None, missing="App Installer",
                 nopath="Python 3.11 or newer", pip="Python failed",
                 corrupt="checksum mismatch", interrupted="Interrupted download", merge="Python failed")
    for mode, error in cases.items():
        with tempfile.TemporaryDirectory(prefix="HV setup ") as tmp:
            work = Path(tmp) / ("Ordinary folder" if mode == "installed" else "HoyoVoice [1]")
            work.mkdir()
            # A wildcard interpretation of [1] would silently choose this sibling.
            sibling = Path(tmp) / "HoyoVoice 1"
            sibling.mkdir()
            (work / "tools").mkdir()
            (work / "voices.example.json").write_text("{}", encoding="ascii")
            (work / "setup.ps1").write_text(script, encoding="ascii")
            log = run(shell, work, mode, error)
            if mode == "installed":
                assert "Found a ShadowCast" in log and "Test install" not in log
            elif mode == "cpu":
                assert "CPU onnxruntime" in log
            elif mode in ("corrupt", "interrupted"):
                assert not (work / "tools/silero_vad.onnx").exists()
                assert "Setup complete" in run(shell, work, "new")
            elif mode == "merge":
                assert "Seed pronunciations" in run(shell, work, "new")
            elif mode == "new":
                assert "Seed pronunciations" in log and log.count("Test download") == downloads
                assert (work / "tools/silero_vad.onnx").read_bytes() == b"placeholder"
                assert all((work / d).is_dir() for d in ("models", "captures", "tts_out"))
                (work / ".venv/Scripts").mkdir(parents=True)
                (work / ".venv/Scripts/python.exe").touch()
                voices = work / "voices.json"
                voices.write_bytes(b"existing cast")
                log = run(shell, work, "rerun")
                assert voices.read_bytes() == b"existing cast"
                assert all(s not in log for s in ("Test download", "Test install", "Seed pronunciations"))
                (work / "models/rec_en.onnx").write_bytes(b"incomplete")
                assert run(shell, work, "repair").count("Test download") == 1
                assert (work / "models/rec_en.onnx").read_bytes() == b"placeholder"
                assert voices.read_bytes() == b"existing cast"
            assert not list(sibling.iterdir())
    print("ok    Windows setup steps, repair, download checks, CPU fallback and retry after failure")


if __name__ == "__main__":
    check_installer(shutil.which("powershell.exe") or shutil.which("pwsh"))
