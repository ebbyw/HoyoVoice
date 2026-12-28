"""A single confirmed line, shared by its synthesis worker and the player."""
import threading
import time


class DialogueRender:
    """The worker only publishes audio. The gate owns the first play, and
    the player owns subsequent clips until Stop, replacement or late VO."""

    def __init__(self):
        self.ready = threading.Event()
        # ready also signals a failed render. Only actual samples count,
        # and streaming can publish long before the last sentence finishes.
        self.first_audio = None
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        self._clips = []
        self._done = False
        self.pcm = False
        self.error = None
        self.speed = None
        self.event = None
        self.actor = None
        self.mixed = False
        self._actors = set()

    def publish_pcm(self, audio, actor):
        # These are consecutive samples of ONE utterance. Never trim, pad,
        # or run voice effects on individual blocks.
        self.pcm = True
        self.publish(audio, 1., actor)

    def publish(self, audio, speed, actor):
        with self._lock:
            if not self.cancelled.is_set() and audio is not None and len(audio):
                self.speed = speed
                self._actors.add(actor)
                self._clips.append(audio)
                if self.first_audio is None:
                    self.first_audio = time.monotonic()
                self.ready.set()

    def finish(self):
        """For a worker that publishes its own clips: no more are coming."""
        with self._lock:
            self._done = True
            self.ready.set()

    def prepare(self, take):
        # Qwen serializes requests and checks cancellation between blocks.
        # A prediction never calls the regular Kokoro fallback on its own.
        try:
            take.worker.synth(take.text, take.actor, take.note, stream=self)
        except Exception as exc:
            self.error = type(exc).__name__
        finally:
            with self._lock:
                self._done = True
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
                    self.first_audio = time.monotonic()
                    self.speed = speed
                self._done = True
                self.ready.set()

    def take(self):
        """Drain in order, batching sentences already ready for one play."""
        with self._lock:
            clips, self._clips = self._clips, []
            # Only count clips handed to the player. A failure on a later
            # sentence can add Kokoro (None) after a Qwen opening.
            if clips and self._actors:
                self.actor = next((a for a in self._actors if a), None)
                self.mixed = len(self._actors) > 1
            done = self._done
        if self.pcm and len(clips) > 1:
            import numpy as np
            clips = [np.concatenate(clips)]
        return clips, done
