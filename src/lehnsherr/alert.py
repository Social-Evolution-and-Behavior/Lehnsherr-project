# Adapted from yoto v1.2.0-4-gbe2b686 src/yoto/live/alert.py
"""ROI alert controller and the per-session sink that feeds it.

``AlertController`` lives for the whole process: it owns the settings, the
zone, the dwell state and the Slack sender.  ``AlertSink`` is the per-session
detection sink; its ``handle`` does in-memory work and a buffered CSV append
only, and hands messages to the sender's non-blocking ``send``.
"""

from __future__ import annotations

import collections
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

from lehnsherr.constants import (
    LIVE_ALERT_DRAIN_S,
    LIVE_ALERT_EVENTS_KEPT,
)
from lehnsherr.sinks import FrameResult
from lehnsherr.slack import SlackSender
from lehnsherr.zone import AlertSettings, DwellAlert, Fire, Zone, Zones

logger = logging.getLogger(__name__)

CSV_HEADER = "utc,frame,event,track,seconds,source,slack_queued"
_TOP_TIMERS = 5


#: Consecutive failures after which the alert sink switches itself off.
LIVE_ALERT_MAX_ERRORS = 50
#: Capture times above this are epoch seconds (a Motif camera clock).
LIVE_ALERT_EPOCH_LIKE_S = 1e9


