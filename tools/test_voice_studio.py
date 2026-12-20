"""Exercise Flask → command queue → saved pack → live speech without
hardware. A deterministic engine makes preview/live sample equality testable.
"""
import io
import json
import queue
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soundfile as sf
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import live
from hv_platform import win32
import voice_design
import voice_studio
import voicepack


class Engine:
    def __init__(self):
        self.custom = {}
        self.calls = []
        self.fail = False

    def voice_style(self, name):
        if name in self.custom:
            return self.custom[name]
        assert name in ("af_heart", "bm_lewis")
        return np.full(voicepack.SHAPE, 1 if name == "af_heart" else 3, np.float32)

    def register_voice(self, name, path):
        self.custom[name] = voicepack.read(path)

    def forget_voice(self, name):
        self.custom.pop(name, None)

    def synth(self, text, voice, speed):
        style = float(self.voice_style(voice)[0, 0, 0])
        self.calls.append((text, style, speed))
        if self.fail:
            return None
        t = np.arange(9600) / 24000
        return (.3 * np.sin(2 * np.pi * 120 * style * t)).astype("float32")


def make_speech():
    speech = live.Speech.__new__(live.Speech)
    speech.np, speech.sf = np, sf
    speech.tts = Engine()
    speech.sia = SimpleNamespace(polarity_scores=lambda text: {"compound": 0.})
    speech._effects = {"sound.wav": np.full(8000, .25, np.float32)}
    return speech


def check(state):
    speech = make_speech()
    voices = live.VOICES
    app = Flask("studio_test")
    app.testing = True

    def enqueue(cmd):
        live.commands.put(cmd)
        live.handle_commands(speech, [])

    def catalog():
        return live.VOICE_CATALOG + list(voices.get("custom_voices", {}))

    shared = dict(voices=voices, commands=SimpleNamespace(put=enqueue),
                  events=[{"id": 1, "text": "Hello", "can_replay": True},
                          {"id": 2, "text": "Ignored", "can_replay": False}],
                  voice_import={}, preview_voice=speech.preview)
    voice_studio.register(app, shared, catalog)
    client = app.test_client()

    def post(action, **kwargs):
        return client.post("/api/studio/" + action, json=kwargs)

    parts = [{"voice": "af_heart", "weight": 3}, {"voice": "bm_lewis", "weight": 1}]
    knobs = {"pitch": 2, "formant": -1, "speed": 1.1, "tone": 1,
             "resonance": -2, "grit": 12, "effect": "ethereal", "mix": 45}
    data = dict(text="First. *chime* Next.", parts=parts, design=knobs, name="Cloud")
    for changes in ({"text": " "}, {"text": "a" * 241}, {"parts": []},
                    {"parts": parts * 5}, {"parts": [{"voice": "bogus", "weight": 1}]},
                    {"parts": [{"voice": "af_heart", "weight": float("nan")}]},
                    {"design": {"pitch": 6}}, {"design": {"speed": True}},
                    {"design": {"file": "bogus"}}, {"design": {"effect": "unknown"}},
                    {"design": {"tone": float("inf")}}, {"design": []}):
        assert post("preview", **(data | changes)).status_code == 400
    assert post("save", **data, pool="any").status_code == 400
    assert post("pool", voice="af_heart", pool="male").status_code == 400
    assert not speech.tts.calls

    metrics = list(live.stats["synth_ms"])
    response = post("preview", **data)
    assert response.status_code == 200 and response.mimetype == "audio/wav"
    audio, rate = sf.read(io.BytesIO(response.data), dtype="float32")
    assert rate == 24000 and audio.ndim == 1
    assert speech.tts.calls == [("First.", 1.5, 1.1), ("Next.", 1.5, 1.1)]
    assert list(live.stats["synth_ms"]) == metrics
    assert not speech.tts.custom and not list(state.iterdir())
    assert "custom_voices" not in voices
    assert post("preview", **(data | {"text": "…"})).status_code == 400
    assert not speech.tts.custom

    voice = post("save", **data).json["voice"]
    assert voice == "cu_cloud"
    assert voice in catalog()
    state_json = client.get("/api/studio").json
    assert state_json["recent"] == [{"id": 1, "speaker": "Narrator", "text": "Hello"}]
    library = state_json["installed"][voice]
    assert library["parts"] == parts
    assert "file" not in library and library["pool"] == "manual"
    assert library["design"] == voice_design.settings(knobs)
    assert live.auto_cast("First", "female") != voice
    assert post("pool", voice=voice, pool="female").status_code == 200
    assert live.auto_cast("Second", "male") != voice
    assert live.auto_cast("Third", "female") == voice
    assert live.pick_voice("First")[0] != voice
    assert post("pool", voice=voice, pool="manual").status_code == 200
    assert live.pick_voice("Third")[0] == voice

    # Reload exactly what the next launch sees.
    voices.clear()
    voices.update(json.loads(live.VOICES_PATH.read_text(encoding="utf-8")))
    speech = make_speech()
    live.register_custom_voices(speech)
    rendered, speed, _ = speech.synth(data["text"], voice)
    assert speed == 1.1 and np.allclose(audio, rendered, atol=1/32768)
    first_end = 9600 + round(24000 * live.SENTENCE_GAP)
    assert (rendered[first_end:first_end + 8000] == .25).all()
    assert speech.synth("Hello!", voice, 1.05)[1] == round(1.05 * 1.1 * 1.03, 3)

    # A derivative owns its tensor. No nested processing or orphaned sources.
    copy = post("save", **(data | {"parts": [{"voice": voice, "weight": 1}]})).json["voice"]
    assert copy == "cu_cloud2"
    voices["defaults"]["narrator"] = voice
    live.save_voices()
    original = live.VOICES_PATH.read_bytes()
    with patch.object(live, "save_voices", side_effect=OSError("disk full")):
        enqueue(("delvoice", voice))
    assert live.voice_import["state"] == "error"
    assert live.VOICES_PATH.read_bytes() == original
    assert live.pick_voice("Third")[0] == live.pick_voice(None)[0] == voice
    assert voice in speech.tts.custom and (state / voices["custom_voices"][voice]["file"]).is_file()
    enqueue(("delvoice", voice))
    enqueue(("assign", "Third", voice))  # stale tab after deletion
    assert voice not in catalog() and "Third" not in voices["characters"]
    assert live.pick_voice(None)[0] == "bm_george"
    assert np.array_equal(speech.synth(data["text"], copy)[0], rendered)
    assert list(live.CUSTOM_VOICES.iterdir()) == [live.CUSTOM_VOICES / (copy + ".safetensors")]

    speech.tts.fail = True
    shared["preview_voice"] = speech.preview
    assert post("preview", **data).status_code == 400
    assert post("save", **data).status_code == 400
    speech.tts.fail = False
    with patch.object(live, "save_voices", side_effect=OSError("disk full")):
        try:
            live.studio_change(speech, "save", ("Broken", [("af_heart", 1)],
                                               voice_design.settings({}), "manual"))
            raise AssertionError("failed write accepted")
        except OSError:
            pass
    assert list(speech.tts.custom) == list(voices["custom_voices"]) == [copy]
    assert len(list(live.CUSTOM_VOICES.iterdir())) == 1

    # A second entry can still need the installed copy.
    path = state / voices["custom_voices"][copy]["file"]
    voices["custom_voices"]["cu_shared"] = {"file": str(path)}
    enqueue(("delvoice", copy))
    assert path.is_file() and copy not in catalog()

    # A custom path to an original file is not an installed copy.
    external = state / "download.safetensors"
    path.rename(external)
    voices["custom_voices"]["cu_shared"]["file"] = external.name
    enqueue(("delvoice", "cu_shared"))
    assert external.is_file() and "cu_shared" not in catalog()


