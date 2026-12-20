"""Read, verify and install a Kokoro voice pack from a file.

A Kokoro "voice" is not audio — it is a style tensor of shape (510, 1, 256)
float32: one 256-dim style vector per possible phoneme-token count, indexed
at synthesis by the length of the line being spoken. Every voice the model
ships is one of these, and so is anything you'd download from a voice-pack
repo, in whichever format that repo happened to use:

    .pt            hexgrad/Kokoro-82M and most third-party packs (torch)
    .safetensors   prince-canuma/Kokoro-82M, the macOS runtime's own format
    .npy           a bare numpy dump
    .npz / .bin    a pack of several voices, keyed by name (the Windows
                   runtime's voices-v1.0.bin is exactly this)

All four are read here with numpy alone. The .pt reader is deliberately not
torch: this project has no torch dependency (the VAD is onnx for the same
reason), and pulling in ~200 MB of it to read 522 KB of floats would be a
bad trade. It uses a restricted unpickler for tensor metadata. Import
only files from a source you trust.

Everything is normalized and written back out as .safetensors under one
key, "voice", because that is the one format both runtimes can consume:
mlx-audio loads a voice by *path* when the path ends in .safetensors, and
the parser below covers Windows, where safetensors isn't installed.
"""
import io
import json
import math
import pickle
import re
import struct
import tempfile
import zipfile
from pathlib import Path

import numpy as np

SHAPE = (510, 1, 256)      # what Kokoro indexes; both runtimes assume it
VOICE_SHAPES = (SHAPE, (SHAPE[0], SHAPE[2]), (1, SHAPE[0], SHAPE[2]))
MAX_BYTES = 64 << 20       # a voice is ~0.5 MB; anything huge is a wrong file

# torch storage classes → numpy dtypes. Only what a voice pack can plausibly
# be stored as; anything else raises rather than guessing at the layout.
_TORCH_DTYPES = {"FloatStorage": "<f4", "HalfStorage": "<f2",
                 "DoubleStorage": "<f8", "BFloat16Storage": "<u2"}


class VoiceError(ValueError):
    """A file that isn't a usable voice pack. Message is shown to the user."""


# --- readers ---------------------------------------------------------------

def _check_archive_limits(zf, path):
    """Reject compressed containers that would expand past a voice-sized cap.

    `MAX_BYTES` limits what arrives on disk, not what a zip member expands to.
    Both torch `.pt` and numpy `.npz` are zip containers, so trusting only the
    compressed size would let a tiny upload make the dashboard allocate an
    arbitrary amount of memory before tensor validation runs.
    """
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        total += info.file_size
        if info.file_size > MAX_BYTES or total > MAX_BYTES:
            raise VoiceError(
                f"{Path(path).name} expands to more than {MAX_BYTES // (1 << 20)} "
                "MB, so it is not a safe voice pack")


def _voice_shape(shape):
    shape = tuple(shape)
    if any(type(n) is not int for n in shape) or shape not in VOICE_SHAPES:
        raise VoiceError(f"voice data is shaped {shape}, but Kokoro needs {SHAPE}")
    return shape


def _tensor_view(raw, dtype, offset, size, stride):
    """Validate the layout against the actual storage before making a copy."""
    size = _voice_shape(size)
    dtype = np.dtype(dtype)
    if (len(stride) != len(size)
            or any(type(n) is not int or n < 0 for n in (offset, *stride))):
        raise VoiceError("invalid voice tensor layout")
    end = offset + 1 + sum((n - 1) * step for n, step in zip(size, stride))
    if end * dtype.itemsize > len(raw):
        raise VoiceError("voice tensor exceeds the available storage")
    # ndarray checks the buffer too. Strides in a torch archive count
    # elements, whereas NumPy expects bytes.
    return np.ndarray(size, dtype=dtype, buffer=raw, offset=offset * dtype.itemsize,
                      strides=tuple(s * dtype.itemsize for s in stride)).copy()


