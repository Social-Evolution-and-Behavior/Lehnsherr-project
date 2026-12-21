"""Anonymous ant tracker.

Ants carry no readable mark, so identity is only kept while an ant stays in
view: each frame, every live track predicts where it will be (constant
velocity) and detections are assigned to tracks by minimum total cost
(Hungarian).  The cost is the distance to the prediction in ant lengths,
plus a small penalty for disagreeing headings; a detection farther than the
gate cannot join a track and starts a new one.

The tracker's job here is to filter false detections, not to name ants: a
track is *confirmed* only once matched in K of the last N frames, so a box
that flickers for a frame or two never becomes one.  Once confirmed, a
track stays confirmed until it is dropped after too many misses.
"""

from __future__ import annotations

from collections import deque
from typing import NamedTuple

import numpy as np
from scipy.optimize import linear_sum_assignment

from lehnsherr.constants import (
    TRACK_CONFIRM_K,
    TRACK_CONFIRM_N,
    TRACK_CROSS_MAX_LENGTHS,
    TRACK_GATE_LENGTHS,
    TRACK_HEADING_WEIGHT,
    TRACK_MAX_MISSES,
    TRACK_VELOCITY_ALPHA,
)
from lehnsherr.sinks import Ant
from lehnsherr.zone import Zone

_BIG = 1e9


class TrackSettings(NamedTuple):
    gate_lengths: float = TRACK_GATE_LENGTHS
    confirm_k: int = TRACK_CONFIRM_K
    confirm_n: int = TRACK_CONFIRM_N
    max_misses: int = TRACK_MAX_MISSES
    heading_weight: float = TRACK_HEADING_WEIGHT


class Track(NamedTuple):
    """A track as seen after one ``update``.

    ``x, y`` is the last matched position (not a prediction).  ``seen_outside``
    latches True the first frame the track is matched outside the zone.
    ``entered`` is True while the track is inside the zone *because it walked
    in*: its last outside position was matched on the frame just before its
    first inside one, and that step landed close to the prediction.  A track
    that is born inside, jumps onto another box, or reappears inside far from
    where it was lost, is inside but not ``entered``.
    """

    id: int
    x: float
    y: float
    vx: float
    vy: float
    heading_deg: float | None
    confirmed: bool
    seen_outside: bool
    entered: bool
    misses: int
    ant: Ant | None  # this frame's detection, None on a miss


class _State:
    __slots__ = (
        "id",
        "x",
        "y",
        "vx",
        "vy",
        "heading",
        "hist",
        "confirmed",
        "seen_outside",
        "entered",
        "last_inside",
        "misses",
        "ant",
    )

    def __init__(self, tid: int, a: Ant, n: int) -> None:
        self.id = tid
        self.x, self.y = a.x, a.y
        self.vx = self.vy = 0.0
        self.heading = a.heading_deg
        self.hist: deque[bool] = deque([True], maxlen=n)
        self.confirmed = False
        self.seen_outside = False
        self.entered = False
        #: Was the last matched position inside the zone (None: unknown).
        self.last_inside: bool | None = None
        self.misses = 0
        self.ant: Ant | None = a


def _heading_gap(a: float | None, b: float | None) -> float:
    """0 (same) .. 1 (opposite); 0 when either is unknown."""
    if a is None or b is None:
        return 0.0
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d) / 180.0


class Tracker:
    def __init__(self, settings: TrackSettings | None = None) -> None:
        self.settings = settings or TrackSettings()
        self.reset()

    def reset(self) -> None:
        self._tracks: list[_State] = []
        self._next_id = 1
        self._length = 0.0
        self._zone: Zone | None = None

    def update(
        self, frame_number: int, ants: list[Ant], zone: Zone | None
    ) -> list[Track]:
        s = self.settings
        if zone != self._zone:
            # A new or moved zone: nobody has crossed *this* border yet.
            self._zone = zone
            for st in self._tracks:
                st.entered = False
                st.last_inside = None
        if ants:
            self._length = max(float(np.median([a.w for a in ants])), 1.0)
        length = self._length or 1.0

        matched_t: set[int] = set()
        matched_d: set[int] = set()
        if self._tracks and ants:
            cost = np.full((len(self._tracks), len(ants)), _BIG)
            for i, t in enumerate(self._tracks):
                ahead = t.misses + 1  # coast through missed frames
                px, py = t.x + t.vx * ahead, t.y + t.vy * ahead
                for j, a in enumerate(ants):
                    d = np.hypot(a.x - px, a.y - py) / length
                    if d <= s.gate_lengths:
                        cost[i, j] = d + s.heading_weight * _heading_gap(
                            t.heading, a.heading_deg
                        )
            rows, cols = linear_sum_assignment(cost)
            for i, j in zip(rows, cols):
                if cost[i, j] >= _BIG:
                    continue
                t, a = self._tracks[i], ants[j]
                ahead = t.misses + 1
                off = np.hypot(a.x - (t.x + t.vx * ahead), a.y - (t.y + t.vy * ahead))
                self._border(t, a, zone, off / length)
                alpha = TRACK_VELOCITY_ALPHA
                steps = t.misses + 1  # frames since the last match
                t.vx = (1 - alpha) * t.vx + alpha * (a.x - t.x) / steps
                t.vy = (1 - alpha) * t.vy + alpha * (a.y - t.y) / steps
                t.x, t.y, t.heading, t.ant = a.x, a.y, a.heading_deg, a
                t.misses = 0
                t.hist.append(True)
                matched_t.add(i)
                matched_d.add(j)

        survivors = []
        for i, t in enumerate(self._tracks):
            if i not in matched_t:
                t.misses += 1
                t.hist.append(False)
                t.ant = None
                if t.misses > s.max_misses:
                    continue
            survivors.append(t)
        for j, a in enumerate(ants):
            if j not in matched_d:
                survivors.append(_State(self._next_id, a, s.confirm_n))
                self._next_id += 1
        self._tracks = survivors

        out = []
        for t in self._tracks:
            if sum(t.hist) >= s.confirm_k:
                t.confirmed = True
            if t.ant is not None and t.misses == 0 and t.last_inside is None and zone:
                # first sighting (new track): note the side it was born on
                t.last_inside = zone.contains(t.x, t.y)
                t.seen_outside = t.seen_outside or not t.last_inside
            out.append(
                Track(
                    t.id,
                    t.x,
                    t.y,
                    t.vx,
                    t.vy,
                    t.heading,
                    t.confirmed,
                    t.seen_outside,
                    t.entered,
                    t.misses,
                    t.ant,
                )
            )
        return out

    def _border(self, t: _State, a: Ant, zone: Zone | None, off_lengths: float) -> None:
        """Update ``entered`` for track *t* about to take detection *a*."""
        if zone is None:
            t.entered = False
            t.last_inside = None
            return
        inside = zone.contains(a.x, a.y)
        close = off_lengths <= TRACK_CROSS_MAX_LENGTHS
        if not inside:
            t.seen_outside = True
            t.entered = False
        elif t.last_inside is False and t.misses == 0 and close:
            t.entered = True  # walked across the border, frame to frame
        elif not close:
            t.entered = False  # a jump: maybe another box, so no claim
        t.last_inside = inside
