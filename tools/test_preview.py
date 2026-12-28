"""The portable story must match the live reader and require no live state."""
import os
import queue
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

import build_preview
import webui


def test_preview():
    folder = build_preview.PREVIEW
    with tempfile.TemporaryDirectory() as tmp:
        # The builder imports live, which seeds a voices file on import.
        # Even a developer running --check alongside a game needs isolation.
        subprocess.run([sys.executable, str(Path(build_preview.__file__)), "--check"],
                       env=dict(os.environ, HOYOVOICE_STATE_DIR=tmp, HOYOVOICE_BACKEND="replay"),
                       check=True)
        assert not list(Path(tmp).iterdir())

    import json
    story = json.loads((folder / "story.js").read_text(encoding="utf-8")
                       .removeprefix("const story = ").strip().removesuffix(";"))
    clips = story["clips"]
    assert clips["choices"]["text"].startswith("3 choices. Option 1, ")
    assert "Option 3" in clips["choices"]["text"]
    assert "Option" not in clips["choices-plain"]["text"]
    assert clips["description"]["text"].endswith("It fits the lantern room.")
    assert clips["chest"]["text"].startswith("Interaction. ")
    assert clips["light"]["text"].startswith("Quest. ")
    assert clips["find"]["text"] != clips["light"]["text"]
    assert {p.stem for p in (folder / "speech").glob("*.mp3")} == set(clips)
    for name in clips:
        audio, rate = sf.read(folder / "speech" / (name + ".mp3"))
        assert rate == 24000 and audio.ndim == 1 and len(audio) > rate / 2, name
        assert np.isfinite(audio).all() and np.max(np.abs(audio)) > .01, name
    html = build_preview.standalone()
    assert html.count("data:audio/mpeg;base64,") == len(clips)
    assert '<script src=' not in html and '<link rel="stylesheet"' not in html
    for scene in story["scenes"]:
        assert scene["screen"] in clips
        for part in scene["parts"]:
            assert f'id="{part["feature"]}"' in html
            assert part["clip"] in clips and part.get("plain", "test") in clips
    assert all(term not in html for term in ("/api/", "getUserMedia", "getDisplayMedia", "fetch("))


def test_routes():
    shared = dict(voices={}, commands=queue.Queue())
    app = webui.Flask("test")
    with patch.object(webui, "Flask", return_value=app), patch("socket.socket"), patch("threading.Thread"):
        webui.start_webui(shared)
    client = app.test_client()
    for asset in ("", "story.js", "preview.js", "style.css", "speech/mira-plain.mp3"):
        with client.get("/preview/" + asset) as response:
            assert response.status_code == 200 and response.data
    for asset in ("../voices.json", "speech/../voices.json", "build_preview.py", "unrelated.html"):
        assert client.get("/preview/" + asset).status_code == 404
    assert not shared["voices"] and shared["commands"].empty()


if __name__ == "__main__":
    test_preview()
    test_routes()
    print("ok    offline accessibility preview speech, script, fixtures and isolation")
