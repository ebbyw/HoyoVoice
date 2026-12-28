"""Give the browser check real markup and a populated, fictional dashboard."""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

with tempfile.TemporaryDirectory() as state:
    os.environ["HOYOVOICE_STATE_DIR"] = state
    os.environ["HOYOVOICE_BACKEND"] = "replay"
    import live
    import webui
    root = Path(state)
    live.VOICES["characters"] = {"Mira": {"voice": "af_bella"}, "Finn": {"voice": "am_michael"}}
    live.VOICES["settings"]["accessibility"] = {}
    (root / "rec_20260202_120000.mp4").write_bytes(b"demo")
    event = dict(id=1, t="12:00", speaker="Mira", text="The ferry is here.", voice="af_bella",
                 cls="spoken", action="spoken", shot=True, can_replay=True)
    shared = dict(events=[event], voices=live.VOICES, unknown=set(), observing={"on": False},
                  voice_import={}, metrics_fn=live.metrics, game=live.game, recording=live.recording,
                  devices=live.DEVICES, rec_dir={"path": root}, commands=live.commands,
                  list_devices_fn=lambda: (["Demo card"], ["Demo audio"], ["Headphones"]))
    app = webui.Flask("check")
    with patch.object(webui, "Flask", return_value=app), patch("socket.socket"), patch("threading.Thread"):
        webui.start_webui(shared)
    client = app.test_client()
    data = {}
    for url in ("/", "/accessibility", "/api/state", "/api/devices", "/setup", "/api/setup/status"):
        response = client.get(url)
        assert response.status_code == 200, url
        data[url] = response.get_json() if response.is_json else response.get_data(as_text=True)
    data["/api/state"]["rec_dir"] = "Videos"
    from build_preview import standalone
    data["/preview/"] = standalone()
    print(json.dumps(data))
