"""Exercise dashboard requests through the real reader queue and settings file."""
import json
import os
import sys
import tempfile
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    with tempfile.TemporaryDirectory() as state:
        os.environ["HOYOVOICE_STATE_DIR"] = state
        import live
        import webui
        import accessibility

        assert live.VOICES_PATH.parent == Path(state)
        app = webui.Flask("test")
        with patch.object(webui, "Flask", return_value=app), patch("socket.socket"), \
                patch("threading.Thread"):
            webui.start_webui({"voices": live.VOICES, "commands": live.commands})
        client = app.test_client()
        speech = Mock()
        speech.try_synth.return_value = ([1], 1., 0)
        enqueue = live.commands.put
        stopped = []

        def dispatch(command):
            enqueue(command)
            stopped.append(live.handle_commands(speech, []))

        url = "/api/accessibility"

        def save(prefs, baseline=None):
            if baseline is None:
                baseline = client.get(url).get_json()
            with patch.object(live.commands, "put", dispatch):
                return client.post(url, json=dict(values=prefs, baseline=baseline))

        def action(name, shortcut=False):
            with patch.object(live.commands, "put", dispatch):
                return client.post(url + "/action", json=dict(action=name, shortcut=shortcut))

        page = client.get("/accessibility").get_data(as_text=True)
        assert all(f'name="{key}"' in page for key in accessibility.KEYS)
        defaults = client.get(url).get_json()
        assert defaults == accessibility.normalize(None)
        assert action("repeat").status_code == 403
        assert action("read_screen").status_code == 403
        assert save({"enabled": True}).status_code == 400
        full = dict.fromkeys(defaults, True)
        before = live.VOICES_PATH.read_bytes()
        with patch.object(live, "save_voices", side_effect=OSError):
            assert save(full).status_code == 500
        assert live.VOICES_PATH.read_bytes() == before
        assert client.get(url).get_json() == defaults
        assert save(full).get_json() == full
        assert json.loads(live.VOICES_PATH.read_text(encoding="utf-8"))["settings"]["accessibility"] == full
        live.observing["on"] = False
        assert action("read_screen").status_code == 409
        assert not live.screen_read.active
        live.observing["on"] = True
        assert action("read_screen", True).status_code == 200
        assert live.screen_read.requested
        assert save(dict(full, read_screen=False)).status_code == 200
        assert not live.screen_read.active
        assert save(full).status_code == 200
        assert action("repeat").status_code == 409
        options = [f"Choose a different destination {i}" for i in range(1, 8)]
        live.remember_story(None, " … ".join(options), options=options)
        live.add_event("test", "spoken", None, "Ignore this test")
        for shortcut in (False, True):
            assert action("repeat", shortcut).status_code == 200
            assert speech.try_synth.call_args.args[1].endswith("Option 7, " + options[-1])
        assert action("stop").status_code == 200 and stopped[-1]
        speech.stop.assert_called_once()
        was_on = live.observing["on"]
        assert action("pause", True).status_code == 200
        assert live.observing["on"] != was_on
        # A list of three or more needs no option of its own to repeat.
        assert save(dict(full, number_choices=False)).status_code == 200
        assert action("repeat").status_code == 200
        assert speech.try_synth.call_args.args[1] == " … ".join(options)
        live.remember_story("Mira", "A full sentence.", dialogue=True)
        live.VOICES["characters"]["Mira"] = {"voice": "af_bella"}
        assert action("repeat").status_code == 200
        assert speech.try_synth.call_args.args[1] == "Mira. A full sentence."
        assert save(dict(full, enabled=False)).status_code == 200
        assert action("stop").status_code == 403
        assert save(dict(full, status=False), baseline=full).status_code == 409
        assert not client.get(url).get_json()["enabled"]
        stale = Future()
        dispatch(("reader_action", "repeat", False, stale))
        assert isinstance(stale.exception(), ValueError)
        assert save(defaults).get_json() == defaults
        live.SPOKEN_CACHE.parent.mkdir(exist_ok=True)
        dispatch(("clearlog",))
        assert not live.last_story
        print("ok    accessibility settings, replay, shortcut and stop commands")


if __name__ == "__main__":
    main()
