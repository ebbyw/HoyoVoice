"""Synthetic inventory and quest views in normalized bottom-left coordinates."""
from screen_text import ordered_text


def box(text, x, y, w=.1):
    return dict(text=text, x=x, y=y, w=w, h=.025, confidence=1.)


def test_quest():
    page = [box("Quest log", .1, .9, .8),
            box("Find the lantern", .1, .75, .2),
            box("Lost key", .1, .68),
            box("Lantern repair", .52, .76, .2),
            box("Speak to", .52, .69),
            box("the keeper.", .63, .694),
            box("Return", .1, .1, .8)]
    expected = "Quest log\n\nFind the lantern\nLost key\n\nLantern repair\nSpeak to the keeper.\n\nReturn"
    assert ordered_text(reversed(page)) == expected
    assert ordered_text(page) == expected


def test_inventory():
    items = [box("Inventory", .04, .87), box("Copper", .04, .78),
             box("Iron", .04, .7), box("Copper", .62, .82),
             box("A soft metal.", .62, .75, .26), box("A soft", .62, .753),
             box("Owned", .62, .6), box("12", .73, .602)]
    assert ordered_text(items) == "Inventory\nCopper\nIron\n\nCopper\nA soft metal.\nOwned 12"
    assert items[-1]["text"] == "12"


def test_shared_header_and_footer():
    page = [box("Tools", .09, .92), box("Capacity 27/50", .79, .92),
            box("Notebook", .71, .84), box("Use to record notes.", .71, .59),
            box("125", .07, .06, .03), box("1000000", .16, .06, .06),
            box("Leave", .91, .06)]
    assert ordered_text(page).splitlines() == [
        "Tools Capacity 27/50", "Notebook", "Use to record notes.", "125 1000000 Leave"]


def test_empty_and_private():
    assert ordered_text([]) == ""
    assert ordered_text([box("•", .1, .1), box("UID: 000000000", .8, .1)]) == ""
    assert ordered_text([box("UD 000000000", .8, .1), box("000000000", .8, .2)]) == ""
    assert ordered_text([box("UID:", .7, .1), box("0000", .8, .1),
                         box("00000", .91, .1)]) == ""
    assert ordered_text([box("UID:0000", .7, .1), box("00000", .81, .1)]) == ""
    assert ordered_text([box("Return UID:000000000", .1, .1)]) == "Return"


if __name__ == "__main__":
    test_quest()
    test_inventory()
    test_shared_header_and_footer()
    test_empty_and_private()
    print("ok    manual screen reading order and ID suppression")
