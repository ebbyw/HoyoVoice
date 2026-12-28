"""Build The Last Ferry from fictional screen text in a disposable reader.

--render needs a normal local Kokoro installation and ffmpeg. The checked-in
output plays from disk. --standalone bundles it into one shareable HTML file
with just the standard library. --bundle adds a plain text introduction
and project notices to a ZIP. None of these commands starts capture or the server.
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / "preview"


def build_story(live, render=None):
    from profiles import get_profile, preview
    from screen_reader import chunks
    from screen_text import ordered_text
    from hud_reader import announcement

    profile = get_profile("genshin")
    narrator = live.VOICES["defaults"]["narrator"]
    prefs = live.VOICES["settings"]["accessibility"] = {"enabled": True}
    clips, scenes = {}, []

    def clip(key, text, voice=narrator, *, screen=False):
        if not text or key in clips:
            raise ValueError(f"Missing or duplicate clip: {key}")
        clips[key] = dict(text=text, voice=voice)
        if render:
            render(key, text, voice, screen)
        return key

    def scene(key, title, blocks, parts, *, story=False):
        text = " ".join(chunks(ordered_text(blocks)))
        scenes.append(dict(title=title, parts=parts, story=story,
                           screen=clip(key + "-screen", text, screen=True)))

    def line(key, blocks, voice, *, choices=False):
        result = profile.classify(blocks)
        flag = "number_choices" if choices else "speaker_names"

        def take(enabled):
            prefs[flag] = enabled
            text = (live.choice_synthesis_text(result["choices"]) if choices else
                    live.dialogue_synthesis_text(result["speaker"], result["dialogue"]))
            return clip(key if enabled else key + "-plain", text, voice)

        scene(key, "Dialogue choices" if choices else "Dialogue", blocks,
              [dict(feature=flag, clip=take(True), plain=take(False))], story=True)

    def cue(key, title, blocks, features):
        parts = [dict(feature=feature, clip=clip(name, announcement(feature, text)))
                 for name, feature, text in features]
        scene(key, title, blocks, parts)

    def goal(key, text):
        blocks = preview.objective(text)
        cue(key, "Quest objective", blocks,
            [(key, "tracked_objectives", profile.tracked_objective(blocks))])

    def action(key, text):
        blocks = preview.prompt(text)
        cue(key, "Interaction prompt", blocks,
            [(key, "interaction_prompts", profile.interaction_prompt(blocks))])

    clip("test", "This is the narrator. Can you hear me clearly?")
    opening = ("Mira", "The fog is rolling in. Can you light the beacon before the last ferry arrives?")
    line("mira", preview.dialogue(*opening), "af_bella")
    options = ["Where is the key?", "I'll climb the tower.", "Is there another way?"]
    line("choices", preview.dialogue(*opening, options), "af_heart", choices=True)
    goal("find", "Find the brass key")
    action("chest", "Open the chest")
    card = preview.inventory()
    name, body = profile.inventory_detail(card)
    cue("key", "Inventory", card, [("key", "highlighted_items", name),
                                   ("description", "item_descriptions", body)])
    goal("light", "Light the beacon")
    action("beacon", "Light the beacon")
    line("finn", preview.dialogue("Finn", "We saw your light all the way across the bay. Everyone's home."),
         "am_michael")
    return dict(clips=clips, scenes=scenes)


def render_clips(live, folder):
    import numpy as np
    speech = live.Speech()

    def render(key, text, voice, screen):
        audio = speech.screen_audio(text) if screen else speech.synth(text, voice)[0]
        if audio is None or not np.isfinite(audio).all() or np.max(np.abs(audio)) <= live.SILENCE:
            raise ValueError(f"Invalid speech for {key}")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", "24000", "-ac", "1",
                        "-i", "pipe:0", "-map_metadata", "-1", "-c:a", "libmp3lame",
                        "-b:a", "64k", str(folder / (key + ".mp3"))],
                       input=audio.astype("<f4").tobytes(), check=True)
    return render


def write_story(render):
    with tempfile.TemporaryDirectory(prefix="hv_preview_") as folder:
        os.environ.update(HOYOVOICE_STATE_DIR=folder, HOYOVOICE_DIALOGUE="kokoro")
        sys.path.insert(0, str(ROOT))
        import live
        tmp = Path(folder)
        if live.STATE != tmp or (render and os.environ.get("HOYOVOICE_BACKEND") == "replay"):
            raise RuntimeError("Run the builder separately, with a local speech engine.")
        story = build_story(live, render_clips(live, tmp) if render else None)
        source = "const story = " + json.dumps(story, ensure_ascii=False, indent=2) + ";\n"
        script = PREVIEW / "story.js"
        if render:
            (PREVIEW / "speech").mkdir(exist_ok=True)
            for audio in tmp.glob("*.mp3"):
                (PREVIEW / "speech" / audio.name).write_bytes(audio.read_bytes())
            script.write_text(source, encoding="utf-8")
        elif script.read_text(encoding="utf-8") != source:
            raise SystemExit("Preview text changed. Review the scenes and rebuild with --render.")
        return story


def clip_names():
    script = (PREVIEW / "story.js").read_text(encoding="utf-8")
    return json.loads(script.removeprefix("const story = ").strip().removesuffix(";"))["clips"].keys()


def standalone():
    def read(name):
        return (PREVIEW / name).read_text(encoding="utf-8")

    html = read("index.html").replace('<link rel="stylesheet" href="style.css">',
                                      '<style>' + read("style.css") + '</style>')
    audio = {}
    for key in clip_names():
        data = (PREVIEW / "speech" / (key + ".mp3")).read_bytes()
        audio[key] = "data:audio/mpeg;base64," + base64.b64encode(data).decode("ascii")
    html = html.replace('<script src="story.js"></script>',
                        '<script>' + read("story.js") + 'const recordings = ' + json.dumps(audio) + ';</script>')
    return html.replace('<script src="preview.js"></script>', '<script>' + read("preview.js") + '</script>')


def bundle(path):
    # Keep the tester download independent of any installed reader or checkout.
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("HoyoVoice-Accessibility-Preview.html", standalone())
        for source in (PREVIEW / "Start Here.txt", ROOT / "LICENSE", ROOT / "NOTICE"):
            name = source.name if source.suffix else source.name + ".txt"
            archive.writestr(name, source.read_text(encoding="utf-8").replace("\n", "\r\n"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--standalone", type=Path, metavar="FILE")
    action.add_argument("--bundle", type=Path, metavar="ZIP")
    action.add_argument("--render", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.standalone:
        args.standalone.write_text(standalone(), encoding="utf-8")
    elif args.bundle:
        bundle(args.bundle)
    else:
        write_story(args.render)
