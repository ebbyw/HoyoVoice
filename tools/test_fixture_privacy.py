"""Real geometry is useful. A player identifier adds nothing to a test."""
import re
from pathlib import Path


def test_fixture_ids():
    for path in Path(__file__).parent.glob("test_*.py"):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            # OCR sometimes drops the label entirely or returns "UD".
            for uid in re.findall(r"(?<!\d)(\d{9,12})(?!\d)", line):
                assert uid in {"000000000", "100000000"}, (
                    f"{path.name} line {number} needs a placeholder UID")


if __name__ == "__main__":
    test_fixture_ids()
    print("ok    fixture IDs use placeholders")
