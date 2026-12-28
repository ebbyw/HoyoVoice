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
from .benchmark import measure, shades
from .direction import CAST, CUES, QWEN
from .qwen import (SHADES, Continuity, Qwen, actor_for, delivery, label, setup_hint,
                   shade_for, start_realtime, start_with_qwen)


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

    def test_realtime_needs_verified_windows_install(self):
        with tempfile.TemporaryDirectory() as tmp, patch("sys.platform", "win32"), \
                patch("voice_lab.qwen.HOME", Path(tmp)), patch("voice_lab.qwen.setup_hint", return_value=""):
            worker = Path(tmp) / "rtx/realtime/Scripts/python.exe"
            worker.parent.mkdir(parents=True)
            worker.touch()
            self.assertFalse(start_realtime())
            (worker.parent.parent / "verified").touch()
            self.assertTrue(start_realtime())
            worker.unlink()
            self.assertFalse(start_realtime())

    def test_mac_install_override_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp, patch("voice_lab.qwen.HOME", Path(tmp)), \
                patch("sys.platform", "darwin"), patch.dict(
                os.environ, HOYOVOICE_BACKEND="", HOYOVOICE_DIALOGUE=""):
            self.assertFalse(start_with_qwen())
            worker = Path(tmp) / "venv/bin/python"
            worker.parent.mkdir(parents=True)
            worker.touch()
            self.assertFalse(start_realtime())
            (Path(tmp) / "qwen.files").touch()
            self.assertTrue(start_with_qwen())
            self.assertTrue(start_realtime())
            os.environ["HOYOVOICE_DIALOGUE"] = "kokoro"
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

    def test_voices_sharing_a_preset_get_their_own_shade(self):
        catalog = ["af_heart", "af_bella", "af_aoede", "af_jessica", "am_onyx", "am_liam"]
        serena = [v for v in catalog if actor_for(v) == "Serena"]
        self.assertEqual(len(serena), 4)
        shades = [shade_for(v, None, catalog) for v in serena]
        self.assertEqual(len(set(shades)), 4)
        self.assertTrue(set(shades) <= set(SHADES))
        # The audition pair is the preset as shipped.
        self.assertEqual(shade_for("af_heart", None, catalog), "")
        self.assertEqual(shade_for("am_onyx", None, catalog), "")
        self.assertNotEqual(shade_for("am_liam", None, catalog), "")

    def test_a_shade_does_not_move_when_custom_packs_are_added(self):
        catalog = ["af_heart", "af_bella", "af_aoede"]
        before = [shade_for(v, None, catalog) for v in catalog]
        longer = ["cu_first"] + catalog + ["cu_last"]
        self.assertEqual([shade_for(v, None, longer) for v in catalog], before)
        self.assertEqual(shade_for("cu_first", None, longer), "")

    def test_shade_overrides(self):
        catalog = ["af_heart", "af_bella"]
        auto = shade_for("af_bella", None, catalog)
        self.assertTrue(auto)
        # A preset alone is that preset as shipped. A second word picks a shade.
        self.assertEqual(shade_for("af_bella", {"af_bella": "Ryan"}, catalog), "")
        chosen = {"af_bella": "Ryan deep", "cu_custom": "Ono_Anna light"}
        self.assertEqual((actor_for("af_bella", chosen), shade_for("af_bella", chosen, catalog)),
                         ("Ryan", "deep"))
        self.assertEqual((actor_for("cu_custom", chosen), shade_for("cu_custom", chosen, catalog)),
                         ("Ono_Anna", "light"))
        # A typo keeps the automatic preset and shade. Kokoro has no shade.
        typo = {"af_bella": "Ryan nope"}
        self.assertEqual((actor_for("af_bella", typo), shade_for("af_bella", typo, catalog)),
                         ("Serena", auto))
        self.assertEqual(shade_for("af_bella", {"af_bella": "kokoro"}, catalog), "")

    def test_a_voice_with_a_voice_print_speaks_as_itself(self):
        prints = frozenset({"af_bella"})
        catalog = ["af_heart", "af_bella"]
        self.assertEqual(actor_for("af_bella", None, prints), "af_bella")
        self.assertEqual(shade_for("af_bella", None, catalog, prints), "")
        # Without a print, the preset and its shade stand in as before.
        self.assertEqual(actor_for("af_heart", None, prints), "Serena")
        self.assertEqual(actor_for("af_bella"), "Serena")
        # A choice in settings wins over the voice's own print.
        chosen = {"af_bella": "Ryan deep"}
        self.assertEqual((actor_for("af_bella", chosen, prints),
                          shade_for("af_bella", chosen, catalog, prints)), ("Ryan", "deep"))
        self.assertIsNone(actor_for("af_bella", {"af_bella": "kokoro"}, prints))

    def test_voice_prints_take_spare_rows(self):
        table = np.zeros((3072, 4), np.float32)
        cfg = SimpleNamespace(spk_id={"serena": 2900, "ryan": 2902},
                              spk_is_dialect={"serena": False, "ryan": False},
                              codec_language_id={"english": 2901}, codec_bos_id=2903)
        prints = {"am_liam": np.full(4, 2, np.float32), "af_bella": np.ones(4, np.float32)}
        self.assertEqual(qwen_worker.place(table, cfg, prints), ["af_bella", "am_liam"])
        rows = [cfg.spk_id["af_bella"], cfg.spk_id["am_liam"]]
        self.assertEqual(len(set(rows) - {2900, 2901, 2902, 2903}), 2)
        self.assertTrue((table[rows[0]] == 1).all() and (table[rows[1]] == 2).all())
        self.assertIs(cfg.spk_is_dialect["am_liam"], False)
        self.assertEqual((cfg.spk_id["serena"], cfg.spk_id["ryan"]), (2900, 2902))
        # A print of the wrong size is refused before anything is written.
        before = table.copy(), dict(cfg.spk_id)
        with self.assertRaises(ValueError):
            qwen_worker.place(table, cfg, {"af_sky": np.ones(4, np.float32),
                                           "af_nova": np.ones(3, np.float32)})
        self.assertTrue((table == before[0]).all() and cfg.spk_id == before[1])

    def test_voice_print_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prints.npz"
            self.assertEqual(qwen_worker.voice_prints(path), {})
            np.savez(path, af_bella=np.arange(4, dtype=np.float16))
            prints = qwen_worker.voice_prints(path)
        self.assertEqual(list(prints), ["af_bella"])
        self.assertEqual((prints["af_bella"].dtype, prints["af_bella"].tolist()),
                         (np.float32, [0, 1, 2, 3]))

    def test_shade_table_and_label(self):
        self.assertEqual(next(iter(SHADES.items())), ("", (0, 0)))
        self.assertEqual(len(set(SHADES.values())), len(SHADES))
        for pitch, formant in SHADES.values():
            self.assertTrue(-5 <= pitch <= 5 and -3 <= formant <= 3)
        self.assertEqual(label("Aiden", ""), "Aiden")
        self.assertEqual(label("Aiden", "low"), "Aiden · low")
        self.assertIsNone(label(None, ""))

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
        # A build of the library that will not take voice prints still speaks
        # the presets: the worker reports no extra voices.
        with patch.dict("sys.modules", torch=torch, qwen_tts=SimpleNamespace(Qwen3TTSModel=model)), \
                patch("sys.platform", "win32"), patch.object(
                    qwen_worker, "voice_prints", return_value={"af_bella": np.ones(2048)}):
            render, voices = qwen_worker.load()
            self.assertEqual(render("Hi", "Ryan", "Warm", 123), ("samples", 24000))
            self.assertEqual(voices, [])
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
                patch.object(qwen_worker, "load", return_value=(render, ["af_bella"])):
            qwen_worker.serve()
        render.assert_called_once_with(*request, 120)
        reply = stdout.getvalue().encode("ascii")
        # The worker says which extra voices it loaded before its first clip.
        self.assertEqual(reply.split(b"\n")[0], b'HV_VOICES ["af_bella"]')
        proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b"progress\n" + reply * 2))
        qwen = Qwen()
        self.addCleanup(qwen.close)
        qwen.proc = proc
        self.assertEqual(qwen.voices, frozenset())
        first = qwen.synth(*request)
        self.assertEqual(first.size, samples.size)
        self.assertEqual(qwen.voices, frozenset({"af_bella"}))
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

    def test_shade_audition_reuses_one_take_per_preset(self):
        import soundfile as sf
        take = (.2 * np.sin(2 * np.pi * 200 * np.arange(24000) / 24000)).astype(np.float32)
        qwen = Mock()
        qwen.synth.return_value = take
        with tempfile.TemporaryDirectory() as tmp:
            shades(qwen, Path(tmp))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()),
                             sorted(name + ".wav" for name in QWEN))
            audio, rate = sf.read(Path(tmp) / "Ryan.wav")
        # Shades differ only by the shade when they come from the same take.
        self.assertEqual([c.args[1] for c in qwen.synth.call_args_list], list(QWEN))
        self.assertEqual((len(audio), rate),
                         (len(SHADES) * 24000 + (len(SHADES) - 1) * 12000, 24000))
        first, second = audio[:24000], audio[36000:60000]
        peak = lambda x: np.abs(np.fft.rfft(x * np.hanning(len(x)))).argmax()
        self.assertEqual(peak(first), 200)
        self.assertAlmostEqual(peak(second) / 200, 2 ** (list(SHADES.values())[1][0] / 12), delta=.02)

    def test_benchmark_short_first_sentence(self):
        for n, expected in [(24000, 100), (9000, 500)]:
            with patch("voice_lab.benchmark.perf_counter", side_effect=[0., .1, .5]):
                audio, first, total = measure(lambda _: np.ones(n), ["First.", "Second."])
                self.assertEqual((first, total, len(audio)), (expected, 500, 2 * n + 1920))


if __name__ == "__main__":
    unittest.main()
