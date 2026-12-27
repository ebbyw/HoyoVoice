"""Exercise the real sentence renderer and playback clocks without a device."""
import sys
import tempfile
import threading
import time
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import live
from test_cast_playback import conversation, dialogue, run_frames

LINE = "The harbor is quiet. The birds are asleep. Look at the stars!"


class Engine:
    def __init__(self, first=24000):
        self.first = first
        self.calls = []
        self.blocked = threading.Event()
        self.release = threading.Event()

    def synth(self, text, voice, speed):
        self.calls.append((text, voice, speed))
        index = len(self.calls)
        if index == 2:
            self.blocked.set()
            assert self.release.wait(4), "the test never released the next sentence"
        return np.full(self.first if index == 1 else 6000, .1 * index, dtype="float32")


class Player:
    def __init__(self):
        self.clips = []
        self.playing = False
        self.cut = threading.Event()
        self.second = threading.Event()

    def play(self, wav_path, audio, samplerate):
        assert samplerate == 24000
        self.clips.append(audio)
        self.playing = True
        if len(self.clips) == 2:
            self.second.set()

    def stop(self):
        was_playing = self.playing
        self.playing = False
        if was_playing:
            self.cut.set()
        return was_playing


def make_speech(engine):
    # Keep timing tests on the simulated Kokoro engine on Qwen-enabled PCs.
    with patch("voice_lab.qwen.start_with_qwen", return_value=False):
        return make_reader(engine)


def make_reader(engine):
    with patch.multiple(live.backend, create_tts=lambda: engine,
                        create_player=lambda devices: Player()):
        return live.Speech()


@contextmanager
def rendering(first=24000, stream=True, text=LINE):
    engine = Engine(first)
    speech = make_speech(engine)
    render = live.DialogueRender()
    with tempfile.TemporaryDirectory() as folder, patch.multiple(
            live, WAV=Path(folder) / "line.wav", VOICES={"settings": {}},
            recording={"on": False}, stats={**live.stats, "synth_ms": []}):
        worker = threading.Thread(target=render.run,
                                  args=(speech, text, "af_heart", 1., stream))
        worker.start()
        try:
            assert engine.blocked.wait(2)
            yield speech, render, worker
        finally:
            engine.release.set()
            worker.join(2)
            speech.stop()
            assert not worker.is_alive(), "speech worker leaked"


def test_first_sentence_and_recording():
    with rendering() as (speech, render, worker):
        assert render.ready.is_set() and worker.is_alive()
        first, done = render.take()
        assert not done and len(first) == 1 and len(first[0]) == 24000
        live.recording.update(on=True, clips=[], scratch=live.WAV.parent,
                              t0=time.monotonic())
        speech.play(first[0], stream=render, listen_since=123.)
        start = speech.t_play
        player = speech.player
        assert len(player.clips) == 1 and not speech.qr_playing
        assert abs(speech._next_clip - start - 1 - live.SENTENCE_GAP) < .00001
        speech.tts.release.set()
        worker.join(2)
        assert not worker.is_alive()
        assert len({(voice, speed) for _, voice, speed in speech.tts.calls}) == 1
        assert len(live.stats["synth_ms"]) == 1
        # A device can finish later than the predicted end. Never cut it.
        with patch.object(live.time, "monotonic", return_value=start + 1.09):
            speech.advance_dialogue()
            assert len(player.clips) == 1
            player.playing = False
            assert speech.playing
            speech.advance_dialogue()
        assert len(player.clips) == 2 and speech._stream is None
        tail = player.clips[1]
        assert len(tail) == 12000 + int(24000 * live.SENTENCE_GAP)
        assert np.allclose(tail[:6000], .2) and np.allclose(tail[-6000:], .3)
        assert not tail[6000:-6000].any()
        assert speech.t_play == start and speech.listen_since == 123.
        with patch.object(live.time, "monotonic", return_value=start + 1.20):
            speech.stop()
        a, b = live.recording["clips"]
        assert a["end"] is None and abs(b["start"] - a["start"] - 1.09) < .0001
        assert abs(b["end"] - b["start"] - .11) < .0001
        assert all(Path(c["file"]).is_file() for c in (a, b))


def test_joined_fallback():
    for first, stream in ((23999, True), (48000, False)):
        with rendering(first, stream) as (speech, render, worker):
            assert not render.ready.is_set()
            speech.tts.release.set()
            worker.join(2)
            clips, done = render.take()
            assert done and len(clips) == 1
            assert len(clips[0]) == first + 12000 + 2 * int(24000 * live.SENTENCE_GAP)