def check_windows(state):
    # Real Windows style loading, registration and sample conversion. Only
    # kokoro.create itself needs a model, so stand in for just that call.
    path = state / "voices.bin"
    with path.open("wb") as f:
        np.savez(f, af_heart=np.ones(voicepack.SHAPE, np.float32),
                 bm_lewis=np.full(voicepack.SHAPE, 3, np.float32))

    def create(text, voice, speed, lang):
        assert np.all(voice == 1.5) and lang == "en-us" and speed == .9
        return .2 * np.sin(np.arange(12000) / 8), 24000

    speech = make_speech()
    tts = win32.Tts.__new__(win32.Tts)
    tts.np, tts.custom, tts.VOICES = np, {}, path
    tts.kokoro = SimpleNamespace(create=create)
    speech.tts = tts
    controls = voice_design.settings({"speed": .9, "pitch": -2})
    parts = [("af_heart", 3), ("bm_lewis", 1)]
    preview, sr = sf.read(io.BytesIO(speech.preview("Hello.", parts, controls)))
    assert sr == 24000 and not tts.custom
    voice, _ = live.install_design(speech, "Windows mix", parts, controls, "manual")
    rendered, _, _ = speech.synth("Hello.", voice)
    assert np.allclose(preview, rendered, atol=1/32768)


def test_studio():
    with tempfile.TemporaryDirectory() as folder:
        state = Path(folder)
        voices = {"characters": {}, "defaults": {"narrator": "bm_george"},
                  "settings": {"sound_effects": {"chime": "sound.wav"}}}
        with patch.multiple(live, STATE=state, VOICES=voices, commands=queue.Queue(),
                            VOICES_PATH=state / "voices.json",
                            CUSTOM_VOICES=state / "voices_custom"):
            check(state)
            check_windows(state)


if __name__ == "__main__":
    test_studio()
    print("studio preview, save, auto-cast, restart, rollback and deletion passed")
