"""Drawing tracks and the zone on a frame (view and replay overlay)."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from lehnsherr.constants import (
    VIEW_COLOR_CONFIRMED,
    VIEW_COLOR_UNCONFIRMED,
    VIEW_COLOR_AREA,
    VIEW_COLOR_ZONE,
)
from lehnsherr.track import Track
from lehnsherr.zone import Zone


def zone_polygon(zone: Zone, n: int = 72) -> np.ndarray:
    return np.array(zone.outline(n, per_edge=1), np.int32)


def draw(
    image: Any,
    tracks: list[Track],
    zone: Any,
    *,
    show_tracks: bool = True,
    show_unconfirmed: bool = False,
    show_zone: bool = True,
    fired: bool = False,
    area: Zone | None = None,
    highlight: int | None = None,
) -> Any:
    """Draw in place on a BGR full-resolution image and return it."""
    scale = max(image.shape[:2]) / 1000.0
    thick = max(1, int(round(2 * scale)))
    if show_zone and area is not None:
        cv2.polylines(image, [zone_polygon(area)], True, VIEW_COLOR_AREA, thick)
    if show_zone and zone is not None:
        colour = (0, 0, 255) if fired else VIEW_COLOR_ZONE
        parts = getattr(zone, "parts", (zone,))
        for i, z in enumerate(parts):
            width = 3 * thick if i == highlight else thick
            cv2.polylines(image, [zone_polygon(z)], True, colour, width)
    if not show_tracks:
        return image
    for t in tracks:
        if not t.confirmed and not show_unconfirmed:
            continue
        colour = VIEW_COLOR_CONFIRMED if t.confirmed else VIEW_COLOR_UNCONFIRMED
        a = t.ant
        if a is not None:
            box = cv2.boxPoints(((a.x, a.y), (a.w, a.h), a.angle)).astype(np.int32)
            cv2.polylines(image, [box], True, colour, thick)
        else:  # coasting through a miss
            cv2.circle(image, (int(t.x), int(t.y)), int(8 * scale), colour, thick)
        cv2.putText(
            image,
            str(t.id),
            (int(t.x + 10 * scale), int(t.y - 10 * scale)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6 * scale,
            colour,
            thick,
        )
    return image
