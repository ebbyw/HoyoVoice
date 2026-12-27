"""Loopback comparison service. One inference thread keeps Metal work serialized."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import logging
from pathlib import Path
import re
from threading import Lock
from time import perf_counter
from uuid import uuid4

from flask import Flask, abort, jsonify, request, send_file

from . import HOME
from .direction import CAST, ENGINES, KOKORO, QWEN, SCENES, direct, validate
from .engines import MacEngines

LOG = logging.getLogger(__name__)
HISTORY = 12


class Studio:
    def __init__(self, engines, folder):
        self.engines = engines
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice")
        self.active = None
        self.takes = []
        for file in sorted(self.folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            if not re.fullmatch("[0-9a-f]{32}", file.stem):
                continue
            try:
                take = json.loads(file.read_text(encoding="utf-8"))
                if take["id"] == file.stem and take["done"]:
                    self.takes.append(take)
            except (OSError, KeyError, TypeError, ValueError):
                LOG.warning("Could not read take %s", file.name)
        self.prune()

    def prune(self):
        for old in self.takes[HISTORY:]:
            for engine in ENGINES:
                self.path(old["id"], engine).unlink(missing_ok=True)
            (self.folder / (old["id"] + ".json")).unlink(missing_ok=True)
        del self.takes[HISTORY:]

    def path(self, token, key):
        return self.folder / f"{token}-{key}.wav"

    def snapshot(self):
        with self.lock:
            return deepcopy(self.takes)

    def start(self, scene):
        token = uuid4().hex
        take = dict(id=token, scene=scene, status="Directing", done=False,
                    direction=None, results={})
        with self.lock:
            if self.active:
                return None
            self.active = token
            self.takes.insert(0, take)
        self.worker.submit(self.perform, take)
        return token

    def perform(self, take):
        token, scene = take["id"], take["scene"]
        try:
            start = perf_counter()
            try:
                direction = direct(scene, self.engines.predict)
            except Exception:
                LOG.exception("Direction failed")
                direction = dict(label="Neutral", source="Director unavailable · neutral fallback", note="")
            direction["elapsed"] = round(perf_counter() - start, 3)
            with self.lock:
                take["direction"] = direction
            print(f"{token[:8]} direction: {direction['label']} ({direction['elapsed']}s)", flush=True)
            for key in ENGINES:
                with self.lock:
                    take["status"] = key
                try:
                    result = self.engines.render(key, scene, direction, self.path(token, key))
                    print(f"{token[:8]} {key}: {result['seconds']}s audio, "
                          f"{result['render']}s synthesis, {result['setup']}s setup", flush=True)
                except Exception as exc:
                    LOG.exception("Render failed: %s", key)
                    result = {"error": f"{type(exc).__name__}: {exc}"[:240]}
                with self.lock:
                    take["results"][key] = result
        finally:
            with self.lock:
                take.update(done=True, status="done")
                self.active = None
                try:
                    dest = self.folder / f"{token}.json"
                    temp = dest.with_suffix(".tmp")
                    temp.write_text(json.dumps(take, ensure_ascii=False), encoding="utf-8")
                    temp.replace(dest)
                    self.prune()
                except OSError:
                    LOG.exception("Could not save history")


def create_app(studio=None):
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=8192, TRUSTED_HOSTS=["127.0.0.1", "localhost"])
    studio = studio or Studio(MacEngines(), HOME / "takes")

    @app.before_request
    def local_only():
        if request.headers.get("Sec-Fetch-Site") == "cross-site" and request.path != "/":
            abort(403)
        if request.method == "POST":
            if not request.is_json or request.headers.get("Origin", request.host_url[:-1]) != request.host_url[:-1]:
                abort(403)

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
            "object-src 'none'; base-uri 'none'")
        return response

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/studio")
    def config():
        return jsonify(cast=CAST, scenes=SCENES, kokoro=KOKORO, qwen=QWEN, limit=HISTORY)

    @app.get("/api/takes")
    def history():
        return jsonify(studio.snapshot())

    @app.post("/api/takes")
    def create():
        try:
            scene = validate(request.get_json(silent=True))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        token = studio.start(scene)
        if not token:
            return jsonify(error="A comparison is already rendering."), 409
        return jsonify(id=token), 202

    @app.get("/audio/<token>/<key>")
    def wav(token, key):
        if not re.fullmatch("[0-9a-f]{32}", token) or key not in ENGINES:
            abort(404)
        file = studio.path(token, key)
        if not file.is_file():
            abort(404)
        return send_file(file, mimetype="audio/wav", conditional=True,
                         download_name=f"{key}-{token[:8]}.wav")

    return app
