"""One live OCR producer. The game reader alone decides what to speak."""
from collections import deque
from dataclasses import dataclass
import os
from pathlib import Path
from statistics import median
import tempfile
import threading
import time

from anchors import decode_half
from change_gate import ChangeGate
from combat_dialogue import REFRESH_AFTER
from plate_ink import plate_drawn
from profiles import cryo_dragon, get_profile

NORMAL_FPS = 6
BURST_FPS = 12
BURST_SECONDS = .85
MAX_AGE = 1.5
MAX_WAIT = .35  # age of a completed result waiting for the speech loop


@dataclass
class Observation:
    blocks: list | None
    gray: object
    jpeg: bytes
    fresh: bool
    full: bool
    hud: bool
    sampled: float
    finished: float
    sequence: int
    dragon: dict | None = None


def inspect_frame(gate, frame, boxes, *, force, anchors, watch_dragon):
    """Check the whole image before reusing old text or cropping to the HUD.

    Both readers can otherwise spend the life of a short subtitle watching
    a completely different part of the screen. Use the gate's decode even
    on a cache hit. Only the rare framed line needs a colour check.
    """
    if watch_dragon and not isinstance(frame, bytes):
        # ffmpeg can replace the file between the gray and colour checks.
        try:
            frame = Path(frame).read_bytes()
        except OSError:
            frame = b""
    same = gate.unchanged(frame, boxes, force=force)
    gray = gate.last_gray
    if gray is None and (anchors or watch_dragon):
        try:
            gray = decode_half(frame)
        except (OSError, ValueError):
            pass
    box = cryo_dragon.find_box(gray, frame) if watch_dragon else None
    if box:
        # The next call can move or vanish independently of the HUD.
        if same:
            gate.skips -= 1
        gate.reset()
    return same and not box, gray, box


def read_dragon(recognize, box, *, crop):
    """A missing or unconvincing crop gets the normal full-frame read."""
    profile = get_profile("genshin")
    if crop:
        region = cryo_dragon.text_region(box)
        blocks = recognize(region)
        line = profile.classify_cryo_dragon(blocks or [], box)
        if line:
            return blocks, region, line
    blocks = recognize(None)
    return blocks, None, profile.classify_cryo_dragon(blocks or [], box)


def dialogue_region(profile, blocks, jpeg, combat):
    """Return a layout, never permission to speak or an inferred actor."""
    if not blocks or profile.choice_blocks(blocks) or profile.fused_rows(blocks):
        return None, None, None
    state = profile.classify(blocks)
    name, line = state["speaker"], state["dialogue"]
    key = (name, line) if line and not state["choices"] else None
    if profile.name == "genshin" and profile.combat_hud(blocks):
        if combat or (key and name):
            return profile.COMBAT_ROI, key, state["boxes"]
    if key:
        if name and profile.find_plate(blocks) is not None and profile.trusts_dialogue(blocks):
            return profile.STORY_ROI, key, state["boxes"]
        # A boss need not have a visible HP readout. Use the game's existing
        # gold-plate rule. Never infer identity from the previous scan.
        slot = profile.world_plate_slot(blocks, state)
        if slot and plate_drawn(jpeg, slot, profile.PLATE_INK, profile.PLATE_INK_FLOOR):
            return profile.COMBAT_ROI, key, state["boxes"]
    return None, None, None


class ScanPlan:
    """Worker-private timing, region and pixel history for a single profile."""
    def __init__(self, profile, combat, hud, gate, *, auto=False):
        self.profile = profile
        self.watch_dragon = auto or profile.name == "genshin"
        self.combat = combat
        self.limit = 2 if hud else REFRESH_AFTER
        self.gate = ChangeGate(gate.enabled, gate.frac)
        self.region = self.key = self.boxes = self.previous = None
        self.deferred = 0
        self.last_full = self.until = 0.
        self.matches = 0
        self.had_hp = False

    def rate(self, now):
        return BURST_FPS if now < self.until else NORMAL_FPS

    def due(self, now):
        return self.deferred >= self.limit or now - self.last_full >= .55

    def observe(self, blocks, layout, full, now):
        region, key, self.boxes = layout
        if key and key != self.key:
            self.until = now + BURST_SECONDS
        elif not key:
            self.until = 0.
        self.matches = self.matches + 1 if key and key == self.key else int(bool(key))
        self.region, self.key = region, key
        self.had_hp = bool(self.profile.name == "genshin" and region is self.profile.COMBAT_ROI
                           and self.profile.combat_hud(blocks))
        if full and blocks:
            self.deferred = 0
            self.last_full = now
        else:
            self.deferred += 1
        if not blocks:
            self.gate.reset()
            self.deferred = self.limit


