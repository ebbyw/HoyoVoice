"""Exercise live scanning with synthetic frames, a fake daemon and no devices."""
from collections import deque
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from test_combat_dialogue import (CALLS, CHROME, GENSHIN, BLOCK, capture, client_for,
                                  drain, frame, live, make_shared, reader, run_frames, world)
from test_hsr_choice_speaker import HSR, PROMPT
from adaptive_ocr import (AdaptiveOCR, BURST_FPS, BURST_SECONDS, NORMAL_FPS,
                          Observation, ScanPlan, dialogue_region)

JPEG = b"\xff\xd8first\xff\xd9"


class ScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "frame.jpg"
        self.env = patch.dict(os.environ, HOYOVOICE_BACKEND="")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.scan = AdaptiveOCR()
        self.addCleanup(self.scan.stop)
        self.ocr = Mock()
        self.ocr.supports_regions.return_value = True
        self.ocr.recognize.return_value = frame(CALLS[0])
        self.gate = live.ChangeGate(enabled=False)
        self.plan = ScanPlan(GENSHIN, True, False, self.gate)

    def read(self, anchors=None, regions=True):
        return self.scan._scan(self.ocr, self.plan, self.path, JPEG, time.monotonic(),
                               1, regions, anchors, [])

    def test_burst_is_bounded_and_refreshes(self):
        self.assertEqual(self.plan.rate(1), NORMAL_FPS)
        first = self.read()
        self.assertEqual(self.plan.rate(first.finished), BURST_FPS)
        self.assertEqual([self.read().full for _ in range(4)], [False]*3 + [True])
        self.assertEqual(self.ocr.recognize.call_args_list[1].args[1], GENSHIN.COMBAT_ROI)
        self.assertEqual(self.plan.rate(first.finished + BURST_SECONDS), NORMAL_FPS)
        self.ocr.recognize.return_value = frame(CALLS[1])
        self.plan.until = 0.
        self.assertEqual(self.plan.rate(self.read().finished), BURST_FPS)
        self.plan.last_full -= 1
        self.assertTrue(self.read().full)
        self.assertIsNotNone(self.scan.status()["region_ms"])

    def test_fallback_on_same_frame(self):
        self.ocr.recognize.side_effect = [frame(CALLS[0]), CHROME, CHROME]
        self.read()
        result = self.read()
        self.assertTrue(result.full)
        self.assertFalse(result.hud)
        self.assertEqual(self.plan.rate(result.finished), NORMAL_FPS)
        self.assertEqual([c.args for c in self.ocr.recognize.call_args_list],
                         [(self.path, r) for r in (None, GENSHIN.COMBAT_ROI, None)])
        self.assertEqual(self.path.read_bytes(), result.jpeg)

    def test_hud_and_legacy(self):
        self.plan = ScanPlan(GENSHIN, True, True, self.gate)
        self.assertEqual([self.read().full for _ in range(4)], [True, False, False, True])
        self.ocr.supports_regions.return_value = False
        self.assertTrue(self.read().full)
        self.ocr.supports_regions.return_value = True
        self.assertTrue(self.read(regions=False).full)

    def test_anchors_take_precedence(self):
        self.read()
        with patch("adaptive_ocr.decode_half", return_value=object()):
            self.read(anchors=lambda gray: HSR.STORY_ROI)
        self.assertEqual(self.ocr.recognize.call_args.args[1], HSR.STORY_ROI)

    def test_plate_and_choices(self):
        with patch("adaptive_ocr.plate_drawn", return_value=True):
            self.assertEqual(dialogue_region(GENSHIN, world("Kneel!", hud=False),
                                             JPEG, True)[0], GENSHIN.COMBAT_ROI)
        self.assertEqual(dialogue_region(HSR, PROMPT[2:], JPEG, False)[0], HSR.STORY_ROI)
        self.assertIsNone(dialogue_region(HSR, PROMPT, JPEG, False)[0])

    def test_reuse_needs_two_matching_observations(self):
        self.plan.gate.unchanged = Mock(side_effect=lambda *a, force: not force)
        self.assertEqual([self.read().fresh for _ in range(5)], [True, True, False, False, True])
        self.assertEqual(self.scan.skips, 2)

    def test_prediction_requires_another_fresh_read(self):
        self.plan.gate.unchanged = Mock(side_effect=lambda *a, force: not force)
        self.read()
        self.read()
        self.scan.confirm.set()
        self.ocr.recognize.return_value = frame("Look out! The ground is breaking!")
        changed = self.read()
        self.assertTrue(changed.fresh)
        self.assertFalse(self.scan.confirm.is_set())
        self.assertEqual(changed.blocks, self.ocr.recognize.return_value)

    def test_busy_reader(self):
        first = self.read()
        self.scan._publish(first)
        self.assertTrue(self.scan._defer(first.finished))
        self.assertFalse(self.scan._defer(first.finished + .25))
        self.scan._publish(replace(first, sequence=2))
        self.assertEqual(self.scan.take().sequence, 2)
        self.assertIsNone(self.scan.take())
        self.scan._publish(replace(first, finished=first.finished - .5))
        self.assertIsNone(self.scan.take())
        self.assertEqual((self.scan.replaced, self.scan.expired), (1, 1))
        self.scan.prioritize_voice()
        self.assertTrue(self.scan._defer(time.monotonic()))

    def test_persistently_expired_recognition_requests_standard_ocr(self):
        item = self.read()
        late = replace(item, sampled=item.finished - 2.)
        for sample in (late, item, late, late):
            self.scan._publish(sample)
            self.assertFalse(self.scan.error)
        self.scan._publish(late)
        self.assertTrue(self.scan.error)
        self.assertIsNone(self.scan.take())

    def test_slow_ocr_gives_voice_priority_until_reader_returns(self):
        item = self.read()
        self.scan._publish(replace(item, sampled=item.finished - .25))
        self.assertTrue(self.scan._defer(item.finished + .25))
        self.assertIsNotNone(self.scan.take())
        self.scan.prioritize_voice()
        self.assertTrue(self.scan._defer(time.monotonic() + .2))
        self.assertFalse(self.scan._defer(time.monotonic() + .4))
        self.scan.resume()
        self.assertFalse(self.scan._defer(time.monotonic()))

    def test_newest_frame_wins_and_snapshot_is_private(self):
        started, release, ready = threading.Event(), threading.Event(), threading.Event()
        seen = []

        def recognize(path, roi):
            if not seen:
                started.set()
                release.wait(2)
            seen.append((path, path.read_bytes()))
            if len(seen) == 2:
                ready.set()
            return frame(CALLS[0])

        self.ocr.recognize.side_effect = recognize
        self.path.write_bytes(JPEG)
        self.scan.start(self.path, self.ocr, GENSHIN, combat=True, hud=False, gate=self.gate,
                        regions=True, anchors=None, samples=[])
        try:
            self.assertTrue(started.wait(2))
            self.assertIsNone(self.scan.take())
            for name in (b"skip", b"last"):
                tmp = self.path.with_suffix(".tmp")
                tmp.write_bytes(JPEG.replace(b"first", name))
                os.utime(tmp, (time.time(), time.time() + .01))
                tmp.replace(self.path)
        finally:
            release.set()
        self.assertTrue(ready.wait(2))
        self.scan.stop()
        self.assertEqual([b for _, b in seen], [JPEG, self.path.read_bytes()])
        self.assertFalse(seen[0][0].exists())
        self.assertFalse(self.scan.error)
        self.assertIsNone(self.scan.take())

    def test_dashboard(self):
        speech = reader()
        speech.adaptive.video = video = Mock(fps=NORMAL_FPS)
        shared = make_shared(self.path.with_suffix(".log"))
        shared.update(speech=speech, commands=live.commands)
        client = client_for(shared)
        enqueue = live.commands.put

        def execute(cmd):
            enqueue(cmd)
            live.handle_commands(speech, [])

        def toggle(value):
            return client.post("/api/adaptive-ocr", json={"enabled": value}).status_code

        with patch.object(live.commands, "put", execute):
            self.assertIn(b"Adaptive OCR", client.get("/").data)
            self.assertFalse(client.get("/api/state").get_json()["adaptive_ocr"]["enabled"])
            self.assertEqual(toggle("true"), 400)
            with patch.dict(live.recording, on=True):
                self.assertEqual(toggle(True), 409)
            with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
                self.assertEqual(toggle(True), 409)
            self.assertEqual(toggle(True), 200)
            self.assertEqual(toggle(True), 200)
            self.assertEqual(video.fps, BURST_FPS)
            self.assertEqual(video.restart.call_count, 1)
            self.assertTrue(client.get("/api/state").get_json()["adaptive_ocr"]["enabled"])
            self.assertEqual(toggle(False), 200)
            self.assertEqual(video.fps, NORMAL_FPS)
            self.assertEqual(video.restart.call_count, 2)

    def scene(self, frames, combat=False, sequences=None, voiced=False):
        speech = reader()
        speech.qwen.ready = True
        speech.combat.enabled = combat
        speech.adaptive.enabled = True
        speech.prediction.enabled = False

        def generate(text, actor, note, *, stream):
            stream.publish_pcm(BLOCK, actor)
            return BLOCK

        speech.qwen.synth = Mock(side_effect=generate)
        rows = [Observation(blocks, None, JPEG, True, True, combat, n / 12, n / 12, n)
                for n, blocks in zip(sequences or range(1, len(frames)+1), frames)]
        def reads():
            yield from rows
            drain(speech)

        with capture("genshin", []), patch.object(speech, "warm_qwen"), \
                patch.multiple(speech.adaptive, start=Mock(), take=Mock(side_effect=reads())), \
                patch.multiple(live, Speech=lambda: speech, VAD_WAIT=0,
                               vad_history=deque([(time.monotonic()-10, .0)]),
                               voiced_history={}, voiced_recent={},
                               is_voiced=lambda *a, **kw: voiced,
                               center_burst=lambda *a: (0., 0., 0.)):
            live.VOICES["characters"] = {"Mira": {"voice": "af_heart"}}
            run_frames()
            live.read_frame.assert_not_called()
            return [e["text"] for e in live.events if e["cls"] == "spoken"]

    def test_gap_cannot_settle_a_page(self):
        from test_genshin_readable import article
        with patch.object(live, "reader_release", wraps=live.reader_release) as release:
            self.scene([article(), article()], sequences=[1, 3])
            self.assertEqual(release.call_count, 2)
            self.assertFalse(release.call_args.args[1])

    def test_screenshot_keeps_the_scanned_frame_and_its_boxes_together(self):
        import json
        self.path.write_bytes(b"newer capture")
        blocks = frame(CALLS[0])
        folder = self.path.parent / "shots"
        with (patch.object(live, "FRAME", self.path), patch.object(live, "add_event"),
              patch.dict(live.REC_DIR, path=folder),
              patch.dict(live.latest_ocr, jpeg=JPEG, blocks=blocks)):
            live.take_screenshot()
        shot = next(folder.glob("*.jpg"))
        self.assertEqual(shot.read_bytes(), JPEG)
        self.assertEqual(json.loads(shot.with_suffix(".json").read_text(encoding="utf-8"))["blocks"],
                         blocks)

    def test_skipped_result_cannot_confirm_combat_line(self):
        frames = [[], frame(CALLS[0]), frame(CALLS[0])]
        self.assertFalse(self.scene(frames, True, [1, 2, 4]))
        self.assertEqual(self.scene(frames, True), [CALLS[0]])

    def test_speech_activity_alone_cannot_suppress_combat(self):
        frames = [[], frame(CALLS[0]), frame(CALLS[0])]
        self.assertEqual(self.scene(frames, True, voiced=True), [CALLS[0]])

    def test_typewriter_keeps_time_for_second_sentence(self):
        head = "Look out!"
        whole = head + " The ground is breaking!"
        frames = [[]] + [frame(head)] * 4 + [frame(whole)] * 9
        self.assertEqual(self.scene(frames), [whole])


if __name__ == "__main__":
    unittest.main(argv=[__file__])
