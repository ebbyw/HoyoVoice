"""The Cryo Dragon speaks from a moving box without a nameplate.

Use the proportions from rec_20261227_214705, synthetic pixels and
invented lines. Run directly with Python or under pytest.
"""
import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

import test_combat_dialogue as combat
from adaptive_ocr import AdaptiveOCR, ScanPlan, read_dragon
from anchors import decode_half
from profiles.cryo_dragon import find_box, text_region
from test_genshin_chrome import GENSHIN, block
from test_genshin_note_card import CONTINUE, UID
import live


def banner(cx=.5, cy=.203, *, colour=(98, 130, 203), tips=True, bottom=True,
           half_width=145, half_height=57):
    w, h = 1920, 1080
    image = Image.new("RGB", (w, h), (60, 44, 68))
    pen = ImageDraw.Draw(image)
    x, y = round(w * cx), round(h * (1 - cy))
    pen.rectangle((x - half_width - 85, y - half_height + 1,
                   x + half_width + 85, y + half_height - 1), fill=colour)
    white = (234, 246, 255)
    for sign in (-1, 1) if bottom else (-1,):
        edge = y + sign * half_height
        gap = x + sign * 50
        pen.line((x - half_width, edge, gap - 4, edge), fill=white, width=3)
        pen.line((gap + 4, edge, x + half_width, edge), fill=white, width=3)
        if tips:
            for side in (-1, 1):
                pen.line((x + (half_width + 25) * side, edge,
                          x + (half_width + 80) * side, edge + 22 * sign),
                         fill=white, width=4)
    # Unchanging dialogue below an upper box, for the cache tests.
    pen.line((800, 900, 1120, 900), fill=white, width=5)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


def locate(jpeg):
    return find_box(decode_half(jpeg), jpeg)


