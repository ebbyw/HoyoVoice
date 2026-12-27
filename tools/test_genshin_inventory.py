"""Inventory detail cards, including the readable overlay and tab transitions."""
from profiles import get_profile

detail = get_profile("genshin").inventory_detail


def box(text, x, cy, w=.11, confidence=1.):
    return dict(text=text, x=x, y=cy-.01, w=w, h=.02, confidence=confidence)


def card(tab="Quest", title="Brass Key"):
    return [box(tab, .096, .932), box("Inventory capacity 30/200", .795, .93),
            box(title, .715, .853), box("R3", .923, .854, .017),
            box("Quest Item" if tab == "Quest" else tab, .715, .813),
            box("O Leave", .895, .075, .05), box("Destroy", .81, .075),
            box("100", .14, .615), box("****", .714, .68)]


def test_selection():
    body = [box("A keepsake from", .714, .615),
            box("an old", .714, .592, .044), box("friend.", .767, .593),
            box("It glows.", .717, .548)]
    for tab in ("Quest", "Gadget"):
        blocks = card(tab, "> Brass Key") + body + [box("Gameplay Tutorial", .714, .14)]
        assert detail(blocks[::-1]) == ("Brass Key", "A keepsake from an old friend. It glows.")
        assert detail(card(tab, "Iron Key")) == ("Iron Key", "")


def test_ambiguous():
    for i in (0, 1, 2, 4, 5):
        blocks = card()
        del blocks[i]
        assert detail(blocks) is None
    assert detail(card("Weapons")) is None
    assert detail(card() + [box("Second item", .714, .852)]) is None
    assert detail(card() + [box("Gadget", .095, .934)]) is None
    assert detail(card() + [box("Return e", .9, .075, .05)]) is None
    assert detail(card() + [box("The old diary", .4, .92, .2)]) is None
    blocks = card()
    blocks[2]["confidence"] = .3
    assert detail(blocks) is None
    blocks = card()
    blocks[4]["text"] = "Gadget"
    assert detail(blocks) is None


if __name__ == "__main__":
    test_selection()
    test_ambiguous()
    print("ok    selected inventory item, description and overlay rejection")