def test_effect_and_short_opening_are_never_split():
    engine = Engine()
    engine.release.set()
    speech = make_speech(engine)
    speech._effects["bell.wav"] = np.ones(250, dtype="float32")
    settings = {"sound_effects": {"bell": "bell.wav"}}
    with patch.object(live, "VOICES", {"settings": settings}):
        render = live.DialogueRender()
        render.run(speech, "The bell is ringing. *bell* Time to go.",
                   "af_heart", 1., stream=True)
        clips, done = render.take()
        assert done and len(clips) == 1 and len(engine.calls) == 2
        assert len(clips[0]) == 24000 + 250 + 6000 + 2 * int(24000 * live.SENTENCE_GAP)


def test_stop_or_replacement_never_resumes_an_old_line():
    for replace in (False, True):
        with rendering() as (speech, render, worker):
            first, _ = render.take()
            speech.play(first[0], stream=render)
            # Even a slow tail that misses the gap must keep the player busy.
            speech.player.playing = False
            speech._next_clip = 0
            speech.advance_dialogue()
            assert speech.playing
            if replace:
                speech.play(np.ones(2400, dtype="float32"))
            else:
                speech.stop()
            speech.tts.release.set()
            worker.join(2)
            speech.advance_dialogue()
            assert render.cancelled.is_set() and len(speech.tts.calls) == 2
            assert len(speech.player.clips) == (2 if replace else 1)
            assert speech.playing is replace


def test_buffered_opening_waits_for_the_vo_verdict():
    engine = Engine()
    speech = make_speech(engine)
    rows = [(dialogue(LINE), True, None)] * 3
    check = live.is_voiced

    def game_starts_during_gate(since, *args, **kwargs):
        assert engine.blocked.wait(2)
        live.vad_history.append((time.monotonic(), .95))
        return check(since, *args, **kwargs)

    with conversation(rows), patch.object(live, "Speech", return_value=speech), \
            patch.object(live, "speculate_synth", return_value=True), \
            patch.object(live, "is_voiced", side_effect=game_starts_during_gate):
        try:
            run_frames()
        finally:
            engine.release.set()
        assert [e["action"] for e in live.events] == ["skipped (voiced)"]
        assert not speech.player.clips
        assert live.voiced_history == {"Mira": [1, 0]}


def test_announced_names_and_installed_voices_keep_one_buffer():
    rows = [(dialogue(LINE), True, None)] * 3
    for names in (True, False):
        with conversation(rows, speaker_names=names) as speech, \
                patch.object(live, "register_custom_voices"):
            if not names:
                live.VOICES["custom_voices"] = {"cu_test": {}}
                live.VOICES["characters"]["Mira"]["voice"] = "cu_test"
            run_frames()
            speech.synth.assert_called_once()
            assert speech.synth.call_args.kwargs["stream"] is None
            assert speech.synth.call_args.args[0] == ("Mira. " if names else "") + LINE
            speech.play.assert_called_once()


def test_voiceover_during_opening_cancels_buffered_audio():
    engine = Engine()
    speech = make_speech(engine)

    def frames():
        yield dialogue(LINE), True, None
        yield dialogue(LINE), True, None
        assert engine.blocked.wait(2)
        assert len(speech.player.clips) == 1
        assert live.last_story[-1].text == LINE
        # Keep the main loop blocked as a slow OCR read would. A short VO
        # entirely inside the old 200 ms blind spot must reach the watcher.
        render = speech._stream
        live.vad_history.append((speech.t_play + .032, .95))
        assert speech.player.cut.wait(2)
        assert render.cancelled.is_set()
        engine.release.set()
        for _ in range(3):
            yield dialogue(LINE.replace("birds", "blrds")), True, None

    with conversation(frames()), patch.object(live, "Speech", return_value=speech):
        live.VOICES["settings"]["late_yield"] = True
        try:
            run_frames()
        finally:
            engine.release.set()
        assert [e["action"] for e in live.events] == ["yielded to VO"]
        assert len(speech.player.clips) == 1 and not speech.playing
        assert len(engine.calls) == 2