def read_pt(path, key=None):
    """A torch .pt voice pack, without torch.

    The file is a zip: `<name>/data.pkl` is a pickle whose tensors are
    persistent ids pointing at raw storage blobs under `<name>/data/`. The
    restricted reader accepts the storage tags and rebuild functions used
    by a voice pack. Arbitrary Python imports are refused.
    """
    try:
        with zipfile.ZipFile(path) as zf:
            _check_archive_limits(zf, path)
            pkl = next(n for n in zf.namelist() if n.endswith("data.pkl"))
            return _read_pt_archive(zf, pkl, path, key)
    except (zipfile.BadZipFile, StopIteration) as exc:
        raise VoiceError(f"not a readable .pt file ({exc})") from exc


def _read_pt_archive(zf, pkl, path, key):
    remaining = MAX_BYTES
    prefix = pkl[: -len("data.pkl")]

    class Storage:
        def __init__(self, key, dtype):
            self.key, self.dtype = key, dtype

    def rebuild(storage, offset, size, stride, *_rest):
        nonlocal remaining
        if not isinstance(storage, Storage):
            raise VoiceError("invalid voice tensor storage")
        remaining -= math.prod(SHAPE) * np.dtype(storage.dtype).itemsize
        if remaining < 0:
            raise VoiceError("too many voice tensors in this file")
        raw = zf.read(f"{prefix}data/{storage.key}")
        return _tensor_view(raw, storage.dtype, offset, size, stride)

    class Restricted(pickle.Unpickler):
        def find_class(self, module, name):
            if module == "torch._utils" and name in (
                    "_rebuild_tensor_v2", "_rebuild_tensor"):
                return rebuild
            if module == "torch" and name in _TORCH_DTYPES:
                return name                     # storage class, used as a tag
            if (module, name) == ("collections", "OrderedDict"):
                return dict
            raise VoiceError(
                f"this .pt contains {module}.{name}, which is not part of a "
                "voice pack — refusing to unpickle it")

        def persistent_load(self, pid):
            if not (isinstance(pid, tuple) and len(pid) >= 3
                    and pid[0] == "storage" and pid[1] in _TORCH_DTYPES):
                raise VoiceError("unexpected data in .pt")
            return Storage(pid[2], _TORCH_DTYPES[pid[1]])

    try:
        obj = Restricted(io.BytesIO(zf.read(pkl))).load()
    except VoiceError:
        raise
    except Exception as exc:                    # malformed pickle, short read
        raise VoiceError(f"could not read this .pt ({exc})") from exc
    arr = _single(obj, path, key)
    if not isinstance(arr, np.ndarray):
        raise VoiceError("expected a voice tensor")
    return arr


_ST_DTYPES = {"F32": "<f4", "F16": "<f2", "F64": "<f8", "BF16": "<u2"}


def read_safetensors(path, key=None):
    """Parse safetensors by hand: u64 header length, JSON header, raw data.

    The format is simple enough that a reader is cheaper than a dependency
    the Windows environment doesn't have.
    """
    raw = Path(path).read_bytes()
    try:
        (n,) = struct.unpack("<Q", raw[:8])
        header = json.loads(raw[8:8 + n])
    except (struct.error, ValueError, json.JSONDecodeError) as exc:
        raise VoiceError(f"not a readable .safetensors file ({exc})") from exc
    try:
        tensors = {name: meta for name, meta in header.items()
                   if name != "__metadata__" and meta.get("dtype") in _ST_DTYPES}
        meta = _single(tensors, path, key, prefer="voice")
        dtype = np.dtype(_ST_DTYPES[meta["dtype"]])
        shape = _voice_shape(meta["shape"])
        a, b = meta["data_offsets"]
        if (type(a) is not int or type(b) is not int or a < 0
                or b - a != math.prod(shape) * dtype.itemsize or b > len(raw) - 8 - n):
            raise VoiceError("incorrect voice tensor offsets")
        return np.frombuffer(raw, dtype=dtype, offset=8 + n + a,
                             count=math.prod(shape)).reshape(shape)
    except VoiceError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise VoiceError(f"invalid safetensors metadata ({exc})") from exc


