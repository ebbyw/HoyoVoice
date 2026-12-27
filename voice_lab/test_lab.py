"""Device-independent tests. These never fetch weights or open an audio device."""
import unittest
import tempfile
from pathlib import Path
from threading import Event

import numpy as np
import soundfile as sf

from .direction import SCENES, ENGINES, direct, validate, example
from .engines import MacEngines, save_audio
from .server import create_app, Studio, HISTORY


class DirectionTests(unittest.TestCase):
    def test_context_and_character_go_to_director(self):
        s = validate(dict(line="Good to see you.", personality="Prickly.",
                          context="He stole my keys."))
        prompts = []
        result = direct(s, lambda system, user: prompts.append(user) or "wry")
        self.assertEqual(result["label"], "Wry")
        for key in ("personality", "context", "line"):
            self.assertIn(s[key], prompts[0])

    def test_modes_and_untrusted_output(self):
        s = example()
        with self.assertRaises(ValueError):
            direct(s, lambda *args: "say a completely different line")
        self.assertEqual(direct(dict(s, mode="neutral"), None)["note"], "")
        forced = dict(s, mode="manual", cue="Barely audible.", strength="bold")
        self.assertTrue(direct(forced, None)["note"].startswith("Barely audible."))

    def test_explicit_cues(self):
        positive, negative = [validate(x) for x in SCENES[3:5]]
        self.assertEqual(positive["line"], negative["line"])
        self.assertEqual(direct(positive, None)["label"], "Tender")
        self.assertEqual(direct(negative, None)["label"], "Suspicious")
        self.assertEqual(direct(validate(SCENES[1]), None)["label"], "Urgent")

    def test_invalid_inputs(self):
        for data in [None, {}, {"line": "..."}, {"line": "X"*241}, {"line": 123},
                     {"line": "Hi", "qwen": "../other"}, {"line": "Hi", "actor": "/" },
                     {"line": "Hi", "mode": "manual", "cue": "(aside)"},
                     {"line": "Hi", "context": "a"*601}]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                validate(data)


def signal():
    return np.sin(np.arange(12000)*.07).astype("float32")


class FakeEngines:
    def __init__(self):
        self.block = Event()
        self.lines = []
        self.failure = None

    def predict(self, system, user):
        self.block.wait(3)
        return "relieved"

    def render(self, key, scene, direction, path):
        self.lines.append((key, scene["line"]))
        if key == self.failure:
            raise RuntimeError("offline")
        return dict(save_audio(path, signal(), 24000), render=.2, setup=0.)


class StudioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.engines = FakeEngines()
        self.studio = Studio(self.engines, self.path)
        self.addCleanup(self.studio.worker.shutdown)
        self.addCleanup(self.engines.block.set)
        self.client = create_app(self.studio).test_client()

    def test_playable_wavs_with_identical_dialogue(self):
        req = self.client.post("/api/takes", json=example())
        self.assertEqual(req.status_code, 202)
        self.assertEqual(self.client.post("/api/takes", json=example()).status_code, 409)
        self.engines.block.set()
        self.studio.worker.shutdown()
        result = self.client.get("/api/takes").json[0]
        self.assertTrue(result["done"])
        self.assertEqual(self.engines.lines, [(k,example()["line"]) for k in ENGINES])
        for k in ENGINES:
            url = f"/audio/{req.json['id']}/{k}"
            with self.client.get(url) as response:
                self.assertEqual(response.data[:4], b"RIFF")
                self.assertEqual(response.mimetype, "audio/wav")
            with self.client.get(url, headers={"Range":"bytes=0-3"}) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, b"RIFF")
            self.assertEqual(len(result["results"][k]["peaks"]), 112)
        restored = Studio(self.engines, self.path)
        self.addCleanup(restored.worker.shutdown)
        self.assertEqual(restored.snapshot(), [result])

    def test_failed_model_does_not_lose_the_others(self):
        self.engines.failure = "kokoro"
        self.engines.predict = lambda *_: "invalid"
        with self.assertLogs("voice_lab.server", level="ERROR"):
            self.studio.start(example())
            self.studio.worker.shutdown()
        result = self.studio.snapshot()[0]
        self.assertEqual(result["direction"]["label"], "Neutral")
        self.assertIn("error",result["results"]["kokoro"])
        self.assertEqual(result["results"]["vox"]["seconds"], .5)
        self.assertEqual(result["results"]["qwen"]["seconds"], .5)

    def test_routes(self):
        with self.client.get("/") as page:
            self.assertIn(b"Compare voices", page.data)
        self.assertEqual(len(self.client.get("/api/studio").json["cast"]), 4)
        self.assertEqual(self.client.get("/audio/x/vox").status_code, 404)
        self.assertEqual(self.client.post("/api/takes", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/takes", json=example(),
                         headers={"Origin":"https://not-local.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/takes", base_url="http://other.example").status_code, 400)

    def test_trim_history_only_removes_expired_audio(self):
        self.studio.takes = [dict(id=f"{n:032x}") for n in range(HISTORY+1)]
        first = self.studio.path(self.studio.takes[0]["id"], "vox")
        last = self.studio.path(self.studio.takes[-1]["id"], "vox")
        first.touch()
        last.touch()
        self.studio.prune()
        self.assertTrue(first.exists())
        self.assertFalse(last.exists())
        self.assertEqual(len(self.studio.takes), HISTORY)

    def test_reference_is_reused(self):
        engines = MacEngines(self.path)
        calls = []
        def generate(model, **opts):
            calls.append(opts["instruct"])
            return signal(), 24000
        engines.generate = generate
        ref = engines.reference(None, "captain")
        self.assertEqual(engines.reference(None, "captain"), ref)
        self.assertEqual(len(calls), 1)
        self.assertLess(np.max(np.abs(sf.read(ref)[0])), 1.)

    def test_corrupt_audio(self):
        for bad in (np.zeros(4800), np.full(4800,np.nan), [], np.ones(12)):
            with self.assertRaises(ValueError):
                save_audio(self.path / "bad.wav", bad, 24000)
