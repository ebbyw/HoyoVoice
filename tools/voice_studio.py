"""Dashboard routes for non-destructive auditions and saved designs."""
import threading
from collections import Counter
from concurrent.futures import Future, TimeoutError
from pathlib import Path

from flask import Response, jsonify, request, send_from_directory

import voice_design as design

STUDIO = Path(__file__).with_name("studio")


def register(app, shared, catalog):
    # One model. Don't let several tabs queue minutes of auditions ahead
    # of the next real line, or save twice on a double-click.
    busy = threading.Lock()

    @app.get("/voices")
    def studio_page():
        return send_from_directory(STUDIO, "index.html")

    @app.get("/studio/<name>")
    def studio_asset(name):
        return send_from_directory(STUDIO, name)

    @app.get("/api/studio")
    def library():
        config = shared["voices"]
        packs = dict(config.get("custom_voices", {}))
        counts = Counter(c.get("voice") for c in list(config["characters"].values()))
        recent = [{"id": e["id"], "speaker": e.get("speaker") or "Narrator",
                   "text": e["text"]} for e in reversed(list(shared.get("events", [])))
                  if e.get("can_replay") and e.get("text")][:12]
        return jsonify(voices=catalog(), controls=design.CONTROLS, recent=recent,
                       effects=design.EFFECTS, voice_import=dict(shared["voice_import"]),
                       installed={v: {"source": p.get("source", ""),
                                      "pool": p.get("pool", "manual"),
                                      "design": p.get("design"), "parts": p.get("parts"),
                                      "uses": counts[v]}
                                  for v, p in packs.items()})

    @app.post("/api/studio/<action>")
    def studio_action(action):
        if action not in ("preview", "save", "pool"):
            return jsonify(error="Unknown action"), 404
        if not busy.acquire(blocking=False):
            return jsonify(error="Studio busy. Try again in a moment."), 409
        try:
            if request.content_length and request.content_length > 16384:
                return jsonify(error="Voice design too large"), 413
            d = request.get_json(silent=True)
            if not isinstance(d, dict):
                raise ValueError("Expected a voice design")
            if action != "pool":
                parts = design.sources(d.get("parts"), catalog())
                controls = design.settings(d.get("design"))
            if action == "preview":
                text = d.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > 240:
                    raise ValueError("Enter a line of 1–240 characters")
                wav = shared["preview_voice"](text.strip(), parts, controls)
                return Response(wav, mimetype="audio/wav",
                                headers={"Cache-Control": "no-store"})

            pool = d.get("pool", "manual")
            if pool not in design.POOLS:
                raise ValueError("Choose a valid auto-cast pool")
            if action == "pool":
                voice = d.get("voice")
                if (not isinstance(voice, str)
                        or voice not in shared["voices"].get("custom_voices", {})):
                    raise ValueError("Choose an installed voice")
                data = (voice, pool)
            else:
                name = d.get("name")
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48:
                    raise ValueError("Name your voice using 1–48 characters")
                data = (name.strip(), parts, controls, pool)

            result = Future()
            shared["commands"].put(("studio", action, data, result))
            try:
                return jsonify(voice=result.result(timeout=60))
            except TimeoutError:
                if result.cancel():
                    return jsonify(error="Dashboard unavailable. No changes saved."), 503
                return jsonify(error="Check the library before retrying this change."), 504
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except Exception:
            app.logger.exception("Voice studio %s failed", action)
            return jsonify(error="Studio request failed. See the HoyoVoice log."), 500
        finally:
            busy.release()
