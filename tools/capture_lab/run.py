"""Build and start the Windows-only synthetic lab from the repository venv."""
import argparse
from pathlib import Path
import subprocess
import sys

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--independent", action="store_true",
                        help="Preselect independent capture without scene signals")
    parser.add_argument("--gpu", action="store_true",
                        help="Preselect the synthetic D3D11 GPU swapchain target (implies --independent)")
    parser.add_argument("--child-audio", action="store_true",
                        help="Preselect child-process audio tree mode")
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("The capture lab runs on Windows 11 x64.")
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file() or not (ROOT / "tools" / "silero_vad.onnx").is_file():
        raise SystemExit("Missing repository environment or Silero model. Run setup.ps1 first.")
    checks = LAB / "checks"
    for name in ("test_marker.py", "test_lab_vad.py"):
        subprocess.run([python, checks / name], cwd=ROOT, check=True)
    subprocess.run(["dotnet", "run", "--project", checks / "Checks.csproj"],
                   cwd=ROOT, check=True)
    output = LAB / "bin" / "windows-lab"
    subprocess.run(["dotnet", "build", LAB / "CaptureLab.csproj", "-c", "Release",
                    "-r", "win-x64", "--self-contained", "false", "-o", output],
                   cwd=ROOT, check=True)
    exe = output / "CaptureLab.exe"
    subprocess.Popen([exe, "--decoy"], cwd=ROOT)
    ctrl_args = [exe]
    if args.independent:
        ctrl_args.append("--independent")
    if args.gpu:
        ctrl_args.append("--gpu")
    if args.child_audio:
        ctrl_args.append("--child-audio")
    subprocess.Popen(ctrl_args, cwd=ROOT)


if __name__ == "__main__":
    main()