class DragonTests(unittest.TestCase):
    def test_moves_with_or_without_continue(self):
        for x, y in ((.5, .203), (.32, .86), (.5, .5), (.70, .31)):
            with self.subTest(x=x, y=y):
                box = locate(banner(x, y))
                self.assertIsNotNone(box)
                line = block("Listen! Listen!", x, y - .005, w=.129, h=.0233)
                for extra in ([], [UID, CONTINUE, combat.HP, block("Quest", .12, y)]):
                    state = GENSHIN.classify_cryo_dragon(extra + [line], box)
                    self.assertEqual(state["speaker"], "Cryo Dragon")
                    self.assertEqual(state["dialogue"], line["text"])
                    self.assertEqual(state["boxes"], [line])
                    self.assertFalse(state["choices"])

    def test_split_and_wrapped_words_stay_in_reading_order(self):
        box = locate(banner(cy=.5))
        parts = [block("Find", .46, .513, w=.044), block("me", .53, .515, w=.05),
                 block("here!", .50, .482, w=.06, conf=.91)]
        ghost = block("Fin", .455, .513, w=.03)
        state = GENSHIN.classify_cryo_dragon(
            [combat.HP, block("Tracker", .74, .51), ghost, *reversed(parts), UID], box)
        self.assertEqual(state["dialogue"], "Find me here!")
        self.assertEqual(state["boxes"], parts)
        self.assertEqual(state["conf"], .91)

    def test_wide_box_with_a_wrapped_line(self):
        box = locate(banner(.45, .65, half_width=430, half_height=79))
        first = block("Keep heading north until you see the last", .45, .663, w=.42)
        second = block("of the lanterns.", .45, .629, w=.15)
        state = GENSHIN.classify_cryo_dragon([second, UID, first], box)
        self.assertEqual(state["dialogue"], first["text"] + " " + second["text"])

    def test_not_a_blue_menu_or_a_bright_line(self):
        for jpeg in (banner(tips=False), banner(bottom=False),
                     banner(colour=(178, 167, 163)), banner()[:-20]):
            self.assertIsNone(locate(jpeg))
        box = locate(banner())
        for row in (block("240", .5, .2), block("Hun", .5, .2, conf=.4),
                    block("Elsewhere", .81, .2), block("Elsewhere", .5, .7),
                    block("Fused text", .5, .2, h=.067)):
            self.assertIsNone(GENSHIN.classify_cryo_dragon([UID, CONTINUE, row], box))

    def test_automatic_and_pinned_profiles(self):
        blocks = [UID, CONTINUE, block("Listen!", .5, .198)]
        self.assertEqual(live.ProfileSelector("auto").observe(
            blocks, visual="genshin").name, "genshin")
        self.assertEqual(live.ProfileSelector("hsr").observe(
            blocks, visual="genshin").name, "hsr")

    def test_muted_box_stays_muted_on_a_prompted_screen(self):
        blocks = [UID, CONTINUE, block("Listen!", .5, .198)]
        with combat.capture("auto", [(blocks, True, None)] * 6) as speech, \
                patch.object(live.timed_dialogue, "warm_up"):
            live.VOICES["always_voiced"] = ["Cryo Dragon"]
            live.latest_ocr["dragon"] = GENSHIN.classify_cryo_dragon(blocks, locate(banner()))
            combat.run_frames()
            self.assertEqual(live.game.profile.name, "genshin")
            self.assertEqual([(e["action"], e["speaker"]) for e in live.events],
                             [("muted char", "Cryo Dragon")])
            speech.enqueue_timed.assert_not_called()
            speech.play.assert_not_called()

    def test_lost_crop_falls_back_and_legacy_reads_the_whole_screen(self):
        box = locate(banner())
        line = block("Listen!", .5, .198)
        full = [line, UID, CONTINUE]
        for bad in ([], None, [block("?", .5, .198)]):
            recognize = Mock(side_effect=[bad, full])
            blocks, region, state = read_dragon(recognize, box, crop=True)
            self.assertIsNone(region)
            self.assertEqual(blocks, full)
            self.assertEqual(state["dialogue"], line["text"])
            self.assertEqual([c.args[0] for c in recognize.call_args_list],
                             [text_region(box), None])
        recognize = Mock(return_value=full)
        self.assertEqual(read_dragon(recognize, box, crop=False)[2]["speaker"],
                         "Cryo Dragon")
        recognize.assert_called_once_with(None)

    def test_new_box_over_unchanged_combat_hud_overrides_bottom_crop(self):
        before, after = banner(cy=.8, tips=False), banner(cy=.8)
        old = [block("Old line.", .5, .165)]
        new = [block("Come here!", .5, .795)]
        region = text_region(locate(after))
        ocr = Mock()
        ocr.recognize.return_value = new
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frame.jpg"
            path.write_bytes(after)
            gate = live.ChangeGate()
            gate.unchanged(before, old)
            fast = live.CombatDialogue()
            fast.scanning = True
            with patch.multiple(live, FRAME=path, game=live.ProfileSelector("genshin"),
                                gate=gate, latest_ocr=dict(text_blocks=old, blocks=old)), \
                    patch.dict(live.anchor_state, enabled=False, roi=True, crop_run=0):
                self.assertEqual(live.read_frame(ocr, fast)[:2], (new, True))
                self.assertEqual(live.latest_ocr["dragon"]["speaker"], "Cryo Dragon")
                ocr.recognize.assert_called_once_with(path, region)
                self.assertEqual(gate.skips, 0)
            plan = ScanPlan(GENSHIN, True, False, gate)
            plan.observe(old, (GENSHIN.COMBAT_ROI, ("Mira", "Old line."), old),
                         True, time.monotonic())
            plan.matches = 2
            plan.gate.unchanged(before, old)
            plan.previous = Mock(blocks=old)
            item = AdaptiveOCR()._scan(ocr, plan, path, after, time.monotonic(), 2,
                                       True, None, [])
            self.assertTrue(item.fresh and not item.full and item.dragon)
            self.assertEqual(item.blocks, new)
            self.assertEqual(ocr.recognize.call_args.args[1], region)
            self.assertIsNone(plan.region)

    def test_timed_lines_finish_in_order_after_dismissal(self):
        def frames():
            for y, text, extras in ((.203, "Listen!", [CONTINUE, UID]),
                                    (.65, "Listen!", []),  # moved, still the same call
                                    (.82, "The ice is breaking!", []),
                                    (.5, "Run!", [combat.HP])):
                box = locate(banner(cy=y))
                blocks = [block(text, .5, y - .005)] + extras
                for _ in range(2):
                    live.latest_ocr["dragon"] = GENSHIN.classify_cryo_dragon(blocks, box)
                    yield blocks
            live.latest_ocr["dragon"] = None
            yield [UID]

        with patch.dict(os.environ, HOYOVOICE_BACKEND=""), \
                patch.object(live, "UNKNOWN_LOG", Path(os.devnull)):
            speech, heard = combat.CombatTests().scene(frames(), enabled=False, predict=False)
        self.assertEqual(heard, ["Listen!", "The ice is breaking!", "Run!"])
        self.assertEqual(speech.speakers, ["Cryo Dragon"] * 3)
        self.assertEqual([r["ahead"] for r in speech.match_timings], [0, 1, 2])
        self.assertFalse(speech.player.cut.is_set())


if __name__ == "__main__":
    unittest.main()
