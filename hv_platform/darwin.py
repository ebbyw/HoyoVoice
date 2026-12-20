"""macOS backend: AVFoundation video (ffmpeg), CoreAudio audio (sox),
Apple Vision OCR daemon, Kokoro via MLX, afplay playback.

This is a straight extraction of the platform code that used to live in
live.py — behavior is intentionally identical.
"""
import json
import re
import signal
import subprocess
from pathlib import Path

from hv_platform.base import probe_regions, request_line


def list_devices():
    """Enumerate AVFoundation video + audio device names."""
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-f", "avfoundation",
         "-list_devices", "true", "-i", ""],
        capture_output=True, text=True)
    vid, aud, section = [], [], None
    for line in p.stderr.splitlines():
        if "video devices" in line:
            section = "v"
            continue
        if "audio devices" in line:
            section = "a"
            continue
        m = re.search(r"\[\d+\] (.+)$", line)
        if m and section == "v":
            vid.append(m.group(1))
        elif m and section == "a":
            aud.append(m.group(1))
    # No output list: afplay always plays on the system default output, so
    # the dashboard offers only that (macOS routes per-app from Audio MIDI
    # Setup / Sound settings instead).
    return vid, aud, []


class VideoCapture:
    def __init__(self, devices, frame_path, sample_fps):
        self.devices = devices          # live dict — reread on every spawn
        self.frame = frame_path
        self.fps = sample_fps
        self.proc = None

    def restart(self, record_path=None):
        self.kill()
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error",
               "-f", "avfoundation", "-framerate", "30",
               "-video_size", "1920x1080",   # native mode: no 4K scaling load
               "-i", self.devices["video"],
               "-map", "0:v", "-vf", f"fps={self.fps},scale=1920:-2",
               # explicit JPEG quality: without -q:v, ffmpeg falls back to its
               # default MJPEG rate control (measured 36.3 dB PSNR on dialogue
               # vs 42.6 dB at -q:v 2, with heavy 8x8 ringing around glyphs)
               "-q:v", "2",
               "-update", "1", "-atomic_writing", "1", "-y", str(self.frame)]
        if record_path:
            cmd += ["-map", "0:v", "-s", "1920x1080", "-r", "30",
                    "-c:v", "h264_videotoolbox", "-b:v", "6M",
                    "-y", str(record_path)]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL)

    def finalize(self, timeout=8.0):
        """SIGINT gives ffmpeg a clean MKV finalize."""
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
                raise  # a forced close must keep the raw take
        self.proc = None

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def kill(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None


class AudioCapture:
    """Bit-perfect continuous audio capture via CoreAudio (sox truncates
    the PCM file on each spawn). Never route this through ffmpeg — its
    AVFoundation audio input drops ~12% of samples."""

    def __init__(self, devices, pcm_path):
        self.devices = devices
        self.pcm = pcm_path
        self.proc = None

    def restart(self):
        self.kill()
        self.proc = subprocess.Popen(
            ["sox", "-q", "--buffer", "4096",
             "-t", "coreaudio", self.devices["audio"],
             "-t", "raw", "-b", "16", "-e", "signed", "-c", "2",
             "-r", "48000", str(self.pcm)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def kill(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None


class OcrDaemon:
    """Apple Vision daemon (tools/ocrd): image path (+ optional region) in,
    JSON blocks out."""

    # Vision reads the custom-words lexicon at spawn, so a casting change
    # can be picked up by restarting the daemon (cheap here — ocrd starts
    # in well under a second, unlike the Windows model load)
    uses_custom_words = True

    def __init__(self, root, custom_words):
        self.root = Path(root)
        self.custom_words = Path(custom_words)
        self.proc = None
        self._spawn()

    def restart(self):
        self.kill()
        self._spawn()

    def _spawn(self):
        self.regions = None             # re-probed after every spawn
        self.proc = subprocess.Popen(
            [str(self.root / "tools" / "ocrd"), str(self.custom_words)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, bufsize=1)

    def recognize(self, image_path, roi=None):
        """Blocks for the image, or for `roi` of it — {"x": (x0, x1),
        "y": (y0, y1)} in Vision-normalized space — with coordinates
        always normalized to the WHOLE image (the daemon remaps)."""
        try:
            self.proc.stdin.write(request_line(image_path, roi))
            raw = self.proc.stdout.readline()
        except (BrokenPipeError, OSError):
            raw = ""
        if not raw:
            print("OCR daemon died — respawning", flush=True)
            self.kill()
            self._spawn()
            return None
        return json.loads(raw)      # `null` (unreadable frame) → None

    def supports_regions(self):
        return probe_regions(self)

    def kill(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        self.proc = None


class Tts:
    """Kokoro-82M on the Apple Silicon GPU via mlx-audio."""

    def __init__(self):
        from mlx_audio.tts.generate import load_model
        import numpy as np
        self.np = np
        self.model = load_model("prince-canuma/Kokoro-82M")
        self.custom = {}                  # voice id → .safetensors path

    def register_voice(self, voice_id, path):
        """Installed voice packs: mlx-audio loads a voice straight from a
        path when it ends in .safetensors, so the id only has to be swapped
        for the path on the way into generate()."""
        self.custom[voice_id] = str(path)

    def forget_voice(self, voice_id):
        self.custom.pop(voice_id, None)

    def voice_style(self, voice_id):
        """The style tensor behind a voice: a registered pack's file, or the
        packaged model's own voices/<id>.safetensors in the HF cache (the
        same file mlx-audio loads when generate() gets the id)."""
        try:
            import voicepack
        except ImportError:      # imported outside live.py, which adds tools/
            import sys
            sys.path.insert(
                0, str(Path(__file__).resolve().parent.parent / "tools"))
            import voicepack
        path = self.custom.get(voice_id)
        if path is None:
            from huggingface_hub import hf_hub_download
            try:                 # the model is already downloaded; stay offline
                path = hf_hub_download("prince-canuma/Kokoro-82M",
                                       f"voices/{voice_id}.safetensors",
                                       local_files_only=True)
            except Exception:
                path = hf_hub_download("prince-canuma/Kokoro-82M",
                                       f"voices/{voice_id}.safetensors")
        return voicepack.normalize(voicepack.read(path))

    def synth(self, text, voice, speed):
        voice = self.custom.get(voice, voice)
        segs = [self.np.array(r.audio) for r in
                self.model.generate(text, voice=voice, speed=speed,
                                    lang_code="a")]
        if not segs:
            return None
        return self.np.concatenate(segs)


class Player:
    """afplay subprocess playback, always on the system default output
    (afplay has no device selection — devices["output"] is ignored here)."""

    def __init__(self, devices=None):
        self.devices = devices if devices is not None else {}
        self.proc = None

    def play(self, wav_path, audio=None, samplerate=24000):
        self.proc = subprocess.Popen(["afplay", str(wav_path)])

    def stop(self):
        interrupted = self.proc is not None and self.proc.poll() is None
        if interrupted:
            self.proc.kill()
        self.proc = None
        return interrupted

    @property
    def playing(self):
        return self.proc is not None and self.proc.poll() is None


def create_video_capture(devices, frame_path, sample_fps):
    return VideoCapture(devices, frame_path, sample_fps)


def create_audio_capture(devices, pcm_path):
    return AudioCapture(devices, pcm_path)


def create_ocr(root, custom_words):
    return OcrDaemon(root, custom_words)


def create_tts():
    return Tts()


def create_player(devices=None):
    return Player(devices)
