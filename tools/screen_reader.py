"""Manual screen narration. Only the capture loop may touch OCR or playback."""
import textwrap
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from screen_capture import recognize_screen
from screen_text import ordered_text


def chunks(text):
    # Keep labels separate in speech even when OCR supplies no punctuation.
    # Start after one row, then pack short rows to keep synthesis ahead.
    rows = (row.strip() for row in text.splitlines() if row.strip())
    group = ""
    first = True
    for row in rows:
        for part in textwrap.wrap(row, 180):
            if part[-1] not in ".!?…":
                part += "."
            if group and len(group) + len(part) > 180:
                yield group
                group = ""
            group = (group + " " + part).strip()
            if first:
                yield group
                first = False
                group = ""
    if group:
        yield group


class ScreenReader:
    def __init__(self):
        self.status = ""
        self.requested = False
        self.queue = deque()
        self.job = None
        self.started = False
        # No worker starts until the first request. A running render can
        # finish after cancellation, but only the current future can play.
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="screen-read")

    @property
    def active(self):
        return self.requested or self.started or self.job is not None or bool(self.queue)

    def cancel(self, speech, status=""):
        if self.started and speech.screen_playing:
            speech.stop()
        if self.job is not None:
            self.job.cancel()
        self.job = None
        self.queue.clear()
        self.started = self.requested = False
        self.status = status

    def request(self, speech):
        self.cancel(speech, "Checking screen.")
        self.requested = True
        self.previous_play = speech.t_play

    def advance(self, speech, ocr, frame):
        # An audition can take the player before the first chunk finishes.
        # Speech already playing when the user requested a read is older.
        if (speech.playing and not speech.screen_playing
                and (self.started or speech.t_play != self.previous_play)):
            self.cancel(speech)
            return
        if self.requested:
            self.requested = False
            try:
                blocks = recognize_screen(ocr, frame)
            except RuntimeError as exc:
                self.status = str(exc)
                return
            try:
                self.queue.extend(chunks(ordered_text(blocks)))
            except (TypeError, KeyError, ValueError, AttributeError):
                self.cancel(speech, "Could not read this screen.")
                return
            if not self.queue:
                self.status = "No text found."
                return
            # Leave a turn for a stop or replacement queued during OCR.
            return

        if self.job is None and self.queue:
            self.job = self.worker.submit(speech.screen_audio, self.queue.popleft())
        if self.job is not None and self.job.done() and not speech.screen_playing:
            try:
                audio = self.job.result()
                if audio is None or not len(audio):
                    raise ValueError
                speech.play(audio, qr=True, features=("read_screen",))
            except Exception:
                # Never put arbitrary screen text or engine errors in the log.
                self.cancel(speech, "Could not play the screen reading.")
                return
            self.job = None
            self.started = True
            self.status = "Reading screen."
        elif self.job is None and not speech.screen_playing:
            self.cancel(speech, "Screen reading finished.")
