"""Mechanic slides, rec_20261231_120446. Measured boxes with invented prose."""
from test_cast_playback import block, reader, run_frames
from profiles import get_profile

HSR = get_profile("hsr")
TITLE = "Enemy Mechanic: Shields"
TEXT = "The barrier absorbs the first hit."
VISION = [block(TITLE, .404, .760, .191, .041),
          block(TEXT, .266, .315, .467, .031)]
RAPID = [block(TITLE, .404, .769, .193, .035),
         block("aJI5N", .467, .758, .048, .018, .62),
         block("R1", .539, .368, .003, .005, .82),
         block(TEXT, .266, .319, .467, .029),
         block("UID:000000000", .019, .014, .067, .021)]


def test_layout():
    for frame in (VISION, RAPID):
        assert HSR.classify_quickread(frame) == [TITLE + ".", TEXT]
        assert HSR.fingerprint(frame)
        assert get_profile("genshin").classify_quickread(frame) is None
    head, body = VISION
    for frame in ([head], [body], [head, dict(body, x=.15)],
                  [dict(head, text="Settings"), body],
                  [head, dict(body, y=.24)], [head, body, dict(body, y=.233)]):
        assert HSR.classify_quickread(frame) is None
        assert not HSR.fingerprint(frame)
    split = [head, block("Try again.", .42, .282, .16),
             block("the gate.", .52, .315, .18),
             block("Defend", .30, .317, .20)]
    assert HSR.classify_quickread(split) == [TITLE + ".", "Defend the gate.", "Try again."]


def test_playback():
    second = [dict(VISION[0], text="Battle Tip: Movement"), VISION[1]]
    frames = [(page, True, None) for page in [VISION, RAPID] * 6 + [second] * 12]
    with reader("hsr", frames) as speech:
        run_frames()
        assert [call.args[0] for call in speech.play.call_args_list] == [
            TITLE + ".", TEXT, "Battle Tip: Movement.", TEXT]


if __name__ == "__main__":
    test_layout()
    test_playback()