def _utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AlertController:
    """Process-lifetime state of the zone alert; thread-safe."""

    def __init__(
        self,
        token_path: str,
        *,
        sender: Optional[SlackSender] = None,
        settings: Optional[AlertSettings] = None,
    ) -> None:
        self._token_path = token_path
        self._sender = sender
        self._started = False
        self._lock = threading.RLock()
        self._settings = settings or AlertSettings.defaults()
        #: The alert zones (one combined ROI), or None.
        self._zone: Optional[Zones] = None
        #: Where ants are tracked; None = the whole frame.
        self._track_zone: Optional[Zone] = None
        self._image_size: Optional[list[int]] = None
        self._dwell = DwellAlert()
        self._events: collections.deque = collections.deque(
            maxlen=LIVE_ALERT_EVENTS_KEPT
        )
        self._disabled = False
        self._replay = False
        self._recording: Optional[str] = None
        self._csv: Any = None

    # -- state -------------------------------------------------------------

    @property
    def zone(self) -> Optional[Zones]:
        with self._lock:
            return self._zone

    @property
    def track_zone(self) -> Optional[Zone]:
        with self._lock:
            return self._track_zone

    def _get_sender(self) -> SlackSender:
        if self._sender is None:
            self._sender = SlackSender(self._token_path)
        return self._sender

    def describe(self) -> dict:
        with self._lock:
            s = self._settings
            settings = s._asdict()
            if self._disabled:
                state = "disabled"
            elif self._zone is None:
                state = "off"
            else:
                state = "armed" if self._dwell.armed else "fired"
            timers = sorted(self._dwell.timers.items(), key=lambda kv: -kv[1])
            return {
                "settings": settings,
                "zones": self._zone.to_list() if self._zone else [],
                "track_zone": (
                    self._track_zone.to_dict() if self._track_zone else None
                ),
                "image_size": list(self._image_size) if self._image_size else None,
                "state": state,
                "timers": [
                    {"track": t, "seconds": round(v, 2)}
                    for t, v in timers[:_TOP_TIMERS]
                ],
                "slack": self._get_sender().status(),
                "events": [dict(e) for e in self._events],
                "replay": self._replay,
            }

    # -- changes -----------------------------------------------------------

    def update(self, changes: dict) -> None:
        with self._lock:
            new = self._settings.validated(changes)
            if new.enabled and not new.channel:
                raise ValueError("set a Slack channel before enabling the alert")
            enabling = new.enabled and not self._settings.enabled
            self._settings = new
            if enabling:
                sender = self._get_sender()
                if self._started:
                    sender.reload_token()
                else:
                    sender.start()
                    self._started = True
                self._disabled = False
                self._dwell.rearm()

    def set_zone(self, d: Optional[dict]) -> None:
        """One alert zone (replaces them all); None clears."""
        self.set_zones(None if d is None else [d])

    def set_zones(self, items: Optional[list]) -> None:
        with self._lock:
            zone = Zones.from_list(items) if items else None
            self._check_nested(zone, self._track_zone)
            self._zone = zone
            self._dwell.reset_timers()

    def remove_zone(self, index: int) -> None:
        """Delete one alert zone, leaving the others."""
        with self._lock:
            parts = list(self._zone.parts) if self._zone else []
            if not 0 <= index < len(parts):
                raise ValueError(f"no alert zone {index}")
            del parts[index]
            self._zone = Zones(tuple(parts)) if parts else None
            self._dwell.reset_timers()

    @staticmethod
    def _check_nested(zone: Optional[Zones], area: Optional[Zone]) -> None:
        if zone is not None and area is not None and not zone.inside(area):
            raise ValueError("every alert zone must be inside the tracking area")

    def set_track_zone(self, d: Optional[dict]) -> None:
        with self._lock:
            area = None if d is None else Zone.from_dict(d)
            if area is not None and self._zone is not None:
                if not self._zone.inside(area):
                    raise ValueError(
                        "an alert zone would be outside this tracking area — "
                        "clear or redraw the alert zones first"
                    )
            self._track_zone = area

    def reset_timers(self) -> None:
        with self._lock:
            self._dwell.reset_timers()

    def rearm(self) -> None:
        with self._lock:
            self._dwell.rearm()
            self._log_event(None, "rearm")

    def note_image_size(self, size: list[int]) -> None:
        with self._lock:
            if self._image_size is not None and self._image_size != size:
                if self._zone is not None or self._track_zone is not None:
                    self._zone = None
                    self._track_zone = None
                    self._dwell.reset_timers()
                    logger.warning("zones cleared: image size changed")
                    self._log_event(
                        None, "notice", message="zones cleared: image size changed"
                    )
            self._image_size = list(size)

    # -- files -------------------------------------------------------------

    def save(self, path: str) -> None:
        with self._lock:
            s = self._settings
            data = {
                "version": 1,
                "image_size": self._image_size,
                "zones": self._zone.to_list() if self._zone else [],
                "settings": s._asdict(),
            }
        with open(os.path.expanduser(path), "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)

    def load(self, path: str) -> None:
        """Replace zone and settings from a file; ``enabled`` is kept as is."""
        try:
            with open(os.path.expanduser(path), encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("not a zone alert file")
            size = data.get("image_size")
            if "zones" in data:
                items = data["zones"] or None
            else:  # a file from before several zones (or from yoto live)
                items = None if data.get("zone") is None else [data["zone"]]
            zone = Zones.from_list(items) if items else None
            raw = dict(data.get("settings") or {})
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read {path}: {exc}") from None
        raw.pop("enabled", None)
        with self._lock:
            if size is not None and self._image_size is not None:
                if list(size) != self._image_size:
                    raise ValueError(
                        f"file is for a {size[0]}x{size[1]} image, "
                        f"this one is {self._image_size[0]}x{self._image_size[1]}"
                    )
            new = self._settings.validated(raw)
            self._check_nested(zone, self._track_zone)
            self._settings = new
            self._zone = zone
            if self._image_size is None and size is not None:
                self._image_size = [int(size[0]), int(size[1])]
            self._dwell.reset_timers()

    def save_track_zone(self, path: str) -> None:
        with self._lock:
            data = {
                "version": 1,
                "kind": "tracking area",
                "image_size": self._image_size,
                "zone": self._track_zone.to_dict() if self._track_zone else None,
            }
        with open(os.path.expanduser(path), "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)

    def load_track_zone(self, path: str) -> None:
        try:
            with open(os.path.expanduser(path), encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read {path}: {exc}") from None
        if not isinstance(data, dict) or data.get("kind") != "tracking area":
            raise ValueError("not a tracking area file")
        size = data.get("image_size")
        with self._lock:
            if size is not None and self._image_size is not None:
                if list(size) != self._image_size:
                    raise ValueError(
                        f"file is for a {size[0]}x{size[1]} image, "
                        f"this one is {self._image_size[0]}x{self._image_size[1]}"
                    )
            self.set_track_zone(data.get("zone"))
            if self._image_size is None and size is not None:
                self._image_size = [int(size[0]), int(size[1])]

    # -- sessions ----------------------------------------------------------

    def begin_session(
        self,
        *,
        replay: bool,
        csv_path: Optional[str],
        recording: Optional[str],
        estimator: Any = None,
    ) -> "AlertSink":
        with self._lock:
            self._replay = replay
            self._recording = recording
            # A new session is a new recording: start it armed, and check
            # the token again (on the Slack worker, never here).
            self._dwell.rearm()
            if self._settings.enabled and self._started:
                self._get_sender().reload_token()
            self._close_csv()
            if csv_path:
                try:
                    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
                    fresh = not os.path.exists(csv_path) or not os.path.getsize(
                        csv_path
                    )
                    self._csv = open(csv_path, "a", buffering=1, encoding="utf-8")
                    if fresh:
                        self._csv.write(CSV_HEADER + "\n")
                except OSError as exc:
                    logger.warning("alert CSV unavailable: %s", exc)
                    self._csv = None
        return AlertSink(self, estimator)

    def end_session(self) -> None:
        sender = self._sender
        if sender is not None and self._started:
            deadline = time.monotonic() + LIVE_ALERT_DRAIN_S
            while time.monotonic() < deadline:
                try:
                    if sender.status().get("pending", 0) == 0:
                        break
                except Exception:  # noqa: BLE001
                    break
                time.sleep(0.05)
        with self._lock:
            self._close_csv()

    def shutdown(self) -> None:
        self.end_session()
        if self._sender is not None:
            self._sender.close()

    # -- internals (lock held) --------------------------------------------

    def _close_csv(self) -> None:
        if self._csv is not None:
            try:
                self._csv.close()
            except OSError:
                pass
            self._csv = None

    def _log_event(
        self,
        frame: Optional[int],
        event: str,
        fire: Optional[Fire] = None,
        slack: str = "",
        message: str = "",
    ) -> dict:
        ev = {
            "utc": _utc(),
            "frame": frame,
            "event": event,
            "track": fire.tag if fire else None,
            "seconds": round(fire.dwell_s, 2) if fire else None,
            "source": fire.source if fire else None,
            "slack": slack,
        }
        if message:
            ev["message"] = message
        self._events.append(ev)
        if self._csv is not None and event != "notice":
            try:
                self._csv.write(
                    f"{ev['utc']},{'' if frame is None else frame},{event},"
                    f"{ev['track'] or ''},{'' if fire is None else ev['seconds']},"
                    f"{ev['source'] or ''},{slack}\n"
                )
            except (OSError, ValueError):
                pass
        return ev

    def _message(self, fire: Fire, timestamp: float) -> str:
        where = self._recording or "live camera"
        if self._replay:
            if timestamp > LIVE_ALERT_EPOCH_LIKE_S:
                # Motif stores capture times as epoch seconds: say when
                # the event happened in the recording, in local time.
                when = "recorded " + time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.localtime(timestamp)
                )
            else:
                when = "t=" + time.strftime(
                    "%H:%M:%S", time.gmtime(max(timestamp, 0.0))
                )
        else:
            when = time.strftime("%Y-%m-%d %H:%M:%S")
        prefix = "[REPLAY] " if self._replay else ""
        return (
            f"{prefix}An ant entered the zone and stayed {fire.dwell_s:.1f} s "
            f"(track {fire.tag}) — {where} — frame {fire.frame} — {when}"
        )

    def process(self, result: FrameResult, positions: Any) -> None:
        """One frame of alert work (called by the sink)."""
        with self._lock:
            s = self._settings
            zone = self._zone
            # The trigger and its log run whenever there is a zone; the
            # "enabled" switch only decides whether Slack is told.
            if zone is None or self._disabled:
                return
            confs = [a.conf for a in result.ants if zone.contains(a.x, a.y)]
            fire = self._dwell.step(
                result.frame_number, result.timestamp, positions, confs, zone, s
            )
            if self._dwell.auto_rearmed:
                self._log_event(result.frame_number, "rearm")
            if fire is None:
                return
            if not s.enabled:
                outcome = "slack off"
            elif not s.channel:
                outcome = "no channel"
            else:
                try:
                    sent = self._get_sender().send(
                        s.channel, self._message(fire, result.timestamp)
                    )
                    outcome = "queued" if sent else "not sent"
                except Exception:  # noqa: BLE001 - a fire is logged regardless
                    logger.exception("Slack send failed")
                    outcome = "error"
            self._log_event(result.frame_number, "fire", fire, outcome)

    def disable(self) -> None:
        with self._lock:
            self._disabled = True
        logger.warning("zone alert switched off after repeated errors")


class AlertSink:
    """Per-session detection sink; ``handle`` never raises."""

    def __init__(self, controller: AlertController, estimator: Any) -> None:
        self._c = controller
        self.estimator = estimator
        self._errors = 0
        self._sized = False
        self._closed = False

    def handle_frame(self, frame: Any, result: FrameResult) -> None:
        if self._sized:
            return
        try:
            h, w = frame.image.shape[:2]
            self._c.note_image_size([int(w), int(h)])
            self._sized = True
        except Exception:  # noqa: BLE001
            logger.exception("alert could not read the frame size")

    def handle(self, result: FrameResult) -> None:
        try:
            positions = self.estimator.positions(result.timestamp)
            self._c.process(result, positions)
            self._errors = 0
        except Exception:  # noqa: BLE001
            self._errors += 1
            if self._errors == 1:
                logger.exception("zone alert error")
            if self._errors >= LIVE_ALERT_MAX_ERRORS:
                self._c.disable()
                self._errors = 0

    def close(self) -> None:
        # Called by the session loop and again by run_session's cleanup;
        # each end_session may wait for the Slack drain, so only once.
        if self._closed:
            return
        self._closed = True
        try:
            self._c.end_session()
        except Exception:  # noqa: BLE001
            logger.exception("zone alert close failed")
