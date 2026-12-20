"""Exercise the two deferral limits together, using the actual pixel gate."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import live
from test_change_gate import BLOCKS, make_frame


def test_refresh():
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(live, "FRAME", Path(tmp) / "frame.jpg"), \
            patch.object(live, "gate", live.ChangeGate()), \
            patch.object(live, "lost_frames", {"n": 0}), \
            patch.object(live, "latest_ocr", {"blocks": BLOCKS, "text_blocks": BLOCKS}), \
            patch.dict(live.anchor_state, enabled=True, roi=True, crop_run=0, crops=0), \
            patch.object(live, "match_anchors", return_value=(0.2, 0.1, 0.8, 0.6)):
        ocr = Mock()
        ocr.supports_regions.return_value = True
        ocr.recognize.return_value = BLOCKS
        make_frame(live.FRAME)
        full = []
        for i in range(1, 41):
            blocks, fresh, _ = live.read_frame(ocr)
            assert blocks == BLOCKS
            live.latest_ocr["text_blocks"] = BLOCKS
            if fresh and ocr.recognize.call_args.args[1] is None:
                full.append(i)
        assert full == [13, 26, 39], full
        assert live.gate.skips > 30
        assert live.anchor_state["crops"] == 1

        # The pixels change once. Retry on the next identical frame,
        # even if the daemon was unavailable for the first one.
        make_frame(live.FRAME, text="The ferry just left.")
        replacement = [dict(BLOCKS[1], text="The ferry just left.")]
        ocr.recognize.side_effect = [None, replacement]
        assert live.read_frame(ocr)[0] is None
        assert live.latest_ocr["text_blocks"] is None
        assert live.read_frame(ocr)[:2] == (replacement, True)
        assert live.lost_frames["n"] == 1

        # A failed forced refresh cannot re-arm either deferral limit.
        live.anchor_state["crop_run"] = live.ANCHOR_MAX_CROP_RUN
        ocr.recognize.side_effect = [None, [], replacement]
        for _ in range(3):
            assert live.read_frame(ocr)[1]
            assert ocr.recognize.call_args.args[1] is None
        assert live.anchor_state["crop_run"] == 0
        assert live.lost_frames["n"] == 3


def test_hud_refresh():
    # Keep the dialogue pixels identical while the objective changes outside
    # the crop. A cached OCR result cannot count as a fresh sighting.
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(live, "FRAME", Path(tmp) / "frame.jpg"), \
            patch.object(live, "gate", live.ChangeGate()), \
            patch.object(live, "latest_ocr", {"blocks": BLOCKS, "text_blocks": BLOCKS}), \
            patch.dict(live.anchor_state, enabled=True, roi=True, crop_run=0, crops=0), \
            patch.object(live, "match_anchors", return_value=(0.2, 0.1, 0.8, 0.6)), \
            patch.object(live, "game", live.ProfileSelector("genshin")), \
            patch.object(live, "VOICES", {"settings": {}}):
        prefs = {"enabled": True, "tracked_objectives": True}
        live.VOICES["settings"]["accessibility"] = prefs
        make_frame(live.FRAME)
        ocr = Mock()
        ocr.supports_regions.return_value = True
        ocr.recognize.side_effect = [BLOCKS, [{"text": "New objective"}]]
        for i in range(3):
            blocks, fresh, _ = live.read_frame(ocr)
            live.latest_ocr["text_blocks"] = BLOCKS
        assert fresh and blocks[0]["text"] == "New objective"
        assert ocr.recognize.call_args.args[1] is None
        prefs["tracked_objectives"] = False
        assert not live.hud_enabled()
        for key in ("interaction_prompts", "highlighted_items", "item_descriptions"):
            prefs[key] = True
            assert live.hud_enabled()
            prefs[key] = False
        prefs["item_descriptions"] = True
        live.game.set_setting("hsr")
        assert not live.hud_enabled()


if __name__ == "__main__":
    test_hud_refresh()
    test_refresh()
    print("ok    full-frame refresh and failed OCR retry")
