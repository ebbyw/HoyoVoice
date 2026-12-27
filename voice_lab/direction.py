"""The director selects acting cues, never a replacement transcript."""
import json
import re

ENGINES = ("kokoro", "qwen", "vox")
KOKORO = ("af_heart", "af_bella", "af_sarah", "af_sky", "am_fenrir", "am_michael", "am_onyx")
QWEN = ("Serena", "Ryan", "Aiden", "Vivian", "Dylan", "Eric", "Ono_Anna", "Sohee", "Uncle_Fu")
# The stable key also names the local, synthetic VoxCPM speaker reference.
CAST = {
    "scout": {
        "name": "Mira · Scout", "kokoro": "af_heart", "qwen": "Serena",
        "timbre": "An adult woman, clear American English, bright and warm, light mid-high voice.",
        "personality": "An optimistic scout. She masks worry with a joke, but drops her guard with friends.",
    },
    "captain": {
        "name": "Rowan · Captain", "kokoro": "am_onyx", "qwen": "Ryan",
        "timbre": "A mature man, deep resonant voice, lightly gravelly, clear American English.",
        "personality": "A protective officer who rarely raises his voice. Holds back strong feelings.",
    },
    "scholar": {
        "name": "Iris · Scholar", "kokoro": "af_sarah", "qwen": "Vivian",
        "timbre": "A mature woman, lower register, precise consonants, velvety American English voice.",
        "personality": "A meticulous scholar with a dry sense of humor. Curious even when frightened.",
    },
    "courier": {
        "name": "Ren · Courier", "kokoro": "am_michael", "qwen": "Aiden",
        "timbre": "A young adult man, light tenor, quick and conversational, American English.",
        "personality": "An impulsive courier who speaks before thinking. His confidence is mostly bravado.",
    },
}
SCENES = [
    {"title": "Reunion", "line": "You came back... I thought I'd never see you again.",
     "context": "After days of searching, a close friend walks through the door, safe."},
    {"title": "Ambush", "line": "Get down! There’s another one on the roof!",
     "context": "An arrow just missed your friend. You have a second to warn them."},
    {"title": "A bad plan", "line": "Oh, brilliant. And which part of your plan involved the fire?",
     "context": "An overconfident companion has just set the camp stove ablaze."},
    {"title": "Trust", "line": "I knew it was you.",
     "context": "Someone just confessed to quietly paying for your brother’s medicine."},
    {"title": "Betrayal", "line": "I knew it was you.",
     "context": "The person who sold out your village has just taken off their mask."},
    {"title": "At the gate", "line": "I'm fine. Just give me a minute.",
     "context": "You lost a close friend today. You don’t want anyone to see you cry."},
]
CUES = {
    "neutral": "Speak naturally and conversationally.",
    "relieved": "Start in disbelief, then let the tension melt into quiet relief.",
    "tender": "Speak softly, with warmth and affection.",
    "joyful": "Bright, delighted, with a smile in the voice.",
    "playful": "Light, teasing and amused, with a quick lift in pitch.",
    "wry": "Dry and sarcastic, with a deliberate pause and understated amusement.",
    "suspicious": "Low and guarded, weighing each word with suspicion.",
    "angry": "Barely contained anger, sharp consonants and clipped phrasing.",
    "urgent": "Call out a warning, fast, clear and forceful.",
    "anxious": "Uneasy, with hesitant starts and a quick, shallow breath.",
    "heartbroken": "Quietly heartbroken, voice wavering, trying to hold back tears.",
    "awed": "Breathless with wonder, slowly taking it all in.",
}
STRENGTHS = {"subtle": "Keep it restrained.", "natural": "", "bold": "Make the emotion unmistakable."}


def _string(data, name, limit, default=""):
    value = data.get(name, default)
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"Invalid {name} (maximum {limit} characters).")
    return value.strip()


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a scene.")
    actor = _string(data, "actor", 20, "scout")
    if actor not in CAST:
        raise ValueError("Unknown cast member.")
    cast = CAST[actor]
    mode = _string(data, "mode", 16, "auto")
    if mode not in ("auto", "manual", "neutral"):
        raise ValueError("Choose a direction mode.")
    line = _string(data, "line", 240)
    if not any(c.isalnum() for c in line):
        raise ValueError("Enter some dialogue to perform.")
    cue = _string(data, "cue", 160)
    if mode == "manual" and (not cue or any(c in cue for c in "()[]\n")):
        raise ValueError("Give a short acting note without brackets.")
    k = _string(data, "kokoro", 24, cast["kokoro"])
    q = _string(data, "qwen", 24, cast["qwen"])
    strength = _string(data, "strength", 16, "natural")
    if k not in KOKORO or q not in QWEN or strength not in STRENGTHS:
        raise ValueError("Unknown speaker or intensity.")
    return dict(actor=actor, line=line, mode=mode, cue=cue, strength=strength,
                context=_string(data, "context", 600),
                personality=_string(data, "personality", 320, cast["personality"]),
                kokoro=k, qwen=q)


def context_cue(scene):
    """Resolve explicit cues first. Leave ambiguous lines to the local model."""
    if re.match(r"^(?:get down|duck|take cover|look out|watch out|run)[!！]", scene["line"], re.I):
        return "urgent", "Immediate warning"
    if not re.search(r"[!?]", scene["line"]):
        # Explicit narrative cues in a quiet scene are stronger than the
        # ambiguous words being spoken. Don't treat a question as a verdict.
        context = scene["context"].lower()
        if re.search(r"\b(betrayed|sold out|double.crossed|exposed as a spy)\b", context):
            return "suspicious", "Betrayal in scene"
        if re.search(r"\b(secretly|quietly|anonymously) (paid|paying|helped|helping|saved|saving)\b", context):
            return "tender", "Quiet kindness in scene"
    return None


def interpret(scene, predict):
    system = ("Choose how to perform a line of dialogue. The situation matters more than "
              "the character's habits. Use neutral if there is no clear emotional cue. "
              "Return just one lowercase word. Choices: " + ", ".join(CUES) + ".")
    # Give a small model concrete examples of *subtext*, including ambiguous replies.
    samples = ("A loved one returns safely | Oh, it's you. -> relieved\n"
               "A friend did something kind | You did this for me? -> tender\n"
               "An ally revealed a secret to the enemy | You did this? -> angry\n"
               "The plan failed spectacularly | Perfect. -> wry\n"
               "The door is about to collapse | Move! -> urgent\n")
    details = json.dumps(scene["personality"], ensure_ascii=False)
    situation = scene["context"] or "Ordinary conversation"
    raw = predict(system, samples + f"Character: {details}\n{situation} | {scene['line']} ->")
    label = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip(" \n\t.\"'`").lower()
    if label not in CUES:
        raise ValueError("Director returned an unknown delivery. Try again or use Manual.")
    return label, "Qwen3 · 1.7B"


def direct(scene, predict):
    mode = scene["mode"]
    if mode == "neutral":
        return dict(label="Neutral", note="", source="No acting instructions")
    if mode == "manual":
        label, note, source = "Manual", scene["cue"], "Your direction"
    else:
        label, source = context_cue(scene) or interpret(scene, predict)
        note = CUES[label]
    return dict(label=label.capitalize(), note=(note + " " + STRENGTHS[scene["strength"]]).strip(),
                source=source)


def example():
    return validate({"line": SCENES[0]["line"], "context": SCENES[0]["context"]})
