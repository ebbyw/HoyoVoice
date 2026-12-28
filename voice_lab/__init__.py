"""Standalone local audition studio. Does not import the capture loop."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / ".voice-lab"
MODELS = {
    "kokoro": "prince-canuma/Kokoro-82M",
    "director": "mlx-community/Qwen3-1.7B-4bit",
    "qwen": "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit",
    "vox": "mlx-community/VoxCPM2-8bit",
}
