"""A single confirmed line, shared by its synthesis worker and the player."""
import threading


class DialogueRender:
    """The worker only publishes audio. The gate owns the first play, and
    the player owns subsequent clips until Stop, replacement or late VO."""

    def __init__(self):
        self.ready = threading.Event()
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        self._clips = []
        self._done = False
        self.error = None
        self.speed = None

    def publish(self, audio, speed):
        with self._lock:
            if not self.cancelled.is_set() and audio is not None and len(audio):
                self.speed = speed
                self._clips.append(audio)
                self.ready.set()

    def run(self, speech, text, voice, base_speed, stream, *, dialogue=True, note=None):
        audio = None
        try:
            audio, speed, _ = speech.synth(
                text, voice, base_speed, stream=self if stream else None,
                dialogue=dialogue, note=note)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            if self.ready.is_set() and not self.cancelled.is_set():
                print(f"[dialogue continuation failed — {self.error}]", flush=True)
        finally:
            with self._lock:
                if not self.ready.is_set() and audio is not None and len(audio):
                    self._clips.append(audio)
                    self.speed = speed
                self._done = True
                self.ready.set()

    def take(self):
        """Drain in order, batching sentences already ready for one play."""
        with self._lock:
            clips, self._clips = self._clips, []
            return clips, self._done
