"""A shared dashboard may browse captures, never a general-purpose folder."""
import queue
import tempfile
from pathlib import Path
from unittest.mock import patch

import webui


def client_for(shared):
    app = webui.Flask("test")
    with patch.object(webui, "Flask", return_value=app), patch("socket.socket"), \
            patch("threading.Thread"):
        webui.start_webui(shared)
    return app.test_client()


def test_access():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        cmd = queue.Queue()
        take = "rec_20260202_120000"
        raw, part = take + "_raw.mkv", take + "_raw.p2.mkv"
        recording = {"on": True, "raw": str(folder / raw),
                     "parts": [{"file": str(folder / part)}]}
        shared = dict(voices={}, commands=cmd, frame_dir=folder, shots_dir=folder,
                      observing={"on": False}, rec_dir={"path": folder},
                      recording=recording)
        client = client_for(shared)
        ready = ["shot_20260202_110000_2.jpg", "rec_20260202_103000.mp4"]
        other = ["notes.txt", "video.mp4", "holiday.mkv", "live_frame.jpg",
                 "shot_20260202_110000_2.json", "124.jpg", "124.json"]
        for name in ready + other + [raw, part]:
            (folder / name).write_bytes(b"data")
        link = "rec_20260202_103001.mp4"
        try:
            (folder / link).symlink_to(folder / "notes.txt")
        except OSError:  # Windows may reserve symlinks for administrators.
            pass
        assert [r["name"] for r in webui._recordings(shared)] == ready
        for name in other + [raw, part, link]:
            assert client.get("/recordings/" + name).status_code == 404
        assert client.get("/shots/notes.txt").status_code == 404
        for name in ("124.jpg", "124.json"):
            with client.get("/shots/" + name) as res:
                assert res.data == b"data"
                assert res.headers["Cache-Control"] == "no-store"
        assert client.get("/live.jpg").status_code == 404
        shared["observing"]["on"] = True
        with client.get("/live.jpg") as res:
            assert res.data == b"data"
        recording.update(on=False, finalizing=True)
        assert client.get("/recordings/" + part).status_code == 404
        recording["finalizing"] = False
        for name in ready + [raw, part]:
            with client.get("/recordings/" + name) as res:
                assert res.data == b"data"
                assert "attachment" in res.headers["Content-Disposition"]
        assert len(webui._recordings(shared)) == 4

        path = "/api/recdir"
        data = {"dir": str(folder)}
        assert client.post(path, json=data, environ_base={
            "REMOTE_ADDR": "192.0.2.1"}).status_code == 403
        assert client.post(path, json=data, headers={
            "Origin": "https://example.org"}).status_code == 403
        assert client.post("/api/screenshot", headers={
            "Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.get("/", base_url="http://example.org").status_code == 400
        assert client.post(path, json={"dir": None}).status_code == 400
        assert cmd.empty()
        assert client.post(path, json=data, headers={
            "Origin": "http://localhost"}).status_code == 200
        assert cmd.get_nowait() == ("recdir", str(folder))
        # Explicit LAN use must keep working on the selected host name.
        shared["voices"]["settings"] = {"dashboard_bind": "0.0.0.0"}
        remote = client_for(shared)
        assert remote.post("/api/screenshot", base_url="http://reader:8470",
                           headers={"Origin": "http://reader:8470"},
                           environ_base={"REMOTE_ADDR": "192.0.2.1"}).status_code == 200
        assert cmd.get_nowait() == ("screenshot",)


if __name__ == "__main__":
    test_access()
    print("ok    private dashboard files, preview and folder changes")
