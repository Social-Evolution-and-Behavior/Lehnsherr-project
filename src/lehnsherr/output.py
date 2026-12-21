# Adapted from yoto v1.2.0-4-gbe2b686 src/yoto/live/motif.py (resolve_output_dirs)
"""Where tracking data is written, and the per-frame track CSV.

Same layout as yoto: ``<recording folder>/tracking/raw_data/<stem>_*``.
"""

from __future__ import annotations

import csv
import os
from datetime import datetime, timezone
from typing import Any, NamedTuple

from lehnsherr.constants import RAW_DATA_DIR, TRACKING_DIR
from lehnsherr.exceptions import LiveSessionError

TRACKS_HEADER = [
    "frame",
    "time_s",
    "track",
    "x",
    "y",
    "heading",
    "conf",
    "confirmed",
    "seen_outside",
    "entered",
    "in_zone",
]


class OutputPaths(NamedTuple):
    raw_dir: str
    stem: str

    def _file(self, suffix: str) -> str:
        return os.path.join(self.raw_dir, f"{self.stem}_{suffix}")

    @property
    def tracks_csv(self) -> str:
        return self._file("tracks.csv")

    @property
    def events_csv(self) -> str:
        return self._file("events.csv")


def _raw(recording_dir: str) -> str:
    return os.path.join(recording_dir, TRACKING_DIR, RAW_DATA_DIR)


def check_share(recordings_root: str) -> None:
    """Raise unless the recordings share is there to write to."""
    if not os.path.isdir(recordings_root):
        raise LiveSessionError(
            f"The recordings share {recordings_root!r} is not mounted "
            "on this computer, so the tracks have nowhere to go.  "
            "Mount it, or pass --recordings-root / --output-dir."
        )


def resolve_output_dirs(
    recording_filename: str | None,
    output_dir: str | None,
    *,
    save_tracking: bool,
    recordings_root: str | None = None,
    host: str | None = None,
    year: int | None = None,
) -> OutputPaths | None:
    """Decide where a live session writes, or ``None`` when not saving.

    A Motif recording: next to the video, named after it.  Given an
    *output_dir* too, that wins and the recording gets a folder inside it
    (several recordings sent to one folder must not collide).  Without a
    recording, *output_dir* is required and the name is timestamped.

    With *recordings_root* (and no *output_dir*), a recording's tracks go
    where Motif's copy puts the video afterwards:
    ``<root>/<year>/<host>/<serial>/<recording folder>``.  Motif records
    to a disk only its own computer sees, so this is the one place the
    video and its tracks meet.
    """
    if not save_tracking:
        return None
    if recording_filename:
        # Motif reports the recording's folder; a video path is accepted too.
        if os.path.splitext(recording_filename)[1]:
            rec_dir = os.path.dirname(os.path.abspath(recording_filename))
            stem = os.path.basename(recording_filename).rsplit(".", 1)[0]
        else:
            rec_dir = os.path.abspath(recording_filename.rstrip("/"))
            stem = os.path.basename(rec_dir)
        if output_dir:
            return OutputPaths(
                _raw(os.path.join(os.path.abspath(output_dir), stem)), stem
            )
        if recordings_root:
            check_share(recordings_root)
            folder = os.path.join(
                recordings_root,
                str(year or datetime.now().year),
                host or "motif",
                os.path.basename(os.path.dirname(rec_dir)),  # camera serial
                os.path.basename(rec_dir),
            )
            return OutputPaths(_raw(folder), stem)
        return OutputPaths(_raw(rec_dir), stem)
    if output_dir:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        return OutputPaths(_raw(os.path.abspath(output_dir)), f"live_{stamp}")
    raise LiveSessionError(
        "Nowhere to write tracking data: no recording is active, and "
        "no --output-dir was given.  Pass --output-dir, or run with "
        "--save-tracking False to monitor without saving."
    )


class TrackWriter:
    """One CSV row per matched track per frame (coasting tracks are skipped).

    An existing file is added to, never overwritten: a session restarted on
    the same recording (after a crash or a reboot) keeps what came before.
    """

    def __init__(self, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.path = path
        fresh = not os.path.exists(path) or not os.path.getsize(path)
        self._fh = open(path, "a", newline="", buffering=1, encoding="utf-8")
        self._rows = csv.writer(self._fh)
        if fresh:
            self._rows.writerow(TRACKS_HEADER)

    def write(self, frame: int, time_s: float, tracks: list, zone: Any) -> None:
        for t in tracks:
            if t.misses:
                continue
            self._rows.writerow(
                [
                    frame,
                    f"{time_s:.3f}",
                    t.id,
                    f"{t.x:.1f}",
                    f"{t.y:.1f}",
                    "" if t.heading_deg is None else f"{t.heading_deg:.0f}",
                    f"{t.ant.conf:.3f}" if t.ant else "",
                    int(t.confirmed),
                    int(t.seen_outside),
                    int(t.entered),
                    int(bool(zone and zone.contains(t.x, t.y))),
                ]
            )

    def close(self) -> None:
        self._fh.close()
