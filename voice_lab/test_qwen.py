"""Hardware-free checks for the optional Windows worker and performance test."""
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import numpy as np

from . import qwen_worker
from .benchmark import measure
from .direction import CAST, CUES, QWEN
from .qwen import Continuity, Qwen, actor_for, delivery, setup_hint, start_with_qwen


class StartupTests(unittest.TestCase):
    def test_windows_needs_local_worker_and_model_even_with_user_setting(self):
        with tempfile.TemporaryDirectory() as tmp, patch("sys.platform", "win32"), \
                patch.dict(os.environ, HOYOVOICE_BACKEND="", HOYOVOICE_DIALOGUE="qwen"), \
                patch("voice_lab.qwen.worker_python", return_value=Path(tmp) / "python.exe"), \
                patch("voice_lab.qwen.WEIGHTS", Path(tmp)):
            self.assertIn("Qwen.cmd setup", setup_hint())
            self.assertFalse(start_with_qwen())
            for name in qwen_worker.MODEL_FILES:
                path = Path(tmp) / name
                path.parent.mkdir(exist_ok=True)
                path.touch()
            self.assertFalse(start_with_qwen())
            (Path(tmp) / "python.exe").touch()
            self.assertTrue(start_with_qwen())
            del os.environ["HOYOVOICE_DIALOGUE"]
            self.assertTrue(start_with_qwen())
            os.environ["HOYOVOICE_DIALOGUE"] = "kokoro"
            self.assertFalse(start_with_qwen())
            os.environ["HOYOVOICE_DIALOGUE"] = ""
            (Path(tmp) / "speech_tokenizer/model.safetensors").unlink()
            self.assertFalse(start_with_qwen())

    def test_mac_opt_in_and_replay(self):
        with patch("sys.platform", "darwin"), patch.dict(
                os.environ, HOYOVOICE_BACKEND="", HOYOVOICE_DIALOGUE=""):
            self.assertFalse(start_with_qwen())
            os.environ["HOYOVOICE_DIALOGUE"] = "qwen"
            self.assertTrue(start_with_qwen())
            os.environ["HOYOVOICE_BACKEND"] = "replay"
            self.assertFalse(start_with_qwen())


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.context = Continuity()

    def plan(self, text, who="Mira", now=10):
        return self.context.plan(who, "Vivian", text, 0, now)

    def test_one_followup_per_character_without_transcript(self):
        base, _ = self.plan("The path turns here…")
        self.assertIn("brisk pace", base)
        _, cue = self.plan("Wow, the lighthouse is working!")
        self.assertEqual(cue, "impressed")
        # Planning alone does not commit a speculative read.
        self.assertEqual(self.plan("The path turns here.")[0], base)
        self.context.played("Mira", cue, 1)
        self.assertEqual(list(self.context.recent), [("Mira", "impressed", 1)])
        self.assertEqual(self.plan("The path turns here.", "Nell")[0], base)
        self.context.played("Nell", "concerned", 3)
        note, cue = self.plan("The path turns here…")
        self.assertEqual(note, base + " Still impressed, with a small smile.")
        self.assertIsNone(cue)
        self.context.played("Mira", cue, 10)
        self.assertEqual(self.plan("The path turns here.")[0], base)

    def test_expiry_and_capacity(self):
        self.context.played("Mira", "impressed", 1)
        self.assertIn("Still impressed", self.plan("We made it.", now=31)[0])
        self.assertNotIn("impressed", self.plan("We made it.", now=31.1)[0])
        for i, name in enumerate(("Ren", "Iris", "Nell")):
            self.context.played(name, None, 2+i)
        self.assertEqual(len(self.context.recent), 3)
        self.assertNotIn("impressed", self.plan("We made it.")[0])

    def test_new_direction_wins(self):
        self.context.played("Mira", "impressed", 1)
        self.assertEqual(self.plan("Look out!"), (CUES["urgent"], None))
        self.assertNotIn("impressed", self.plan("Why is the door open?")[0])
        note, cue = self.plan("I can’t see the shore.")
        self.assertEqual(cue, "concerned")
        self.assertIn("Slightly concerned", note)
        self.context.clear()
        self.assertFalse(self.context.recent)


