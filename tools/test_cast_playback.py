"""Exercise the capture loop and dashboard commands with a silent reader."""
import itertools
import queue
import sys
import tempfile
import threading
import time
from collections import deque
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import live
from test_genshin_interaction import box
from test_genshin_readable import GENSHIN, article, row
from test_hsr_choice_speaker import CUTSCENE, PROMPT, block
from test_hsr_messages import SHOT_2


@contextmanager
def reader(game, frames, **features):
    with tempfile.TemporaryDirectory() as d:
        state = Path(d)
        config = {"characters": {},
                  "defaults": {"narrator": "bm_george"},
                  "settings": {"late_yield": False, "anchors": False,
                               "accessibility": dict(enabled=True, **features)}}
        speech = Mock(playing=False, qr_playing=False, hud_cue=None,
                      _play_lock=threading.RLock())
        speech.advance_dialogue.return_value = None
        speech.join.side_effect = "".join
        speech.try_synth.side_effect = lambda spk, text, voice, speed, **kw: (text, speed, 0)
        ticks = itertools.count(1)
        frame = SimpleNamespace(parent=state, stat=lambda: SimpleNamespace(
            st_mtime=next(ticks)))
        with patch.multiple(live, STATE=state, VOICES=config, FRAME=frame,
                            VOICES_PATH=state / "voices.json", commands=queue.Queue(),
                            last_story=deque(maxlen=1), latest_ocr={"full": True},
                            WAV=state / "tts_out" / "live.wav", events=[],
                            SPOKEN_CACHE=state / "recent.json", backend=Mock(),
                            game=live.ProfileSelector(game), observing={"on": True},
                            audio_thread=lambda: None, start_webui=Mock(return_value=0),
                            CHOICE_EMPTY_GRACE=0, CHOICE_LEAD_IN=0,
                            save_shot=Mock(return_value=False),
                            Speech=Mock(return_value=speech),
                            read_frame=Mock(side_effect=frames)), \
                patch("signal.signal"):
            yield speech


def run_frames():
    try:
        live.main()
    except StopIteration:  # exhausted the fixed frame sequence
        pass


def dialogue(text, speaker="Mira", choices=False):
    return ([block(speaker, .443, .222, w=.115, h=.034),
             block(text, .276, .173, w=.448, h=.029), PROMPT[-1]]
            + (PROMPT[:2] if choices else []))


@contextmanager
def conversation(frames, **features):
    with reader("hsr", frames, **features) as speech, patch.multiple(
            live, vad_history=deque([(time.monotonic() - 10, .0)]),
            voiced_history={}, voiced_recent={}, VAD_WAIT=0,
            center_burst=lambda *args: (0., 0., 0.)):
        live.VOICES["characters"] = {
            name: {"voice": "af_heart", "speed": 1.}
            for name in ("Mira", "Nell", "Trailblazer")}
        speech.synth.side_effect = lambda text, voice, speed, **kw: (text, speed, 0)
        yield speech


def test_static_dialogue_keeps_the_voiced_decision():
    voiced = True

    def frames():
        nonlocal voiced
        for _ in range(3):
            yield dialogue("My senjor!"), True, None
        voiced = False
        for text in ("My senior!", "Myseniorl", "Mysenjor!", "My senior!"):
            for _ in range(3):
                yield dialogue(text, choices=True), True, None

    with conversation(frames()) as speech, patch.object(
            live, "is_voiced", side_effect=lambda *a, **kw: voiced):
        run_frames()
        assert [e["action"] for e in live.events] == [
            "skipped (voiced)", "choice (read)"], live.events
        assert live.voiced_history["Mira"] == [1, 0]
        assert speech.play.call_count == 1


def test_static_dialogue_releases_on_new_line_and_speaker():
    line = "Remember the old harbor."
    flicker = "Remember the old harhor."
    rows = ([dialogue(line)] * 3 + [dialogue(flicker, "Nell")] * 3
            + [dialogue(line)] * 3 + [dialogue("Rem", "Nell")]
            + [dialogue(line, "Nell")] * 3
            + [dialogue("Phew… Never mind.")] * 3
            + [dialogue("Phew… Néver mind. The ferry is here.")] * 3)
    with conversation([(row, True, None) for row in rows]) as speech:
        run_frames()
        assert [call.args[0] for call in speech.play.call_args_list] == [
            line, line, "Phew… Never mind.", "The ferry is here."]
        assert [e["speaker"] for e in live.events if e["cls"] == "spoken"] == [
            "Mira", "Nell", "Mira", "Mira"]


