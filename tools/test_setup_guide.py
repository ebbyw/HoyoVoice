"""Exercise first-run device changes and startup without touching physical inputs."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def check_reader(root):
    import live
    import webui
    assert live.STATE == root
    live.observing["on"] = False
    speech = Mock()
    speech.screen_audio.return_value = [.1, -.1]
    outputs = []
    speech.player.devices = live.DEVICES

    def play(audio):
        outputs.append(speech.player.devices["output"])
        assert speech.player.devices is not live.DEVICES
    speech.play.side_effect = play
    speech.player.output_fallback = False
    inputs = Mock(return_value=(["USB card", "Webcam"], ["Card sound", "Mic"], ["Headset"]))
    metrics = {"vad": "NO AUDIO"}
    frame = root / "frame.jpg"
    shared = dict(voices=live.VOICES, commands=live.commands, speech=speech,
                  devices=live.DEVICES, observing=live.observing, recording=live.recording,
                  list_devices_fn=inputs, frame=frame, metrics_fn=lambda: metrics,
                  capture_status=live.capture_status)
    app = webui.Flask("test")
    with patch.object(webui, "Flask", return_value=app), patch("socket.socket"), patch("threading.Thread"):
        webui.start_webui(shared)
    client = app.test_client()
    assert client.head("/setup").headers["X-HoyoVoice-Setup"] == "1"
    assert b"Test and save output" in client.get("/setup").data
    enqueue = live.commands.put

    def dispatch(command):
        enqueue(command)
        live.handle_commands(speech, [])

    def save(changes, previous=None):
        if previous is None:
            previous = {k: live.DEVICES[k] for k in changes}
        with patch.object(live.commands, "put", dispatch):
            return client.post("/api/setup/devices", json=dict(changes=changes, previous=previous))

    def status():
        return client.get("/api/setup/status").get_json()

    start = live.DEVICES.copy()
    before = live.VOICES_PATH.read_bytes()
    assert not status()["video"] and not status()["audio"]
    frame.write_bytes(b"data")
    live.capture_status["since"] = time.time() + 1
    metrics["vad"] = "12ch"
    assert not status()["video"] and not status()["audio"]
    live.capture_status["since"] -= 5
    assert status()["video"] and status()["audio"]
    assert not inputs.called  # status polls must not walk the device list
    pair = dict(video="USB card", audio="Card sound")
    output = dict(output="Headset")
    for bad in ({}, {"video": "USB card"}, {**pair, **output}, {"output": None}):
        assert save(bad).status_code == 400
    assert save({"output": "set by another machine"}).status_code == 409
    assert save(pair, dict(video="old", audio="old")).status_code == 409
    assert save(dict(pair, audio="")).status_code == 409
    for flag in (live.observing, live.recording):
        flag["on"] = True
        assert save(pair).status_code == save(output).status_code == 409
        flag["on"] = False
    live.device_request["want"] = pair
    assert save(output).status_code == 409
    live.device_request["want"] = None
    assert not outputs
    with patch.object(live, "save_voices", side_effect=OSError):
        assert save(pair).status_code == 500
        assert save(output).status_code == 500
    with patch.object(speech, "play", side_effect=OSError):
        assert save(output).status_code == 409
    speech.player.output_fallback = True
    assert "system default" in save(output).get_json()["error"]
    speech.player.output_fallback = False
    assert live.DEVICES == start and live.VOICES_PATH.read_bytes() == before
    assert not live.device_request.get("restart")
    assert speech.player.devices is live.DEVICES
    assert save(output).status_code == 200
    assert outputs[-1] == "Headset" and live.DEVICES == dict(start, **output)
    assert not live.device_request.get("restart")
    assert save(pair).status_code == 200
    assert live.device_request.pop("restart") is True
    assert live.DEVICES == dict(pair, **output)
    stored = json.loads(live.VOICES_PATH.read_text(encoding="utf-8"))
    assert all(stored["settings"][key + "_device"] == val for key, val in live.DEVICES.items())
    assert save(pair).status_code == 200  # reconnect an unchanged pair
    assert live.device_request.pop("restart") is True
    inputs.side_effect = OSError
    assert save(output).status_code == 503
    assert save(dict(output="")).status_code == 200
    assert outputs[-1] == "" and live.DEVICES == dict(pair, output="")
    assert not live.observing["on"] and not live.last_story
    with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
        assert save(pair).status_code == 409


def check_launcher(root):
    import hoyovoice as launcher
    config = root / "voices.json"
    for bind, expected in (("0.0.0.0", launcher.DEFAULT_BIND), ("localhost", launcher.DEFAULT_BIND),
                           ("192.0.2.10", "192.0.2.10")):
        config.write_text(json.dumps(dict(settings=dict(dashboard_bind=bind))), encoding="utf-8")
        assert launcher.dashboard_host() == expected
    with patch.object(launcher.http.client, "HTTPConnection") as conn:
        response = conn.return_value.getresponse.return_value
        response.status = 200
        response.getheader.return_value = None
        assert not launcher.setup_ready("localhost")
        response.getheader.return_value = "1"
        assert launcher.setup_ready("localhost")
        conn.return_value.request.assert_called_with("HEAD", "/setup")
    with patch.object(launcher, "start") as start, patch.object(launcher, "setup_ready") as ready, \
            patch.object(launcher.webbrowser, "open") as browser, patch("time.sleep"):
        ready.side_effect = [False, True]
        start.return_value.poll.return_value = None
        launcher.guide()
        browser.assert_called_once_with(launcher.dashboard_url("192.0.2.10") + "setup")
        browser.reset_mock()
        start.return_value.poll.return_value = 1
        try:
            launcher.guide()
        except SystemExit as exc:
            assert "stopped" in str(exc)
        else:
            raise AssertionError("Reader stopped but the guide claimed success")
        browser.assert_not_called()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOYOVOICE_STATE_DIR=tmp):
        check_reader(Path(tmp))
        check_launcher(Path(tmp))
    print("ok    first session, output fallback, stale selections, recording and launch checks")
