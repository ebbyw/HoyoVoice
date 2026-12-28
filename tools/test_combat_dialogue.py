"""Genshin combat dialogue through the real reader, with simulated OCR and audio."""
from collections import deque
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from test_realtime import BLOCK, reader
from test_cast_playback import reader as capture, run_frames
from test_dashboard_privacy import client_for
from test_webui_log import make_shared
from test_genshin_chrome import CHROME, GENSHIN, block
from test_genshin_comms import COMMS_FRAME, BOARD_FRAME
from combat_dialogue import CombatDialogue
from textmap import TextMap
import live

HP = block("8490 / 12000", .50, .078, w=.07, h=.016)
PLATE = block("Mira", .50, .215, w=.07, h=.027)
CALLS = ("Look out!", "Break the shield!", "Hold the line!")


def frame(text, *, plate=PLATE, conf=1, hud=True):
    return ([plate, block(text, .50, .164, w=.18, h=.03, conf=conf)]
            + ([HP, CHROME[-1]] if hud else CHROME))


# Open-play dialogue as test_world_plate measured it: the nameplate rides
# .0425 above a one-row line. Nobody here is in Casting, so the only thing
# vouching for the frame is the plate's gold ink (live.plate_drawn).
STRANGER = "The Glimmering Two"


def world(text, name=STRANGER, *, conf=1, hud=True):
    plate = [block(name, .50, .2125, w=.146, h=.027, conf=conf)] if name else []
    return (plate + [block(text, .50, .170, w=.18, h=.03)]
            + ([HP, CHROME[-1]] if hud else [CHROME[-1]]))


def drain(speech):
    # The simulated player never finishes on its own. Let each
    # call finish only after all the subtitles have disappeared.
    deadline = time.monotonic() + 3
    while speech.timed and time.monotonic() < deadline:
        with speech._play_lock:
            speech.player.playing = False
            speech.advance_dialogue()
            speech.advance_timed()
        time.sleep(.005)
    assert not speech.timed


class CombatTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, HOYOVOICE_BACKEND="")
        env.start()
        self.addCleanup(env.stop)

    def scene(self, frames, enabled=True, *, predict=True, voiced=False, lines=()):
        speech = reader()
        speech.qwen.ready = True
        speech.combat.enabled = enabled
        speech.prediction.enabled = predict
        heard = []

        def generate(text, actor, note, *, stream):
            stream.publish_pcm(BLOCK, actor)
            return BLOCK

        def reads():
            yield [], True, None
            for blocks in frames:
                yield blocks, True, None
            drain(speech)

        speech.qwen.synth = Mock(side_effect=generate)
        with capture("genshin", reads()), patch.object(speech, "warm_qwen"), \
                patch.object(live.TextMap, "load", return_value=TextMap(lines)), \
                patch.multiple(live, Speech=Mock(return_value=speech), VAD_WAIT=0,
                               vad_history=deque([(time.monotonic() - 10, .0)]),
                               voiced_history={}, voiced_recent={},
                               is_voiced=lambda *a, **kw: voiced,
                               center_burst=lambda *a: (0., 0., 0.)):
            live.VOICES["characters"] = {"Mira": {"voice": "af_heart"}, "Nell": {"voice": "af_sky"}}
            if lines:
                live.VOICES["settings"]["textmap"] = {"genshin": "fixture"}
            run_frames()
            heard = [e["text"] for e in live.events if e["cls"] == "spoken"]
            speech.speakers = [e["speaker"] for e in live.events if e["cls"] == "spoken"]
        return speech, heard

    def open_play(self, frames, *, ink=True, **kw):
        # The pixel test itself is pinned on real images in test_world_plate.
        with patch.object(live, "plate_drawn", return_value=ink):
            return self.scene(frames, **kw)

    def test_back_to_back_short_calls(self):
        frames = [frame(t) for t in CALLS for _ in range(2)]
        self.assertFalse(self.scene(frames, enabled=False)[1])
        for enabled in (True, False):
            speech, heard = self.scene(frames, predict=enabled)
            self.assertEqual(heard, list(CALLS))
            self.assertEqual(len(speech.player.clips), 3)
            self.assertFalse(speech.player.cut.is_set())
            self.assertEqual(speech.combat.accelerated, 3)
            self.assertEqual([r["ahead"] for r in speech.match_timings], [0, 1, 2])
            for row in speech.match_timings:
                self.assertEqual(row["engine"], "Qwen-Realtime")
                self.assertTrue(row["pcm"])
                self.assertEqual(row["outcome"], "played")
                self.assertLessEqual(row["ready_ms"], row["play_ms"])
            self.assertEqual(speech.qwen.synth.call_count, 3)
            self.assertEqual(speech.prediction.used, 3 if enabled else 0)

    def test_one_glimpse_correction_and_dedupe(self):
        speech, heard = self.scene([frame(CALLS[0])] + [frame(CALLS[1])] * 6)
        self.assertEqual(heard, [CALLS[1]])
        self.assertEqual(speech.combat.fleeting, 1)
        self.assertEqual(len(speech.qwen.continuity.recent), 1)
        self.assertTrue(speech.qwen.synth.call_args_list[0].kwargs["stream"].cancelled.is_set())

    def test_missing_plate_low_confidence_stories_and_menus_stay_patient(self):
        for bad in (frame("Go!", hud=False), frame("Go!", conf=.85),
                    frame("Go!", plate=dict(PLATE, confidence=.5)), frame("Go..."),
                    frame("Go"), frame("Go!") + CHROME, BOARD_FRAME):
            with self.subTest(read=bad[0]["text"]):
                self.assertFalse(self.scene([bad] * 2)[1])
        self.assertTrue(GENSHIN.combat_hud(COMMS_FRAME))
        self.assertFalse(GENSHIN.combat_hud(BOARD_FRAME))
        self.assertFalse(GENSHIN.combat_hud(frame("Go!") + [block("Leave", .86, .06)]))

    def test_no_join_across_missing_frame_or_changed_speaker(self):
        self.assertFalse(self.scene([frame("Duck!"), [], frame("Duck!")])[1])
        self.assertFalse(self.scene([frame("Duck!"), frame("Duck!", plate=dict(PLATE, text="Nell"))])[1])

    def test_map_protects_first_sentence_and_later_row(self):
        head = "Look out!"
        line = head + " The ground is breaking!"
        self.assertTrue(TextMap([line]).has_continuation(head))
        speech, heard = self.scene([frame(head)] * 3 + [frame(line)] * 5, lines=[line])
        self.assertEqual(heard, [line])
        self.assertEqual(len(speech.player.clips), 1)

    def test_story_frame_cannot_confirm_a_combat_take(self):
        text = "Get down!"
        speech, heard = self.scene([frame(text), frame(text, hud=False)],
                                   lines=["Another line for the map."])
        self.assertFalse(heard)
        self.assertEqual(speech.prediction.discarded, 1)

    def test_legacy_ocr_stays_full_screen(self):
        combat = CombatDialogue()
        ocr = Mock()
        ocr.supports_regions.return_value = False
        ocr.recognize.return_value = frame("Run!")
        with patch.object(live, "game", live.ProfileSelector("genshin")), \
                patch.object(live, "latest_ocr", {"text_blocks": None}), \
                patch.object(live, "gate", live.ChangeGate()), \
                patch.dict(live.anchor_state, enabled=False, roi=True, crop_run=0):
            for _ in range(3):
                live.read_frame(ocr, combat)
            self.assertEqual([c.args[1] for c in ocr.recognize.call_args_list], [None] * 3)
            self.assertIsNone(combat.status()["bottom_ms"])

    def test_confirmation_rechecks_pixels_outside_previous_text_boxes(self):
        combat = CombatDialogue()
        combat.scanning = True
        combat.observe("Mira", "Run!")
        ocr = Mock()
        ocr.recognize.return_value = frame("Run! Watch out!")
        gate = Mock()
        gate.unchanged.side_effect = lambda *args, force: not force
        with (
            patch.object(live, "game", live.ProfileSelector("genshin")),
            patch.object(live, "latest_ocr", {"text_blocks": [PLATE]}),
            patch.object(live, "gate", gate),
            patch.dict(live.anchor_state, enabled=False, roi=True, crop_run=0),
        ):
            blocks, fresh, _ = live.read_frame(ocr, combat)
            self.assertTrue(fresh)
            self.assertEqual(blocks[1]["text"], "Run! Watch out!")
            self.assertEqual(ocr.recognize.call_args.args[1], GENSHIN.COMBAT_ROI)

    def test_windows_neutral_confidence_allows_two_matching_reads(self):
        blocks = [dict(b, confidence=.90) for b in frame("Watch your back!")]
        speech, heard = self.scene([blocks] * 2)
        self.assertEqual(heard, ["Watch your back!"])
        self.assertEqual(speech.combat.accelerated, 1)

    def test_idle_voice_alone_does_not_suppress_a_call(self):
        speech, heard = self.scene([frame("Look out!")] * 5, voiced=True)
        self.assertEqual(heard, ["Look out!"])
        self.assertEqual(speech.combat.voiced, 0)

    def test_field_lines_queue_without_combat_mode_or_visible_hp(self):
        frames = [world(t, hud=False) for t in CALLS for _ in range(6)]
        speech, heard = self.open_play(frames, enabled=False)
        self.assertEqual(heard, list(CALLS))
        self.assertFalse(speech.player.cut.is_set())

    def test_uncast_speaker_under_a_drawn_plate_starts_after_two_reads(self):
        speech, heard = self.open_play([world("Kneel!")] * 2)
        self.assertEqual(heard, ["Kneel!"])
        self.assertEqual(speech.speakers, [STRANGER])
        self.assertEqual(speech.combat.accelerated, 1)

    def test_unread_plate_starts_after_two_reads_as_the_narrator(self):
        for name in (None, "121"):
            with self.subTest(plate=name):
                speech, heard = self.open_play([world("Kneel!", name)] * 2)
                self.assertEqual(heard, ["Kneel!"])
                self.assertEqual(speech.speakers, [None])
                self.assertEqual(speech.combat.accelerated, 1)

    def test_ink_is_checked_on_both_reads_of_an_unread_plate(self):
        with patch.object(live, "plate_drawn", side_effect=[True, False]):
            speech, heard = self.scene([world("Kneel!", None)] * 2)
        self.assertFalse(heard)
        self.assertEqual(speech.combat.accelerated, 0)

    def test_strangers_without_ink_hp_or_a_sure_plate_stay_patient(self):
        for why, frames, ink in (
                ("no ink", [world("Kneel!")] * 2, False),
                ("no ink, unread", [world("Kneel!", None)] * 2, False),
                ("no HP", [world("Kneel!", hud=False)] * 2, True),
                ("no HP, unread", [world("Kneel!", None, hud=False)] * 2, True),
                ("unsure plate", [world("Kneel!", conf=.5)] * 2, True),
                ("still typing", [world("Kneel")] * 2, True)):
            with self.subTest(why=why):
                speech, heard = self.open_play(frames, ink=ink)
                self.assertFalse(heard)
                self.assertEqual(speech.combat.accelerated, 0)

    def test_bounded_region_and_exit_on_missing_hp(self):
        combat = CombatDialogue()
        combat.enabled = True
        ocr = Mock()
        ocr.supports_regions.return_value = True
        ocr.recognize.side_effect = [frame("Run!")] * 5 + [CHROME, CHROME]
        with patch.object(live, "game", live.ProfileSelector("genshin")), \
                patch.object(live, "latest_ocr", {"text_blocks": None}), \
                patch.object(live, "gate", live.ChangeGate()), \
                patch.object(live, "hud_enabled", return_value=False), \
                patch.dict(live.anchor_state, enabled=False, roi=True, crop_run=0, crops=0):
            for _ in range(5):
                live.read_frame(ocr, combat)
            self.assertEqual([c.args[1] for c in ocr.recognize.call_args_list],
                             [None, GENSHIN.COMBAT_ROI, GENSHIN.COMBAT_ROI, GENSHIN.COMBAT_ROI, None])
            self.assertIsNone(live.read_frame(ocr, combat)[0])
            self.assertFalse(combat.scanning)
            self.assertEqual(live.read_frame(ocr, combat)[0], CHROME)
            self.assertIsNone(ocr.recognize.call_args.args[1])
            self.assertIsNotNone(combat.status()["bottom_ms"])
            self.assertIsNotNone(combat.status()["full_ms"])

    def test_dashboard_control(self):
        speech = reader()
        with tempfile.TemporaryDirectory() as folder:
            shared = make_shared(Path(folder) / "live.log")
            shared.update(speech=speech, commands=live.commands)
            client = client_for(shared)
            enqueue = live.commands.put

            def execute(cmd):
                enqueue(cmd)
                live.handle_commands(speech, [])

            def toggle(value):
                return client.post("/api/qwen-combat", json={"enabled": value}).status_code

            with patch.object(live.commands, "put", execute):
                self.assertIn(b"Genshin combat mode", client.get("/").data)
                self.assertFalse(client.get("/api/state").get_json()["combat"]["enabled"])
                self.assertEqual(toggle("true"), 400)
                self.assertEqual(toggle(True), 200)
                self.assertTrue(client.get("/api/state").get_json()["combat"]["enabled"])
                self.assertEqual(toggle(False), 200)
                speech.switch_dialogue("kokoro")
                self.assertEqual(toggle(True), 409)


if __name__ == "__main__":
    unittest.main(argv=["test_combat_dialogue"])
