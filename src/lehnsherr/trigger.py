"""Which tracks may fire the ROI trigger, and the sink that runs the tracker.

Only a track that is **confirmed** and has **walked into** the zone counts
(``Track.entered``): a false box never becomes a confirmed track; a track
born inside the zone, or one that jumped onto another box, cannot fire until
it walks out and back in.  A track missed for a few frames keeps its place:
its time in zone pauses rather than resets (``source="paused"``).
"""

from __future__ import annotations

import threading
from typing import Any, Callable, NamedTuple

from lehnsherr.sinks import FrameResult
from lehnsherr.track import Track, Tracker
from lehnsherr.zone import Zone


class P(NamedTuple):
    x: float
    y: float
    source: str = "track"


def positions(tracks: list[Track]) -> dict[str, P]:
    """The tracks allowed to count toward the time in zone."""
    return {
        str(t.id): P(t.x, t.y, "track" if t.misses == 0 else "paused")
        for t in tracks
        if t.confirmed and t.entered
    }


class TrackSink:
    """Runs the tracker on every frame; the alert and the view read it.

    Must be the first sink, so the others see this frame's tracks.
    ``positions(timestamp)`` is the estimator interface ``AlertSink`` calls.
    """

    def __init__(
        self,
        tracker: Tracker,
        zone: Callable[[], Zone | None],
        area: Callable[[], Zone | None] = lambda: None,
    ) -> None:
        self.tracker = tracker
        self._zone = zone
        #: The tracking area: ants outside it are dropped before tracking.
        self._area = area
        self._lock = threading.Lock()
        self.tracks: list[Track] = []
        #: Track ids that may no longer fire (replay: each ant fires once).
        self.exclude: set[int] = set()
        self.on_tracks: Callable[[FrameResult, list[Track]], Any] | None = None

    def handle(self, result: FrameResult) -> None:
        try:
            area = self._area()
            ants = result.ants
            if area is not None:
                ants = [a for a in ants if area.contains(a.x, a.y)]
            tracks = self.tracker.update(result.frame_number, ants, self._zone())
        except Exception:
            with self._lock:
                self.tracks = []  # never let a stale list feed the alert
            raise
        with self._lock:
            self.tracks = tracks
        if self.on_tracks is not None:
            self.on_tracks(result, tracks)

    def positions(self, timestamp: float) -> dict[str, P]:
        with self._lock:
            return positions([t for t in self.tracks if t.id not in self.exclude])

    def snapshot(self) -> list[Track]:
        with self._lock:
            return list(self.tracks)

    def close(self) -> None:
        pass
