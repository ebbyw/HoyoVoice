"""One continuous output device stream per confirmed Qwen utterance."""
from collections import deque
from contextlib import nullcontext
import sys
from threading import Event


def _com_scope():
    if sys.platform == "win32":
        from hv_platform.win32 import com_scope
        return com_scope()
    return nullcontext()


class RealtimeOutput:
    def __init__(self, player, first, recording):
        import sounddevice as sd

        self._sd = sd
        self._queue = deque()
        self._eof = False
        self.finished = Event()
        self.recorded = [] if recording else None
        self.starved = 0
        self.underflows = 0
        self._convert = lambda block: block
        self.rate = 24000
        # Windows' selected WASAPI endpoint may require a native rate or
        # stereo, and worker threads (like yield_watcher) need COM initialized
        # before PortAudio starts a WASAPI stream. Use the same order of
        # formats as buffered playback.
        with _com_scope():
            index = player._output_index() if hasattr(player, "_output_index") else None
            if index is not None:
                for rung, (_, make, extra) in enumerate(player._ladder(first, 24000)):
                    try:
                        data, rate = make()
                        self._start(data, rate, index, extra)
                    except Exception as exc:
                        print(f"[Qwen Realtime] output format unavailable: {exc}", flush=True)
                        continue
                    self._convert = lambda block: player._ladder(block, 24000)[rung][1]()[0]
                    return
                print("[Qwen Realtime] using default audio output", flush=True)
            self._start(first, 24000, None, None)

    def _start(self, first, rate, device, extra):
        channels = 1 if first.ndim == 1 else first.shape[1]
        self.rate = rate
        self._queue.clear()
        self._queue.append(first.reshape(-1, channels))
        self._channels = channels
        output = self._sd.OutputStream(
            samplerate=rate, channels=channels, device=device, extra_settings=extra,
            dtype="float32", callback=self._fill, finished_callback=self.finished.set)
        try:
            output.start()
        except Exception:
            output.close()
            raise
        self.output = output

    def feed(self, render):
        if self.finished.is_set() and not self._eof:
            raise RuntimeError("Realtime output disconnected")
        if not self._eof:
            clips, done = render.take()
            for clip in clips:
                self._queue.append(self._convert(clip).reshape(-1, self._channels))
            self._eof = done
        return self.finished.is_set()

    def _fill(self, out, frames, timing, status):
        # PortAudio's thread never waits for a decoder, the recorder or OCR.
        if status.output_underflow:
            self.underflows += 1
        at = 0
        final = self._eof
        while at < frames and self._queue:
            block = self._queue[0]
            n = min(len(block), frames - at)
            out[at:at+n] = block[:n]
            if n == len(block):
                self._queue.popleft()
            else:
                self._queue[0] = block[n:]
            at += n
        if at < frames:
            out[at:] = 0
            if not final:
                self.starved += frames - at
        recording = self.recorded
        if recording is not None:
            recording.append(out[:, 0].copy())
        if final and not self._queue:
            raise self._sd.CallbackStop

    def close(self):
        # An unplugged endpoint can reject both calls. Always release it
        # and let the playback watcher continue serving subsequent lines.
        with _com_scope():
            try:
                if not self.finished.is_set():
                    self.output.abort()
            except Exception as exc:
                print(f"[Qwen Realtime] abort failed: {exc}", flush=True)
            try:
                self.output.close()
            except Exception as exc:
                print(f"[Qwen Realtime] close failed: {exc}", flush=True)
        print(f"[Qwen Realtime] buffer ran dry for {1000*self.starved/self.rate:.0f} ms, "
              f"{self.underflows} device underflows", flush=True)
