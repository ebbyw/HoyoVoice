"""Furbo Intelligence Network, rec_20261231_115049. Invented text at
Vision and RapidOCR positions, including the clipped reply at 22s."""
from unittest.mock import patch

import numpy as np

from test_cast_playback import block, live, reader, run_frames
from profiles import get_profile

HSR = get_profile("hsr")
TITLE = block("[Post] A storm at the harbor", .205, .680, .327)
AUTHOR = block("Local Correspondent", .234, .633)
BACK = block("Back ", .780, .151, .031)
FRAME = [TITLE, AUTHOR, BACK]
BODY = block("The boats have returned.", .568, .576, .221)
REPLY = block("Are they safe?", .594, .563)
NESTED = block("All accounted for!", .610, .381)


HANDLE = block("Dockhand", .594, .594, h=.021, conf=.50)
OP = block(AUTHOR["text"], .610, .411, h=.021)


def pixels(frame, labels):
    gray = np.full((540, 960), 220, dtype=np.uint8)
    for b in frame:
        x, y = b["x"], b["y"]
        gray[round((1-y-b["h"])*540):round((1-y)*540),
             round(x*960):round((x+b["w"])*960)] = 160 if b in labels else 90
    return gray


def test_sheet():
    page = FRAME + [block("Read", .184, .715), block("City", .423, .631),
                    block("#Weather #News", .568, .659),
                    block("21202 C", .701, .294), block("9 Comment(s)", .568, .250),
                    block("Photo caption", .30, .43), BODY]
    assert HSR.classify_post(page, None) == [
        (AUTHOR["text"], TITLE["text"] + "."), (AUTHOR["text"], BODY["text"])]
    assert HSR.fingerprint(page)
    assert HSR.classify_quickread(page) is None
    assert get_profile("genshin").classify_post(page, None) is None
    for missing in FRAME:
        assert HSR.classify_post([b for b in page if b != missing], None) is None
    top = block("A complete top row.", .568, .676, .213, .023)
    assert HSR.classify_post(FRAME + [top], None)[1][1] == top["text"]
    replies = FRAME + [NESTED, REPLY, block("9 Comments)", .568, .626),
                       HANDLE, OP,
                       block("clippcd", .594, .248, .160, .019, .81)]
    assert HSR.classify_post(replies, pixels(replies, [HANDLE, OP])) == [
        (AUTHOR["text"], TITLE["text"] + "."), ("Dockhand", REPLY["text"]),
        (AUTHOR["text"], NESTED["text"])]


def test_author_reply():
    # RapidOCR confuses capital I with lowercase l in the reply font.
    byline = dict(AUTHOR, text="Am I a Sailor")
    reply = dict(OP, text="Am la Sailor")
    page = [TITLE, BACK, byline, reply, NESTED]
    assert HSR.classify_post(page, pixels(page, [reply]))[-1] == (
        byline["text"], NESTED["text"])


def test_scroll_and_replace():
    first = FRAME + [BODY]
    next_post = [block("[Intel] The market opens", .203, .674, .327),
                 AUTHOR, BACK, BODY]

    def frames():
        replies = FRAME + [HANDLE, REPLY, OP, NESTED]
        for page in (first, first + [HANDLE, REPLY], replies, first):
            for _ in range(12):
                yield page, True, pixels(page, [HANDLE, OP])
        speech.playing = speech.qr_playing = True
        yield next_post, True, pixels(next_post, [])
        speech.stop.assert_not_called()
        yield next_post, True, pixels(next_post, [])
        speech.stop.assert_called_once()
        speech.playing = speech.qr_playing = False
        for _ in range(12):
            yield next_post, True, pixels(next_post, [])

    with reader("hsr", frames()) as speech:
        run_frames()
        cast = live.VOICES["characters"]
        assert set(cast) == {AUTHOR["text"], "Dockhand"}
        assert cast[AUTHOR["text"]]["voice"] != cast["Dockhand"]["voice"]
        assert [c.args[0] for c in speech.try_synth.call_args_list] == [
            AUTHOR["text"], AUTHOR["text"], "Dockhand", AUTHOR["text"],
            AUTHOR["text"], AUTHOR["text"]]
        assert [c.args[0] for c in speech.play.call_args_list] == [
            TITLE["text"] + ".", BODY["text"], REPLY["text"], NESTED["text"],
            next_post[0]["text"] + ".", BODY["text"]]


def test_handles():
    # Similar handles, a wrapped label, a numeric handle, and two
    # people posting the same words all occur in this style of thread.
    labels = [HANDLE, block("Dockhand2", .594, .51),
              block(") The Lighthouse Keeper From", .610, .43, h=.019),
              block("Outer Harbor", .610, .405, h=.019),
              block("1a2b3c4d5", .594, .33)]
    shared = "We made it back!"
    reply = block(shared, .594, .563)
    page = FRAME + labels + [reply, dict(reply, y=.48),
                             dict(NESTED, y=.37), dict(reply, y=.30)]
    gray = pixels(page, labels)
    with reader("hsr", [(page, True, gray)] * 32) as speech:
        live.VOICES["characters"]["Dockhand"] = {"voice": "af_heart"}
        run_frames()
        assert [(c.args[0], c.args[1]) for c in speech.try_synth.call_args_list] == [
            (AUTHOR["text"], TITLE["text"] + "."),
            ("Dockhand", shared), ("Dockhand2", shared),
            ("The Lighthouse Keeper From Outer Harbor", NESTED["text"]),
            ("1a2b3c4d5", shared)]
        assert live.VOICES["characters"]["Dockhand"]["voice"] == "af_heart"


def test_continuation_and_voice_reuse():
    title = ("Author", "Field notes")
    previous = [title, ("Night Watch", "We saw the lights")]
    scrolled = [title, (None, "across the bay."), ("NightWatch", "Again!")]
    known = {}
    assert live.post_continuation(scrolled, previous, known) == [
        title, ("Night Watch", "across the bay."), ("Night Watch", "Again!")]
    # The clipped last line briefly disappears before the scroll settles.
    later = [title, ("Other user", "Another message.")]
    live.post_continuation(later, scrolled, known)
    again = [title, (None, "across the bay.")]
    assert live.post_continuation(again, later, known)[1][0] == "Night Watch"
    other = [("Other", "New notes"), (None, "across the bay.")]
    assert live.post_continuation(other, previous, known)[1][0] is None

    page = FRAME + [BODY, HANDLE, REPLY]
    gray = pixels(page, [HANDLE])
    with reader("hsr", [(page, True, gray)] * 16), patch.object(
            live, "VOICE_POOLS", {"male": ["am_michael", "am_liam"]}):
        cast = live.VOICES["characters"]
        cast[AUTHOR["text"]] = {"voice": "am_michael"}
        cast["Elsewhere"] = {"voice": "am_liam"}
        run_frames()
        assert cast["Dockhand"]["voice"] == "am_liam"


if __name__ == "__main__":
    test_sheet()
    test_author_reply()
    test_scroll_and_replace()
    test_handles()
    test_continuation_and_voice_reuse()
