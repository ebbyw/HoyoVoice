"""Exercise the dashboard and live command handler without starting capture."""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    with tempfile.TemporaryDirectory() as state:
        os.environ["HOYOVOICE_STATE_DIR"] = state
        import live
        import webui

        assert live.VOICES_PATH.parent == Path(state)
        voices = live.VOICES
        voices.update(characters={"姫子": {"voice": "cu_test", "auto": True, "speed": 0.9},
                                  "March": {"voice": "af_heart"}},
                      always_read=["姫子"], always_voiced=["Unassigned"],
                      custom_voices={"cu_test": "private/path"})
        app = webui.Flask("test")
        with patch.object(webui, "Flask", return_value=app), patch("socket.socket"), \
                patch("threading.Thread"):
            webui.start_webui({"voices": voices, "commands": live.commands})
        client = app.test_client()
        download = client.get("/api/cast/export")
        assert "attachment" in download.headers["Content-Disposition"]
        data = download.get_json()
        assert not data.keys() & {"settings", "custom_voices", "notes"}
        assert b"private/path" not in download.data

        enqueue = live.commands.put

        def dispatch(command):
            enqueue(command)
            live.handle_commands(None, [])

        def upload(payload, mode="merge"):
            with patch.object(live.commands, "put", dispatch):
                return client.post("/api/cast/import?mode=" + mode, json=payload)

        voices.update(characters={"Local": {"voice": "af_bella"}, "姫子": {"voice": "af_sky"}},
                      always_voiced=["Local", "姫子"], always_read=["March"])
        voices["defaults"]["male"] = "am_adam"
        settings = voices["settings"].copy()
        before = live.VOICES_PATH.read_bytes()
        preview = upload(data)
        assert preview.status_code == 409
        assert live.VOICES_PATH.read_bytes() == before and "Unassigned" not in voices["always_voiced"]
        rows = preview.get_json()["conflicts"]
        assert {row[1] for row in rows} == {"male", "March", "姫子"}
        review = {"token": preview.get_json()["token"], "choices": []}
        payload = {"cast": data, "review": review}
        assert upload(payload).status_code == 409
        review["choices"] = ["file" if row[1] == "March" else "local" for row in rows]
        voices["characters"]["姫子"]["voice"] = "af_bella"
        assert upload(payload).status_code == 409
        assert live.VOICES_PATH.read_bytes() == before
        voices["characters"]["姫子"]["voice"] = "af_sky"
        assert upload(payload).get_json()["count"] == 3
        assert voices["characters"]["姫子"] == {"voice": "af_sky"}
        assert voices["defaults"]["male"] == "am_adam"
        assert voices["always_voiced"] == ["Local", "姫子", "Unassigned"]
        assert voices["always_read"] == []
        preview = upload(data, "replace").get_json()
        review.update(token=preview["token"], choices=["file"] * len(preview["conflicts"]))
        assert upload(payload, "replace").status_code == 200
        assert upload(data).status_code == 200
        assert voices["always_voiced"] == ["Unassigned"]
        assert voices["always_read"] == ["姫子"]
        assert live.lexicon_stale["flag"]
        assert upload(data, "replace").status_code == 200
        assert client.get("/api/cast/export").get_json() == data
        saved = live.VOICES_PATH.read_bytes()
        assert json.loads(saved) == voices and voices["settings"] == settings
        assert voices["custom_voices"] == {"cu_test": "private/path"}

        for bad in [dict(settings={}), dict(always_read=["Unassigned"]),
                    dict(characters={"X": {"voice": "af_sky", "speed": True}}),
                    dict(characters={**data["characters"], "X": {"voice": "cu_missing"}})]:
            assert upload({**data, **bad}, "replace").status_code == 400
        with patch("os.replace", side_effect=OSError("disk full")):
            assert upload({**data, "characters": {}, "always_read": []}, "replace").status_code == 500
        assert live.VOICES_PATH.read_bytes() == saved and voices == json.loads(saved)
        print("ok    cast download, merge, replace, validation and failed save")


if __name__ == "__main__":
    main()