class AdaptiveOCR:
    """Only the producer uses the daemon until stop() returns.

    ffmpeg atomically replaces the input. There is no input queue and one
    replaceable result. Audio delays cannot accumulate old frames.
    """
    def __init__(self):
        self.enabled = False
        self.video = self.thread = None
        self._stop = threading.Event()
        self.confirm = threading.Event()
        self._lock = threading.Lock()
        self._latest = None
        self._voice_until = 0.
        self._slow = False
        self._late_reads = 0
        self.error = False
        self.target = self.replaced = self.expired = self.skips = self.crops = 0
        self._times = deque(maxlen=45)
        self._full = deque(maxlen=30)
        self._region = deque(maxlen=30)
        self._age = deque(maxlen=30)

    def status(self):
        with self._lock:
            times = list(self._times)
            rate = 0.
            if len(times) > 1 and time.monotonic() - times[-1] < 2:
                rate = round((len(times) - 1) / max(.001, times[-1] - times[0]), 1)
            return dict(enabled=self.enabled, target=self.target, fps=rate,
                        replaced=self.replaced, expired=self.expired, failed=self.error,
                        full_ms=round(median(self._full)) if self._full else None,
                        region_ms=round(median(self._region)) if self._region else None,
                        age_ms=round(median(self._age)) if self._age else None)

    def start(self, path, ocr, profile, *, combat, hud, gate, regions, anchors, samples,
              auto=False):
        if self.thread is not None:
            return
        self._stop.clear()
        self.confirm.clear()
        self.error = False
        self.target = NORMAL_FPS
        with self._lock:
            self._times.clear()
            self._voice_until = 0.
            self._slow = False
            self._late_reads = 0
        plan = ScanPlan(profile, combat, hud, gate, auto=auto)
        self.thread = threading.Thread(
            target=self._run, args=(path, ocr, plan, regions, anchors, samples),
            daemon=True, name="adaptive-ocr")
        self.thread.start()

    def stop(self):
        if self.thread is None:
            return
        self._stop.set()
        self.thread.join()  # existing daemon timeout bounds pipe I/O
        self.thread = None
        with self._lock:
            self._latest = None
            self._times.clear()
            self.target = 0

    def take(self):
        with self._lock:
            item, self._latest = self._latest, None
            if item is None:
                return None
            now = time.monotonic()
            if now - item.finished > MAX_WAIT or now - item.sampled > MAX_AGE:
                self.expired += 1
                return None
            self._age.append(1000 * (now - item.sampled))
            return item

    def _publish(self, item):
        with self._lock:
            if self._latest is not None:
                self.replaced += 1
            if item.fresh:
                elapsed = item.finished - item.sampled
                self._slow = elapsed > 1 / NORMAL_FPS
                # A cold worker or one busy frame can miss the deadline.
                # Fall back after three consecutive misses so a slow CPU
                # cannot silently discard every scan for the whole session.
                self._late_reads = self._late_reads + 1 if elapsed > MAX_AGE else 0
                if self._late_reads:
                    self.expired += 1
                    self._latest = None
                    if self._late_reads < 3:
                        return
                    self.error = True
                    self._stop.set()
                    print("[ocr] Three scans exceeded the age limit. Returning to standard OCR.",
                          flush=True)
                    return
            self._latest = item
            self._times.append(item.finished)

    def prioritize_voice(self):
        # Let the first audio block start before doing another expensive read.
        # Keep this bounded even if the speech request hangs.
        with self._lock:
            self._voice_until = time.monotonic() + (.35 if self._slow else .10)

    def resume(self):
        with self._lock:
            self._voice_until = 0.

    def _defer(self, now):
        with self._lock:
            # Don't spend a slow OCR pass on replacing a usable result.
            refresh = MAX_WAIT if self._slow else .2
            return (now < self._voice_until or
                    (self._latest is not None and now - self._latest.finished < refresh))

    def _run(self, path, ocr, plan, regions, anchors, samples):
        try:
            # Pin one compressed frame for the path-based daemon. Reads of
            # pixels (including plate ink) must match the returned boxes.
            with tempfile.TemporaryDirectory(prefix="hoyo-ocr-") as folder:
                snapshot = Path(folder) / "frame.jpg"
                stamp, deadline, seq = None, 0., 0
                while not self._stop.is_set():
                    now = time.monotonic()
                    if now < deadline and self._stop.wait(deadline - now):
                        return
                    if self._defer(time.monotonic()):
                        self._stop.wait(.008)
                        continue
                    try:
                        if path.stat().st_mtime_ns == stamp:
                            self._stop.wait(.006)
                            continue
                        with path.open("rb") as f:
                            current = os.fstat(f.fileno())
                            if current.st_mtime_ns == stamp:
                                continue
                            jpeg = f.read()
                    except OSError:  # transient sharing violation or device swap
                        self._stop.wait(.01)
                        continue
                    stamp = current.st_mtime_ns
                    if time.time() - current.st_mtime > MAX_AGE:
                        continue
                    if not (jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9")):
                        self._stop.wait(.006)
                        continue
                    started = time.monotonic()
                    seq += 1
                    item = self._scan(ocr, plan, snapshot, jpeg, started, seq,
                                      regions, anchors, samples)
                    self._publish(item)
                    self.target = plan.rate(item.finished)
                    # Allow small capture jitter without drifting down to 4 Hz.
                    # Never schedule catch-up work for missed deadlines.
                    spent = item.finished - started
                    # On an overloaded device leave a moment for the reader
                    # to request priority before starting a third scan.
                    rest = 0. if plan.matches == 1 else min(.05, max(0., (spent - .1) * .3))
                    deadline = max(started + 1 / self.target - .007, item.finished + rest)
        except Exception as exc:
            print(f"[ocr] Adaptive scanning stopped ({type(exc).__name__}). "
                  "Returning to standard OCR.", flush=True)
            self.error = True

    def _scan(self, ocr, plan, path, jpeg, started, seq, regions, anchors, samples):
        due = plan.due(started)
        # Never reuse pixels for the first two matching reads, or defer a
        # full-frame check for a second row or a menu.
        confirm = self.confirm.is_set()
        if confirm:
            self.confirm.clear()
        same, gray, dragon_box = inspect_frame(
            plan.gate, jpeg, plan.boxes, force=due or confirm or plan.matches < 2,
            anchors=anchors, watch_dragon=plan.watch_dragon)
        if same and plan.previous:
            plan.deferred += 1
            self.skips += 1
            prev = plan.previous
            return Observation(prev.blocks, gray, jpeg, False, False, prev.hud,
                               started, time.monotonic(), seq)
        path.write_bytes(jpeg)

        def recognize(roi):
            t0 = time.monotonic()
            result = ocr.recognize(path, roi)
            elapsed = (time.monotonic() - t0) * 1000
            if result is not None:
                samples.append(int(elapsed))
                with self._lock:
                    (self._region if roi else self._full).append(elapsed)
                    self.crops += int(bool(roi))
            return result

        dragon = None
        if dragon_box:
            blocks, region, dragon = read_dragon(
                recognize, dragon_box, crop=regions and not due and ocr.supports_regions())
            # The next box may be anywhere. Burst on new words without
            # carrying the current position into the next scan.
            key = (dragon["speaker"], dragon["dialogue"]) if dragon else None
            layout = None, key, None
        else:
            anchor = anchors(gray) if anchors and not due else None
            region = (anchor or plan.region) if regions and not due else None
            if region and not ocr.supports_regions():
                region = None
            blocks = recognize(region)
            layout = dialogue_region(plan.profile, blocks, jpeg, plan.combat)
            if region and not anchor and not self._stop.is_set():
                # A changed layout, partial menu or missing plate invalidates a
                # speculative crop. Only expose the whole frame in that case.
                if (layout[0] is not region or
                        (plan.had_hp and not plan.profile.combat_hud(blocks))):
                    region = None
                    blocks = recognize(None)
                    layout = dialogue_region(plan.profile, blocks, jpeg, plan.combat)
        full = region is None
        plan.observe(blocks, layout, full, time.monotonic())
        hud = plan.combat and plan.had_hp
        plan.previous = Observation(blocks, gray, jpeg, True, full, hud,
                                    started, time.monotonic(), seq, dragon)
        return plan.previous
