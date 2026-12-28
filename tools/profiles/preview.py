"""Fictional OCR observations for the offline accessibility preview.

Keep the same lower-left coordinates as the Genshin profile tests. These
are inputs for the preview builder, never a second set of detection rules.
"""


def box(text, x, y, w, h=.02):
    return dict(text=text, x=x, y=y, w=w, h=h, confidence=1.)


def dialogue(name, line, options=()):
    return [box(name, .469, .212, .061, .029),
            box(line, .22, .167, .56, .034),
            *(box(option, .688, .59 - .05 * i, .17, .026)
              for i, option in enumerate(options))]


def objective(goal):
    return [box("The Last Ferry", .071, .755, .18),
            box(goal, .071, .723, .18),
            box("Press to navigate", .071, .698, .18)]


def prompt(action):
    return [box("Open chat", .058, .052, .10, .016),
            box(action, .631, .483, .15, .029)]


def inventory():
    return [box("Quest", .096, .922, .11),
            box("Inventory capacity 30 of 200", .795, .92, .19),
            box("Brass Key", .715, .843, .11),
            box("Quest Item", .715, .803, .11),
            box("The key is cold and worn.", .714, .605, .22),
            box("It fits the lantern room.", .714, .582, .22),
            box("Leave", .895, .065, .05)]
