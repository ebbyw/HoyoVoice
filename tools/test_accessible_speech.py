"""Optional speaker names, numbered prompts, echo suppression and prompt exit."""
import sys
import threading
from collections import deque
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live  # noqa: E402
from profiles import get_profile  # noqa: E402


def test_synthesis_only():
    with patch.object(live, "accessibility_on", {"speaker_names"}.__contains__):
        announce = live.dialogue_synthesis_text
        assert announce("Mira", "Welcome.") == "Mira. Welcome."
        assert announce("Mira", "Take a seat.", extension=True) == "Take a seat."
        assert announce(None, "Night fell.") == "Night fell."
        assert live.choice_synthesis_text(["Yes", "No"]) == "Yes … No"
    with patch.object(live, "accessibility_on", {"number_choices"}.__contains__):
        assert live.dialogue_synthesis_text("Mira", "Welcome.") == "Welcome."
        assert live.choice_synthesis_text(["Yes"]) == "One choice. Option 1, Yes"
        assert live.choice_synthesis_text(["Yes", "No"]) == (
            "2 choices. Option 1, Yes … Option 2, No")
        assert live.choice_features(["Yes", "No"]) == ("number_choices",)
        assert live.choice_features(["Yes", "No", "Maybe"]) == ("number_choices",)
        # A numbered reply is tied to the screen the way a list is.
        assert live.choice_watched(["Yes", "No"])


def test_long_menu():
    choices = ["Collect the reward", "Visit a friend", "Find the key",
               "Go fishing", "Read a book", "Go to town", "Leave"]
    profile = get_profile("genshin")
    rows = [dict(text=text, x=.688, y=.59 - .05 * i, w=.132, h=.026, confidence=1.)
            for i, text in enumerate(choices)]
    # Without a speaker, these might just be map destinations.
    assert profile.classify(rows)["choices"] == []
    rows += [dict(text="Paimon", x=.469, y=.212, w=.061, h=.029, confidence=1.),
             dict(text="Can I help you?", x=.43, y=.167, w=.14, h=.034, confidence=1.)]
    assert profile.classify(rows)["choices"] == choices
    # A list is read with every option off. It has to be on screen when
    # it is read, where a one- or two-option reply may trail the screen.
    with patch.object(live, "accessibility_on", lambda key: False):
        assert not live.choice_features(choices)
        assert live.choice_watched(choices) and live.choice_watched(choices[:3])
        assert not live.choice_watched(choices[:2])
        assert live.choice_synthesis_text(choices) == " … ".join(choices)
    with patch.object(live, "accessibility_on", lambda key: True):
        rendered = live.choice_synthesis_text(choices)
        assert rendered.startswith("7 choices. Option 1, Collect the reward")
        assert rendered.endswith("Option 7, Leave")
        recent = deque(maxlen=live.DEDUP_WINDOW)
        live.remember_line(recent, "Mira", "howcanihelp")
        recent = live.remember_options(recent, "Traveler", choices)
        assert live.window_verdict("howcanihelp", "Mira", recent) == (True, None)
        for option in choices:
            assert live.window_verdict(live.normalize_text(option), "Traveler",
                                       recent) == (True, None)


def test_playback_exit():
    speech = live.Speech.__new__(live.Speech)
    speech._play_lock = threading.RLock()
    speech.player = Mock(playing=True)
    speech.sf = Mock()
    speech.trim = lambda audio: audio
    speech.play([1], prompt="Yes No Maybe")
    speech.player.stop.reset_mock()
    for visible in ("", "Yes No Maybe", ""):
        speech.check_prompt(visible)
        speech.player.stop.assert_not_called()
    speech.check_prompt("")
    speech.player.stop.assert_called_once()
    # A later normal line must survive both prompt exit and disabling extras.
    speech.play([1])
    speech.player.stop.reset_mock()
    speech.check_prompt("")
    speech.check_prompt("")
    speech.stop_disabled_features()
    speech.player.stop.assert_not_called()
    speech.play([1], features=("speaker_names",))
    speech.player.stop.reset_mock()
    with patch.object(live, "accessibility_on", lambda key: False):
        speech.stop_disabled_features()
    speech.player.stop.assert_called_once()


if __name__ == "__main__":
    test_synthesis_only()
    test_long_menu()
    test_playback_exit()
    print("accessible speech checks passed")