class WorkerTests(unittest.TestCase):
    def test_voice_mapping(self):
        for role in CAST.values():
            self.assertEqual(actor_for(role["kokoro"]), role["qwen"])
        self.assertIn(actor_for("bm_lewis"), QWEN)
        self.assertIsNone(actor_for("cu_custom"))
        self.assertEqual(actor_for("cu_custom", {"cu_custom": "Ryan"}), "Ryan")
        self.assertIsNone(actor_for("cu_custom", {"cu_custom": "not-a-voice"}))
        # "kokoro" keeps one voice on Kokoro. Other voices and typos keep the default.
        self.assertEqual(actor_for("bm_george"), "Uncle_Fu")
        self.assertIsNone(actor_for("bm_george", {"bm_george": "kokoro"}))
        self.assertIsNone(actor_for("bm_george", {"bm_george": "Kokoro"}))
        self.assertEqual(actor_for("bm_george", {"af_heart": "kokoro"}), "Uncle_Fu")
        self.assertEqual(actor_for("bm_george", {"bm_george": "not-a-voice"}), "Uncle_Fu")

    def test_cues(self):
        self.assertEqual(delivery("Look out!", -.7), CUES["urgent"])
        self.assertEqual(delivery("Wonderful!", .8), CUES["joyful"])
        self.assertEqual(delivery("It's a long way.", 0.), CUES["neutral"])

    def test_rtx_signature(self):
        cuda = SimpleNamespace(is_available=lambda: True, get_device_properties=lambda i:
                               SimpleNamespace(name="gpu", total_memory=8 * 2**30, major=8))
        torch = SimpleNamespace(cuda=cuda, __version__="2", version=SimpleNamespace(cuda="12"),
                                bfloat16="bf16", float16="fp16")
        model = Mock()
        model.from_pretrained.return_value.generate_custom_voice.return_value = (["samples"], 24000)
        with patch.dict("sys.modules", torch=torch, qwen_tts=SimpleNamespace(Qwen3TTSModel=model)), \
                patch("sys.platform", "win32"):
            render = qwen_worker.load()
            self.assertEqual(render("Hi", "Ryan", "Warm", 123), ("samples", 24000))
        self.assertEqual(model.from_pretrained.call_args.kwargs["dtype"], "bf16")
        model.from_pretrained.return_value.generate_custom_voice.assert_called_once_with(
            text="Hi", speaker="Ryan", language="English", instruct="Warm", max_new_tokens=123)

    def test_real_protocol_and_cache(self):
        samples = np.full(12000, .15, dtype=np.float32)
        request = ["A pause…", "Ryan", "Quiet."]
        raw = json.dumps(request) + "\n"
        stdout = io.StringIO()
        render = Mock(return_value=(samples, 24000))
        with patch("sys.stdin", io.StringIO(raw)), patch("sys.stdout", stdout), \
                patch.object(qwen_worker, "load", return_value=render):
            qwen_worker.serve()
        render.assert_called_once_with(*request, 120)
        reply = stdout.getvalue().encode("ascii")
        proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b"progress\n" + reply * 2))
        qwen = Qwen()
        self.addCleanup(qwen.close)
        qwen.proc = proc
        first = qwen.synth(*request)
        self.assertEqual(first.size, samples.size)
        self.assertIs(first, qwen.synth(*request))
        self.assertEqual(proc.stdin.getvalue(), raw.encode("ascii"))
        qwen.synth(request[0], request[1], "Angry.")
        self.assertEqual(qwen.cached.cache_info().misses, 2)
        self.assertIsNone(qwen.synth("EOF", "Ryan", ""))
        self.assertTrue(qwen.failed)
        self.assertIsNone(qwen.synth(*request))

    def test_error_does_not_trigger_a_second_load(self):
        with patch.object(Qwen, "_start", side_effect=OSError("no GPU")) as start:
            qwen = Qwen()
            for _ in range(2):
                self.assertIsNone(qwen.synth("Line", "Serena", ""))
            start.assert_called_once()
            self.assertIn("Kokoro", qwen.status)

    def test_benchmark_short_first_sentence(self):
        for n, expected in [(24000, 100), (9000, 500)]:
            with patch("voice_lab.benchmark.perf_counter", side_effect=[0., .1, .5]):
                audio, first, total = measure(lambda _: np.ones(n), ["First.", "Second."])
                self.assertEqual((first, total, len(audio)), (expected, 500, 2 * n + 1920))


if __name__ == "__main__":
    unittest.main()
