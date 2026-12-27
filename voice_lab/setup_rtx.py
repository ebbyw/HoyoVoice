"""Set up the separate Windows GPU worker from the reader's existing venv."""
import os
import struct
import subprocess
import sys

from . import HOME, ROOT


def setup():
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise SystemExit("Qwen.cmd needs 64-bit Windows with an NVIDIA GPU.")
    if not (3, 11) <= sys.version_info[:2] <= (3, 13):
        raise SystemExit("Use 64-bit Python 3.11, 3.12 or 3.13 to run -m voice_lab.setup_rtx.")
    env = dict(os.environ, HF_HOME=str(HOME / "huggingface"), HF_HUB_DOWNLOAD_TIMEOUT="180",
               HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_XET="1")
    folder = HOME / "rtx" / "venv"
    py = folder / "Scripts" / "python.exe"
    if not py.is_file():
        subprocess.run([sys.executable, "-m", "venv", folder], check=True)

    def run(*args):
        subprocess.run([py, "-m", *args], env=env, cwd=ROOT, check=True)

    print("Installing CUDA PyTorch in the private Qwen environment.", flush=True)
    run("pip", "install", "--upgrade", "pip")
    run("pip", "install", "torch==2.9.1", "torchaudio==2.9.1",
        "--index-url", "https://download.pytorch.org/whl/cu128")
    run("pip", "install", "qwen-tts==0.1.1", "transformers==4.57.3", "accelerate==1.12.0",
        "huggingface-hub>=0.34,<1", "numpy>=1.26,<2.4", "librosa>=0.11", "soundfile>=0.13")
    run("pip", "check")
    print("Checking the GPU and downloading Qwen3-TTS CustomVoice (about 4.5 GB).", flush=True)
    run("voice_lab.qwen_worker", "setup")


if __name__ == "__main__":
    setup()