def test_late_voiceover_also_cancels_a_queued_typewriter_ending():
    engine = Engine()
    speech = make_speech(engine)
    opening = "The harbor is quiet. The birds are asleep."
    rows = ([opening] * 3 + [LINE] * 5 + [LINE + " Come back tomorrow."] * 5
            + ["The ferry is here."] * 3)

    def after_listening(*args):
        # The extension has cleared its own gate, but its prefix is
        # playing and the next clip is still in Kokoro.
        if speech.t_play and not engine.release.is_set():
            assert engine.blocked.wait(2)
            live.vad_history.append((time.monotonic(), .95))
            assert speech.player.cut.wait(2)
            live.vad_history.pop()
            engine.release.set()
        return 0., 0., 0.

    with conversation([(dialogue(row), True, None) for row in rows]), \
            patch.object(live, "Speech", return_value=speech), \
            patch.object(live, "center_burst", side_effect=after_listening):
        live.VOICES["settings"]["late_yield"] = True
        try:
            run_frames()
        finally:
            engine.release.set()
        assert [(e["action"], e["text"]) for e in live.events] == [
            ("yielded to VO", opening), ("spoken", "The ferry is here.")]
        assert len(speech.player.clips) == 2


def test_normal_gate_static_text_and_one_clock():
    engine = Engine()
    speech = make_speech(engine)

    def frames():
        yield dialogue(LINE), True, None
        confirmed = time.monotonic()
        yield dialogue(LINE), True, None
        assert engine.blocked.wait(2)
        start = speech.t_play
        assert start - confirmed >= .2
        assert len(speech.player.clips) == 1
        engine.release.set()
        speech.player.playing = False
        # No fresh frames during a long OCR call. Even with late yield
        # disabled the player must start the remainder on its own.
        assert speech.player.second.wait(3)
        with speech._play_lock:
            assert speech.t_play == start
            speech.player.playing = False
            assert not speech.playing
        for _ in range(3):
            yield dialogue(LINE.replace("birds", "blrds"), "Nell"), True, None

    with conversation(frames()), patch.object(live, "Speech", return_value=speech), \
            patch.object(live, "VAD_WAIT", .2):
        try:
            run_frames()
        finally:
            engine.release.set()
        assert [e["action"] for e in live.events] == ["spoken"]
        assert live.last_story[-1].text == LINE
        assert len(engine.calls) == 3
        assert len(speech.player.clips) == 2
        assert live.voiced_history == {"Mira": [0, 1]}


def test_static_line_after_playback_and_one_unstable_frame():
    engine = Engine()
    engine.release.set()
    speech = make_speech(engine)
    gray = np.zeros((540, 960), dtype="float32")
    gray[405:416, 440:521:3] = 220
    gray[435:446, 275:463:3] = 220

    def frames():
        for _ in range(3):
            yield dialogue("At the port."), True, gray
        assert len(speech.player.clips) == 1
        speech.player.playing = False
        # One unrelated OCR result should not release the held line when
        # neither the words nor the nameplate pixels have changed.
        for _ in range(2):
            yield dialogue("Just a scrap."), True, gray
            for _ in range(3):
                yield dialogue("At the pon.", "Nell"), True, gray
        for _ in range(3):
            yield dialogue("At the port."), True, gray
        # A genuine retyping and a new speaker must release the line.
        yield dialogue("At the", "Nell"), True, gray * 0
        for _ in range(3):
            yield dialogue("At the port.", "Nell"), True, gray

    with conversation(frames()), patch.object(live, "Speech", return_value=speech):
        run_frames()
        assert [(e["speaker"], e["text"]) for e in live.events] == [
            ("Mira", "At the port."), ("Nell", "At the port.")]
        assert len(speech.player.clips) == 2


def test_manual_commands_during_first_sentence():
    for action in ("stop", "repeat", "pause"):
        engine = Engine()
        speech = make_speech(engine)
        result = Future()

        def frames():
            yield dialogue(LINE), True, None
            yield dialogue(LINE), True, None
            assert engine.blocked.wait(2)
            render = speech._stream
            assert render is not None
            if action == "pause":
                live.set_observing(speech, False)
                assert render.cancelled.is_set()
                live.set_observing(speech, True)
            else:
                live.commands.put(("reader_action", action, False, result))
            engine.release.set()
            for _ in range(3):
                yield dialogue(LINE), True, None
            assert render.cancelled.is_set()
            if action == "stop":
                for _ in range(3):
                    yield dialogue(LINE + " We should leave now."), True, None

        with conversation(frames(), stop=True, repeat=True), \
                patch.object(live, "Speech", return_value=speech):
            try:
                run_frames()
            finally:
                engine.release.set()
            if action != "pause":
                assert result.result(timeout=0) == {"ok": True}
            if action == "repeat":
                assert len(speech.player.clips) == 2
                assert live.events[-1]["action"] == "re-read"
                assert live.events[-1]["text"] == LINE
                assert [c[0] for c in engine.calls[:3]] == [c[0] for c in engine.calls[3:]]
            else:
                assert len(speech.player.clips) == 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
