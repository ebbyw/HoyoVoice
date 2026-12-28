"""The player is deliberately slower than OCR. No model or device required."""
from collections import deque
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np
from test_dialogue_stream import Engine, make_speech
from test_dashboard_privacy import client_for
from test_webui_log import make_shared
import live
import timed_dialogue as td


class FieldTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.multiple(live, WAV=Path(folder.name) / "line.wav",
                                         recording={"on": False}, LATE_YIELD=True,
                                         last_story=deque(maxlen=1), stats=live.stats.copy()))
        self.enterContext(patch.multiple(td, samples=deque(), _model=None, _preview_enabled=True))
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

    def test_first_pcm_block_is_ready_even_before_confirmation(self):
        line = self.line("Look out!", 1, start=100.)
        line.render = live.DialogueRender()
        with patch.object(live.time, "monotonic", side_effect=[100.1, 100.4]):
            line.render.publish_pcm(np.ones(128), "Mira")
            line.render.publish_pcm(np.ones(128), "Mira")
        line.confirmed = 100.3
        line.queued = 100.32
        line.head = 100.6
        line.released = True
        line.log_start(100.9, 100.92, line.release_path(100.9))
        self.assertEqual(line.timing, dict(outcome="played", path="preview",
                                           ready_ms=100, queue_ms=280, wait_ms=300,
                                           output_ms=20, play_ms=920))

    def test_download_groups_engines_and_excludes_unplayed_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "session.log"
            log.write_text("", encoding="utf-8")
            shared = make_shared(log)
            history = self.speech.match_timings
            shared["match_timings"] = history
            client = client_for(shared)
            def download():
                response = client.get("/log.txt")
                self.assertEqual(response.status_code, 200)
                body = response.get_data(as_text=True)
                self.assertNotIn("INCOMPLETE", body)
                return body
            self.assertIn("latest 0 timed subtitles", download())
            for i in range(1, 21):
                history.append(dict(engine="Qwen-Realtime", id=i, preview_ms=80,
                                    path="preview", wait_ms=i, outcome="played"))
            history.append(dict(engine="Qwen-Realtime", outcome="skipped", full_ms=720))
            history.append(dict(engine="Qwen-Realtime", outcome="queued"))
            history.append(dict(engine="Kokoro", outcome="played", path="quiet", wait_ms=41))
            body = download()
            self.assertIn("VOICE MATCHING", body)
            self.assertIn("Qwen-Realtime n=22 played=20 queued=1 skipped=1", body)
            self.assertIn("path=preview wait_ms[n=20 median=10.5 p95=19 max=20]", body)
            self.assertIn("path=quiet wait_ms[n=1 median=41", body)
            self.assertIn("full_ms[n=1 median=720", body)
            self.assertIn("id=20 preview_ms=80", body)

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
            self.assertIn("full_ms", b.timing)
            self.assertIn("match_ms", b.timing)
            self.assertNotIn("wait_ms", b.timing)
            self.assertNotIn("Break the shield", str(b.timing))
            self.assertEqual(len(self.speech.player.clips), 1)
            self.assertTrue(decode.called)

    def test_preview_requires_clear_disagreement(self):
        model = Mock()
        with patch.object(td, "_model", model):
            self.assertFalse(td.unrelated("Do you think this will work?", None))
            model.transcribe.assert_not_called()
            for text, confidence, silence, early in (
                    ("I wonder", -.5, .01, True),
                    ("Break the", -.4, .01, False),
                    ("Brea!", -.3, .01, False),
                    ("Break away", -.3, .01, False),
                    ("I wonder", -.9, .01, False),
                    ("I wonder", -.5, .3, False),
                    ("Go go", -.4, .01, False),
                    ("The sky", -.4, .01, False),
                    ("They use", -.4, .01, False),
                    ("Break the shield!", -.3, .01, False)):
                segment = Mock(text=text, avg_logprob=confidence, no_speech_prob=silence)
                model.transcribe.return_value = ([segment], None)
                self.assertEqual(td.unrelated("Break the shield!", None), early)
                self.assertFalse(model.preview)

    def test_early_release_still_checks_full_audio(self):
        start = time.monotonic() - .7
        line = self.line("Break the shield!", 1, start=start)
        td.samples.extend((start + i*.032, np.ones(512, dtype="f"), .98)
                          for i in range(21))
        with patch.object(td, "unrelated", return_value=True) as preview, \
                patch.object(td, "transcribe", return_value=line.text) as full:
            self.assertTrue(line.check(allow_preview=False))
            preview.assert_not_called()
            self.speech.enqueue_timed(line)
            with td._busy:
                pass
            self.speech.advance_timed()
            self.assertTrue(line.started)
            self.assertFalse(line.matched)
            full.assert_not_called()
            with patch.object(td.time, "monotonic", return_value=start + 1.05):
                self.speech.advance_timed()
                with td._busy:
                    pass
                self.speech.advance_timed()
            full.assert_called_once()
            self.assertEqual(line.event["cls"], "yield")
            self.assertEqual(line.timing["outcome"], "yielded")
            self.assertEqual(line.timing["path"], "preview")
            self.assertIn("preview_ms", line.timing)

    def test_unsupported_preview_keeps_normal_gate(self):
        start = time.monotonic() - .7
        line = self.line("Look out!", 1, start=start)
        td.samples.extend((start + i*.032, np.ones(512, dtype="f"), .98)
                          for i in range(21))
        model = Mock()
        model.transcribe.side_effect = [ValueError("fixed shape"),
                                        ([Mock(text=line.text, avg_logprob=-.1)], None)]
        with patch.object(td, "_model", model):
            self.speech.enqueue_timed(line)
            with td._busy:
                pass
            self.assertFalse(td._preview_enabled)
            self.assertFalse(model.preview)
            self.assertFalse(line.started)
            with patch.object(td.time, "monotonic", return_value=start + 1.05):
                self.speech.advance_timed()
                with td._busy:
                    pass
                self.speech.advance_timed()
            self.assertEqual(line.event["cls"], "skip")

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