def read_npz(path, key=None):
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                _check_archive_limits(zf, path)
                members = {n.removesuffix(".npy"): n for n in zf.namelist()
                           if n.endswith(".npy")}
                data = zf.read(_single(members, path, key))
        else:
            data = Path(path).read_bytes()
        # Read the header before allocating. Even a tiny file may declare
        # a very large shape, and a multi-voice pack needs only one member.
        fh = io.BytesIO(data)
        fmt = np.lib.format
        version = fmt.read_magic(fh)
        if version == (1, 0):
            shape, fortran, dtype = fmt.read_array_header_1_0(fh)
        elif version in ((2, 0), (3, 0)):
            shape, fortran, dtype = fmt.read_array_header_2_0(fh)
        else:
            raise VoiceError("unsupported numpy format")
        if dtype.hasobject:
            raise VoiceError("that numpy file holds pickled objects")
        shape = _voice_shape(shape)
        if len(data) - fh.tell() != math.prod(shape) * dtype.itemsize:
            raise VoiceError("incorrect numpy voice data size")
        return np.frombuffer(data, dtype=dtype, offset=fh.tell()).reshape(
            shape, order="F" if fortran else "C")
    except VoiceError:
        raise
    except (ValueError, TypeError, OSError, EOFError, zipfile.BadZipFile) as exc:
        raise VoiceError(f"not a readable numpy file ({exc})") from exc


def _single(obj, path, key=None, prefer=None):
    """Pull one voice tensor out of whatever the file turned out to hold."""
    if isinstance(obj, np.ndarray):
        return obj
    if not isinstance(obj, dict) or not obj:
        raise VoiceError(f"{Path(path).name} holds no voice tensor")
    if key is not None:
        if key not in obj:
            raise VoiceError(f"no voice named {key!r} in {Path(path).name}")
        return obj[key]
    if prefer in obj:
        return obj[prefer]
    if len(obj) == 1:
        return next(iter(obj.values()))
    # a whole voice pack (Kokoro's own voices-v1.0.bin is 54 of them): which
    # one is a question only the user can answer
    names = ", ".join(sorted(obj)[:8])
    raise VoiceError(
        f"{Path(path).name} contains {len(obj)} voices ({names}…) — this is a "
        "voice pack, not a single voice. Name the one you want in the "
        "'voice inside file' box.")


READERS = {".pt": read_pt, ".pth": read_pt, ".safetensors": read_safetensors,
           ".npy": read_npz, ".npz": read_npz, ".bin": read_npz}


def read(path, key=None):
    """Read any supported voice-pack file into a numpy array."""
    path = Path(path)
    if not path.is_file():
        raise VoiceError(f"no such file: {path}")
    size = path.stat().st_size
    if size == 0:
        raise VoiceError("that file is empty")
    if size > MAX_BYTES:
        raise VoiceError(
            f"that file is {size / 1e6:.0f} MB — a Kokoro voice is about "
            "0.5 MB, so this is probably a model, not a voice")
    reader = READERS.get(path.suffix.lower())
    if reader is None:
        raise VoiceError(
            f"{path.suffix or 'that file'} is not a voice-pack format — "
            "expected .pt, .safetensors, .npy, .npz or .bin")
    return reader(path, key)


# --- verification ----------------------------------------------------------

def normalize(arr):
    """Coerce a read tensor to exactly what the runtimes index, or explain
    why it can't be one."""
    arr = np.asarray(arr)
    if arr.dtype == np.uint16:                  # bf16 arrives as raw bits
        arr = (arr.astype(np.uint32) << 16).view(np.float32)
    if not np.issubdtype(arr.dtype, np.floating):
        raise VoiceError(f"voice data is {arr.dtype}, expected floats")
    _voice_shape(arr.shape)
    arr = arr.astype(np.float32).reshape(SHAPE)
    if not np.isfinite(arr).all():
        raise VoiceError("voice data contains NaN or infinity")
    if not np.abs(arr).any():
        raise VoiceError("voice data is all zeros — it would synthesize silence")
    return np.ascontiguousarray(arr)


