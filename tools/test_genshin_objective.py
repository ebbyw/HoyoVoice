"""Synthetic tracker variants measured from Genshin shots 306 and 431–439."""
from profiles import get_profile

objective = get_profile("genshin").tracked_objective


def box(text, cy=.765, x=.071, confidence=1.):
    return dict(text=text, x=x, y=cy-.01, w=.18, h=.02, confidence=confidence)


def test_expanded():
    title = box("The Old Road")
    goal = box("Find the way back", .733)
    tail = box("to camp", .713)
    hint = box("13 Press to navigate", .684)
    assert objective([hint, title, tail, goal]) == "The Old Road\nFind the way back to camp"
    assert objective([title, goal, box("Press to navigate", .708)]) == (
        "The Old Road\nFind the way back")
    assert not objective([goal, tail, hint])
    assert not objective([title, box("Press to navigate", .733)])


def test_compact():
    assert objective([box("•> Find camp", x=.054), box("10m", .744)]) == "Find camp"
    for footer in ("23m", "10 m", "↑ 8m", "1.2 km", "Quest area reached",
                   "Quest areareached", "Located on another level"):
        assert objective([box("Find camp"), box(footer, .747)]) == "Find camp"
    assert objective([box("Collect tokens (2/3)"), box("12m", .747)]) == (
        "Collect tokens (2/3)")


def test_unrelated():
    assert not objective([])
    assert not objective([box("Find camp")])
    assert not objective([box("Roads traveled"), box("54%", .745)])
    assert not objective([box("Find camp"), box("23m", .68)])
    assert not objective([box("Find camp", confidence=.2), box("23m", .747)])
    assert not objective([box("Find camp", x=.5), box("23m", .747)])
    assert not objective([box("Find camp"), box("23m", .747, x=.35)])


if __name__ == "__main__":
    test_expanded()
    test_compact()
    test_unrelated()
    print("ok    Genshin expanded and compact objective tracking")
