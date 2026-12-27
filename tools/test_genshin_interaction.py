"""World interaction prompts measured on the controller HUD."""
from profiles import get_profile


def box(text, x, y, h=.029):
    return dict(text=text, x=x, y=y, w=.10, h=h, confidence=1.)


def test_interactions():
    read = get_profile("genshin").interaction_prompt
    chat = box("• Chat:", .058, .052, .016)
    action = box("Use brass key", .631, .483)
    assert read([chat, action]) == "Use brass key"
    assert read([chat, box("© ® Use brass key", .575, .481, .037)]) == "Use brass key"
    assert read([chat, box("® Open", .61, .482)]) == "Open"
    assert read([chat, box("* • Q Mira", .577, .483, .031)]) == "Mira"
    top = box("* Mira", .616, .510)
    bottom = box("• Finn", .618, .460, .023)
    assert read([bottom, chat, top]) == "Mira. Finn"
    assert not read([chat, top])
    assert not read([action])
    assert not read([chat, box("8/12", .629, .483)])
    assert not read([chat, box("Reward", .632, .488, .018)])
    assert not read([chat, box("My response", .688, .483)])


if __name__ == "__main__":
    test_interactions()
    print("ok    Genshin interaction labels and stacked NPC prompts")
