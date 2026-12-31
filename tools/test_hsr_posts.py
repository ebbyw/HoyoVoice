"""Furbo Intelligence Network, rec_20261231_115049. Invented text at
Vision and RapidOCR positions, including the clipped reply at 22s."""
from test_cast_playback import block, reader, run_frames
from profiles import get_profile

HSR = get_profile("hsr")
TITLE = block("[Post] A storm at the harbor", .205, .680, .327)
AUTHOR = block("Local Correspondent", .234, .633)
BACK = block("Back ", .780, .151, .031)
FRAME = [TITLE, AUTHOR, BACK]
BODY = block("The boats have returned.", .568, .576, .221)
REPLY = block("Are they safe?", .594, .563)
NESTED = block("All accounted for!", .610, .381)


def test_sheet():
    page = FRAME + [block("Read", .184, .715), block("City", .423, .631),
                    block("#Weather #News", .568, .659),
                    block("21202 C", .701, .294), block("9 Comment(s)", .568, .250),
                    block("Photo caption", .30, .43), BODY]
    assert HSR.classify_quickread(page) == [TITLE["text"] + ".", BODY["text"]]
    assert HSR.fingerprint(page)
    assert get_profile("genshin").classify_quickread(page) is None
    for missing in FRAME:
        assert HSR.classify_quickread([b for b in page if b != missing]) is None
    top = block("A complete top row.", .568, .676, .213, .023)
    assert HSR.classify_quickread(FRAME + [top])[1] == top["text"]
    replies = FRAME + [NESTED, REPLY, block("9 Comments)", .568, .626),
                       block("Dockhand", .594, .594),
                       block("clippcd", .594, .248, .160, .019, .81)]
    assert HSR.classify_quickread(replies) == [
        TITLE["text"] + ".", "Dockhand", REPLY["text"], NESTED["text"]]


def test_scroll_and_replace():
    first = FRAME + [BODY]
    next_post = [block("[Intel] The market opens", .203, .674, .327),
                 AUTHOR, BACK, BODY]
    def frames():
        for page in (first, first + [REPLY], FRAME + [REPLY, NESTED], first):
            for _ in range(12):
                yield page, True, None
        speech.playing = speech.qr_playing = True
        yield next_post, True, None
        speech.stop.assert_not_called()
        yield next_post, True, None
        speech.stop.assert_called_once()
        speech.playing = speech.qr_playing = False
        for _ in range(12):
            yield next_post, True, None

    with reader("hsr", frames()) as speech:
        run_frames()
        assert [c.args[0] for c in speech.play.call_args_list] == [
            TITLE["text"] + ".", BODY["text"], REPLY["text"], NESTED["text"],
            next_post[0]["text"] + ".", BODY["text"]]


if __name__ == "__main__":
    test_sheet()
    test_scroll_and_replace()
