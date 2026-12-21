"""Exercise conversion, malformed input and real inference over the lab pipe."""
from io import BytesIO
from pathlib import Path
import subprocess
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab_vad


class Probe:
    def prob(self, chunk):
        assert chunk.dtype == np.float32 and chunk.shape == (512,)
        np.testing.assert_allclose(chunk, 0.25)
        return 0.125


if __name__ == "__main__":
    block = np.tile(np.array([32767, -32767, 16384, 16384, 8192, 8192], "<i2"), 512)
    replies = []
    lab_vad.serve(BytesIO(block.tobytes()), replies.append, Probe())
    assert replies == ["ready", 0.125]
    try:
        lab_vad.serve(BytesIO(b"x"), replies.append, Probe())
    except EOFError:
        pass
    else:
        raise AssertionError("short input accepted")
    run = subprocess.run([sys.executable, "-I", lab_vad.__file__], check=True,
                         input=bytes(lab_vad.BLOCK * 260), stdout=subprocess.PIPE, timeout=30)
    lines = run.stdout.splitlines()
    assert lines[0] == b"ready" and len(lines) == 261
    assert all(0 <= float(v) <= 1 for v in lines[1:])
    print("VAD conversion, truncation and 260 real inference blocks passed")