def write_safetensors(path, arr, meta=None):
    """Write the canonical single-tensor form both runtimes can load."""
    arr = np.ascontiguousarray(arr, dtype=np.float32)
    header = {"voice": {"dtype": "F32", "shape": list(arr.shape),
                        "data_offsets": [0, arr.nbytes]}}
    if meta:
        header["__metadata__"] = {k: str(v) for k, v in meta.items()}
    blob = json.dumps(header).encode()
    blob += b" " * ((8 - len(blob) % 8) % 8)    # spec: data starts 8-aligned
    f = tempfile.NamedTemporaryFile(dir=Path(path).parent, suffix=".part",
                                    delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(struct.pack("<Q", len(blob)) + blob + arr.tobytes())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


# --- blending --------------------------------------------------------------

def blend(arrays, weights):
    """Weighted average of style tensors → one new voice.

    Style vectors live in a continuous embedding space where a convex
    combination is another plausible speaker, so blending is exactly this
    one line of arithmetic. Weights are normalized to sum to 1 first: a sum
    above 1 inflates the vectors' magnitude (overdriven, distorted
    prosody), below 1 deflates it (flat, mumbly) — normalizing lets the
    user type weights in any scale, 3/1 meaning the same as 0.75/0.25.

    Returns (blended_tensor, normalized_weights).
    """
    if len(arrays) < 2:
        raise VoiceError("a blend needs at least two voices")
    if len(arrays) != len(weights):
        raise VoiceError("each blended voice needs a weight")
    w = np.asarray(weights, dtype=np.float64)
    if not np.isfinite(w).all() or (w <= 0).any():
        raise VoiceError("blend weights must be positive numbers")
    w = w / w.sum()
    out = np.zeros(SHAPE, dtype=np.float64)
    for arr, wi in zip(arrays, w):
        out += wi * normalize(arr).astype(np.float64)
    return normalize(out.astype(np.float32)), [float(x) for x in w]


# --- naming ----------------------------------------------------------------

_SLUG = re.compile(r"[^a-z0-9]+")


def make_id(name, taken=()):
    """Turn a filename or typed name into a voice id.

    The dashboard renders an id as "Name (PREFIX)" by splitting on the first
    underscore, and Kokoro's own ids are `af_bella` / `bm_george` — a
    language letter, a gender letter, an underscore. A name already in that
    shape is kept (importing `af_bella.pt` should give you `af_bella`);
    anything else gets `cu_` for custom, which is what tells the two apart
    in the voice menu.
    """
    stem = _SLUG.sub("_", str(name).strip().lower()).strip("_")
    if not stem:
        raise VoiceError("that name has no letters or digits in it")
    if not re.fullmatch(r"[a-z]{1,2}[fmu]_[a-z0-9_]+", stem):
        stem = "cu_" + stem
    candidate, n = stem, 2
    while candidate in taken:                   # never silently replace one
        candidate, n = f"{stem}{n}", n + 1
    return candidate


def install(src, dest_dir, name=None, key=None, taken=(), source=None):
    """Verify a voice file and write it into dest_dir as <id>.safetensors.

    Returns (voice_id, path). Raises VoiceError with a user-facing reason.
    `source` overrides the provenance recorded in the file's metadata —
    a blend passes its recipe here, where the temp filename would say
    nothing. The caller still has to prove the voice actually synthesizes —
    that needs the engine, and is the half of verification this module
    can't do.
    """
    src = Path(src)
    arr = normalize(read(src, key))
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    # Restoring an older voices.json can leave newer files in the library.
    # Reserve the name on disk too, before verification can replace or
    # roll back a file belonging to a different installation.
    occupied = set(taken)
    while True:
        voice_id = make_id(name or key or src.stem, occupied)
        dest = dest_dir / f"{voice_id}.safetensors"
        try:
            dest.touch(exist_ok=False)
            break
        except FileExistsError:
            occupied.add(voice_id)
    try:
        write_safetensors(dest, arr, {"source": source or src.name})
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return voice_id, dest