def test_muted_reads():
    # One OCR miss must not repeat the prompt. Two full misses release
    # the same choice when the player returns to it.
    frames = ([SHOT_2] * 5 + [CUTSCENE] * 5 + [[], []] + [CUTSCENE] * 3
              + [[], []] + [CUTSCENE] * 3)
    reads = [(x, i != 11, None) for i, x in enumerate(frames)]
    with reader("hsr", reads, number_choices=True) as speech:
        live.VOICES["always_voiced"] = ["Rin Tohsaka", "Ebby", "Trailblazer"]
        live.VOICES["characters"]["The Herta"] = {"voice": "af_nova", "speed": 1.1}
        assert live.pick_voice("The Herta") == ("af_nova", 1.1)
        assert live.pick_voice(
            "The harbor office closes at dusk") == ("bm_george", 1.0)
        assert live.pick_voice(None) == ("bm_george", 1.0)
        run_frames()
        muted = [e["speaker"] for e in live.events if e["action"] == "muted char"]
        assert muted == live.VOICES["always_voiced"] + ["Trailblazer"], muted
        speech.try_synth.assert_not_called()
        speech.play.assert_not_called()
        assert (live.STATE / "captures" / "custom_words.txt").is_file()
        assert live.start_webui.call_args.args[0]["log_path"] == str(live.STATE / "live.log")


def test_switch_during_blank_frame():
    def frames():
        live.commands.put(("game", "hsr"))
        yield [box("• Chat:", .058, .052, .016), box("Open", .631, .483)], True, None
        assert feature in hud.cues
        speech.hud_cue = (feature, "open")
        yield [], True, None
        speech.stop.assert_called_once()  # before shutdown

    for feature in ("interaction_prompts", "tracked_objectives"):
        hud = live.HudReader()
        with reader("genshin", frames(), **{feature: True}) as speech, \
                patch.object(live, "HudReader", return_value=hud):
            run_frames()
            assert live.game.profile.name == "hsr"
            assert not hud.cues
            speech.play.assert_not_called()


def test_repeat_mid_article():
    # Scroll one more row into view while the title is playing. Repeating
    # the current article must leave the independently queued row intact.
    extra = "The lighthouse keeper signed the report."
    page = article()
    scrolled = article(row(extra, .665))
    text = " ".join(GENSHIN.classify_quickread(page))
    chunks = live.reader_chunks(text)
    assert len(chunks) > 1

    def frames():
        yield page, True, None
        yield page, True, None
        for _ in range(20):
            if speech.play.called:
                break
            yield scrolled, True, None
        assert speech.play.called
        speech.playing = speech.qr_playing = True
        # Let the next chunk render ahead and settle the new row.
        yield scrolled, True, None
        yield scrolled, True, None
        live.commands.put(("reader_action", "repeat", False, result))
        yield scrolled, True, None
        assert result.done()
        speech.playing = speech.qr_playing = False
        for _ in range(12):
            yield scrolled, True, None

    for fails in (False, True):
        result = Future()
        with reader("genshin", frames(), repeat=True) as speech:
            if fails:
                def render(spk, part, voice, speed, **kw):
                    return (None if part == text else part), speed, 0
                speech.try_synth.side_effect = render
            run_frames()
            if fails:
                assert isinstance(result.exception(), RuntimeError)
            else:
                assert result.result() == {"ok": True}
            played = [call.args[0] for call in speech.play.call_args_list]
            expected = chunks if fails else [chunks[0], text]
            assert played == [*expected, extra], played


def test_repeat_while_next_item_renders():
    page = article()
    previous = "The book is on the table."
    result = Future()

    def frames():
        yield page, True, None
        # The second sighting starts rendering the title. The next command
        # runs before the title can play, so Repeat still refers to previous.
        live.commands.put(("reader_action", "repeat", False, result))
        yield page, True, None
        for _ in range(12):
            yield page, True, None

    with reader("genshin", frames(), repeat=True) as speech:
        live.remember_story(None, previous)
        run_frames()
        assert result.result(timeout=0) == {"ok": True}
        played = [call.args[0] for call in speech.play.call_args_list]
        text = " ".join(GENSHIN.classify_quickread(page))
        assert played == [previous, *live.reader_chunks(text)], played


if __name__ == "__main__":
    test_static_dialogue_keeps_the_voiced_decision()
    test_static_dialogue_releases_on_new_line_and_speaker()
    test_muted_reads()
    test_switch_during_blank_frame()
    test_repeat_mid_article()
    test_repeat_while_next_item_renders()
    print("ok    chat, choices, casting, game switches and article replay")
