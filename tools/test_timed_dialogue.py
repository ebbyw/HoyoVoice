"""The player is deliberately slower than OCR. No model or device required."""
from collections import deque
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from test_dialogue_stream import Engine, make_speech
import live
import timed_dialogue as td


class FieldTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.multiple(live, WAV=Path(folder.name) / "line.wav",
                                         recording={"on": False}, LATE_YIELD=True,
                                         last_story=deque(maxlen=1), stats=live.stats.copy()))
        self.enterContext(patch.multiple(td, samples=deque(), _model=None))
        self.speech = make_speech(Engine())
        self.addCleanup(self.speech.stop)

    def line(self, text, value, *, finished=True, start=None, forced=False):
        render = live.DialogueRender()
        render.publish(np.full(2400, value / 10, dtype="f"), 1., None)
        if finished:
            render.finish()
        return td.TimedLine(text, start or time.monotonic(), render, (),
                            dict(speaker="Mira"), forced, "spoken")

    def finish_clip(self):
        self.speech.player.playing = False
        self.speech._next_clip = time.monotonic()
        self.speech.advance_dialogue()
        self.speech.advance_timed()

    def test_stream_gap_and_order(self):
        a = self.line("One. Two.", 1, finished=False)
        self.speech.enqueue_timed(a)
        self.speech.enqueue_timed(self.line("Three!", 3))
        self.speech.enqueue_timed(self.line("Four!", 4))
        self.finish_clip()
        self.assertEqual(len(self.speech.player.clips), 1)
        a.render.publish(np.full(2400, .2, dtype="f"), 1., None)
        a.render.finish()
        for _ in range(4):
            self.finish_clip()
        self.assertFalse(self.speech.playing)
        self.assertFalse(self.speech.player.cut.is_set())
        np.testing.assert_allclose([clip[0] for clip in self.speech.player.clips],
                                   [.1, .2, .3, .4])

    def test_stop_and_pause_discard_backlog(self):
        with patch.dict(live.observing, on=True):
            for pause in (False, True):
                a = self.line("One!", 1, finished=False)
                b = self.line("Two!", 2)
                self.speech.enqueue_timed(a)
                self.speech.enqueue_timed(b)
                if pause:
                    live.set_observing(self.speech, False)
                else:
                    self.speech.stop()
                self.speech.advance_timed()
                self.assertTrue(a.render.cancelled.is_set())
                self.assertTrue(b.render.cancelled.is_set())
                self.assertFalse(self.speech.playing)
        self.assertEqual(len(self.speech.player.clips), 2)

    def test_late_match_yields_only_current(self):
        a = self.line("Look out!", 1)
        b = self.line("Run!", 2)
        self.speech.enqueue_timed(a)
        self.speech.enqueue_timed(b)
        a.matched = True
        self.speech.advance_timed()
        self.assertEqual(a.event["cls"], "yield")
        self.assertTrue(b.started)
        self.assertFalse(b.render.cancelled.is_set())

    def test_matching_queued_line_and_unrelated_idle_audio(self):
        start = time.monotonic() - 1.5
        with patch.object(td, "transcribe", return_value="Break the shield.") as decode:
            a = self.line("Get down!", 1, start=start - 1)
            b = self.line("Break the shield!", 2, start=start)
            self.speech.enqueue_timed(a)
            td.samples.append((start + .1, np.ones(512, dtype="f"), .99))
            self.speech.enqueue_timed(b)
            self.assertTrue(td._busy.acquire(timeout=2))
            td._busy.release()
            self.speech.advance_timed()
            self.assertTrue(a.started)
            self.assertFalse(a.matched)
            self.finish_clip()
            self.assertEqual(b.event["cls"], "skip")
            self.assertEqual(len(self.speech.player.clips), 1)
            self.assertTrue(decode.called)

    def test_opening_and_idle(self):
        self.assertTrue(td.matches("Look out!", "look OUT."))
        self.assertFalse(td.matches("Look out!", "Look out at that sunset."))
        self.assertFalse(td.matches("Come back here!", "Maybe we should go back."))
        self.assertTrue(td.matches("The bridge is falling apart!", "The bridge is falling."))
        self.assertFalse(td.matches("We should leave the city.", "We should leave the door open."))
        now = time.monotonic()
        td.samples.append((now - .5, np.ones(512, dtype="f"), .99))
        with patch.object(td, "transcribe", return_value="It's a nice day.") as decode:
            line = self.line("Hold the line!", 1, start=now - 1.5)
            self.speech.enqueue_timed(line)
            self.assertTrue(td._busy.acquire(timeout=2))
            td._busy.release()
            self.speech.advance_timed()
            self.assertTrue(line.started)
            self.assertFalse(line.matched)
            decode.assert_called_once()


if __name__ == "__main__":
    unittest.main()
