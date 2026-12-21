"""What one processed frame produces, and the protocol of its consumers."""

from __future__ import annotations

from typing import NamedTuple, Protocol


class Ant(NamedTuple):
    """One oriented box from the detector, in full-frame pixels.

    ``w`` is the long side.  ``heading_deg`` is the head direction from the
    model's class, clockwise from straight up (0 = up, 90 = right), or
    ``None`` when the model's classes are not the eight headings.
    """

    x: float
    y: float
    w: float
    h: float
    angle: float
    heading_deg: float | None
    conf: float


class FrameResult(NamedTuple):
    """Detection output for one live frame."""

    frame_number: int
    timestamp: float
    ants: list[Ant]


class DetectionSink(Protocol):
    """A consumer of per-frame results.

    A sink may additionally define::

        def handle_frame(self, frame: LiveFrame, result: FrameResult) -> None

    which the session calls after :meth:`handle`, for the browser view.
    """

    def handle(self, result: FrameResult) -> None:
        """Called once per processed frame.  Must not raise."""

    def close(self) -> None:
        """Flush and release.  Must be safe to call twice."""
