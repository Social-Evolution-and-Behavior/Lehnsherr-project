"""One live session at a time: camera -> detect -> track -> alert + view."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

from lehnsherr.console import StatusTail
from lehnsherr.constants import STATE_FILE
from lehnsherr.detect import ModelSettings, ObbDetector
from lehnsherr.exceptions import LehnsherrError
from lehnsherr.output import (
    OutputPaths,
    TrackWriter,
    check_share,
    resolve_output_dirs,
)
from lehnsherr.session import LiveProgress, run_live_session
from lehnsherr.track import Tracker
from lehnsherr.trigger import TrackSink

logger = logging.getLogger(__name__)

#: How often a recording session asks Motif whether it is still recording.
RECORDING_POLL_S: float = 5.0


def load_state() -> dict:
    try:
        with open(os.path.expanduser(STATE_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(data: dict) -> None:
    path = os.path.expanduser(STATE_FILE)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
    except OSError:
        logger.warning("Could not remember the model in %s", path)


class SessionManager:
    def __init__(
        self,
        view: Any,
        alert: Any,
        *,
        api_key_file: str | None = None,
        events_csv: str | None = None,
        output_dir: str | None = None,
        save_tracking: bool = True,
        replay_speed: float = 1.0,
        replay_loop: bool = False,
        recordings_root: str | None = None,
        recording_codec: str | None = None,
    ) -> None:
        self.view = view
        self.alert = alert
        self.api_key_file = api_key_file
        #: The alert log when tracking is not saved (else it goes in raw_data).
        self.events_csv = events_csv
        #: ``--output-dir`` / ``--save-tracking``: defaults for each Start.
        self.output_dir = output_dir
        self.save_tracking = save_tracking
        #: ``--replay-speed`` / ``--replay-loop`` for a video or folder source.
        self.replay_speed = replay_speed
        self.replay_loop = replay_loop
        #: Where Motif's copy puts recordings (``--recordings-root``).
        self.recordings_root = recordings_root
        self.recording_codec = recording_codec
        #: The Motif recording this session tracks: (api, serial, file).
        self._motif: tuple[Any, str] | None = None
        self._recording: str | None = None
        #: True while the session is an experiment (Record), not a preview.
        self._experiment = False
        self._output: OutputPaths | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._source: str | None = None
        self._error: str | None = None
        self._progress: LiveProgress | None = None
        #: Why the source is not delivering frames right now, or None.
        self._source_problem: str | None = None
        self._started_at: float | None = None
        self._tracks: TrackSink | None = None
        self.detector: ObbDetector | None = None
        self.model_error: str | None = None
        self.model_settings: ModelSettings | None = None

    # -- model ---------------------------------------------------------------

    def set_model(self, settings: ModelSettings) -> None:
        """Load a model; refused while a session runs.  Raises LehnsherrError."""
        if self.running:
            raise RuntimeError("Stop the session before changing the model.")
        try:
            det = ObbDetector(settings)
        except LehnsherrError as exc:
            self.model_error = str(exc)
            raise
        self.detector, self.model_settings, self.model_error = det, settings, None
        save_state({**load_state(), "model": settings._asdict()})

    def model_status(self) -> dict:
        s = self.model_settings
        return {
            "settings": s._asdict() if s else None,
            "classes": self.detector.classes if self.detector else None,
            "device": self.detector.device if self.detector else None,
            "error": self.model_error,
            "locked": self.running,
        }

    # -- session -------------------------------------------------------------

    @property
    def running(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    def start(
        self,
        source: str,
        *,
        output_dir: str | None = None,
        save_tracking: bool | None = None,
        record: bool = False,
        name: str | None = None,
        duration_s: int | None = None,
        codec: str | None = None,
        replace: bool = False,
    ) -> None:
        """Start a session; output as yoto live (see ``resolve_output_dirs``).

        *record* first tells Motif to record (*name*, *duration_s*), unless
        the camera already records, which is then simply tracked.  Only
        :meth:`stop` with ``stop_recording=True`` (the page's Stop) ends it.
        For a video or folder source, *record* only saves the tracks.

        *replace* ends a running preview first (a camera switch, or Record
        from the preview); an experiment is never replaced, only stopped.
        """
        from lehnsherr import motif
        from lehnsherr.sources import MOTIF_SCHEME, parse_source

        if self.running and replace:
            if self._experiment:
                raise RuntimeError(
                    "An experiment is running: press Stop before switching."
                )
            self.stop()
        with self._lock:
            if self.running:
                raise RuntimeError("A session is already running.")
            if self.detector is None:
                raise RuntimeError("Load a model first.")
            api_key = None
            recording = None
            host = None
            api = None
            serial = ""
            out_dir = output_dir or self.output_dir
            save = self.save_tracking if save_tracking is None else save_tracking
            if source.startswith(MOTIF_SCHEME):
                host, _, serial = source[len(MOTIF_SCHEME) :].partition("/")
                api_key = motif.resolve_api_key(host, self.api_key_file)
                if record:
                    api = motif.connect(host, api_key)
                    recording = motif.recording_of(api, serial)
                    if recording:
                        logger.info(
                            "Camera already recording %s: tracking it", recording
                        )
                    else:
                        # Refuse before Motif starts if the tracks have nowhere to go.
                        root = self.recordings_root
                        if save and not out_dir and root:
                            check_share(root)
                        recording = motif.start_recording(
                            api,
                            serial,
                            filename=name or None,
                            duration=duration_s,
                            codec=codec or self.recording_codec,
                        )
                else:
                    recording = motif.active_recording_filename(host, api_key, serial)
                    if recording:
                        api = motif.connect(host, api_key)
            paths = resolve_output_dirs(
                recording,
                out_dir,
                save_tracking=save,
                recordings_root=self.recordings_root,
                host=host,
            )
            src = parse_source(
                source,
                api_key=api_key,
                replay_speed=self.replay_speed,
                replay_loop=self.replay_loop,
            )
            writer = TrackWriter(paths.tracks_csv) if paths else None
            self._output = paths
            self._stop.clear()
            self._error = None
            self._progress = None
            self._source_problem = None
            self._source = source
            self._started_at = time.time()
            self._recording = recording
            self._experiment = record
            self._motif = (api, serial) if recording else None
            tracks = TrackSink(
                Tracker(), lambda: self.alert.zone, lambda: self.alert.track_zone
            )
            if writer is not None:
                tracks.on_tracks = lambda r, ts: writer.write(
                    r.frame_number, r.timestamp, ts, self.alert.zone
                )
            self._tracks = tracks
            self.view.tracker = tracks
            alert_sink = self.alert.begin_session(
                replay=not source.startswith(MOTIF_SCHEME),
                csv_path=paths.events_csv if paths else self.events_csv,
                recording=recording or source,
                estimator=tracks,
            )
            detector = self.detector
            asked = [time.monotonic()]

            def recording_over() -> bool:
                """Motif stopped recording (duration reached, Motif UI)."""
                if (
                    self._motif is None
                    or time.monotonic() - asked[0] < RECORDING_POLL_S
                ):
                    return False
                asked[0] = time.monotonic()
                api_, serial_ = self._motif
                try:
                    now = motif.recording_of(api_, serial_)
                except Exception:  # noqa: BLE001 - a Motif hiccup is not an end
                    return False
                if now == recording:
                    return False
                logger.info("Motif stopped recording %s: session ends", recording)
                self._motif = None
                return True

            def work() -> None:
                try:
                    run_live_session(
                        src,
                        detector,
                        [tracks, alert_sink, self.view],
                        stop_event=self._stop,
                        on_status=self._on_status,
                        should_stop=lambda: bool(getattr(src, "finished", False))
                        or recording_over(),
                        status_line=StatusTail(),
                        status_suffix=lambda: self._status_suffix(tracks),
                        on_source_problem=self._on_source_problem,
                    )
                except Exception as exc:  # noqa: BLE001 - reported on the page
                    logger.exception("Session failed")
                    self._error = str(exc)
                finally:
                    if writer is not None:
                        writer.close()

            self._thread = threading.Thread(
                target=work, name="lehnsherr-session", daemon=True
            )
            self._thread.start()

    def _status_suffix(self, tracks: TrackSink) -> str:
        shown = [t for t in tracks.snapshot() if not t.misses]
        a = self.alert.describe()
        fires = sum(e["event"] == "fire" for e in a["events"])
        return (
            f" | confirmed {sum(t.confirmed for t in shown)}"
            f" | in zone {sum(t.entered for t in shown)}"
            f" | alert {a['state']} | alerts {fires}"
        )

    def _on_status(self, progress: LiveProgress) -> None:
        self._progress = progress

    def _on_source_problem(self, problem: str | None) -> None:
        self._source_problem = problem

    def stop(self, timeout: float = 10.0, *, stop_recording: bool = False) -> bool:
        """End the session.  The recording ends only with *stop_recording*.

        Ctrl-C, closing the page or a crash never stop Motif: only the
        page's Stop button passes ``stop_recording=True``.
        """
        from lehnsherr import motif

        if stop_recording and self._motif is not None:
            api, serial = self._motif
            motif.stop_recording(api, serial)
            self._motif = None
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(timeout)
            return not t.is_alive()
        return True

    def status(self) -> dict:
        p = self._progress
        tracks = self._tracks.snapshot() if self._tracks else []
        elapsed = time.time() - self._started_at if self._started_at else 0.0
        return {
            "state": (
                "running" if self.running else ("error" if self._error else "idle")
            ),
            "source": self._source,
            "error": self._error,
            "source_problem": self._source_problem,
            "processed": p.processed if p else 0,
            "dropped": p.dropped if p else 0,
            "failed": p.failed if p else 0,
            "fps": round(p.processed / p.elapsed, 1) if p and p.elapsed > 0 else 0.0,
            "lag_s": (
                round(p.lag, 2) if p and p.lag is not None and p.lag < 1e6 else None
            ),
            "ants": sum(1 for t in tracks if t.misses == 0),
            "confirmed": sum(1 for t in tracks if t.confirmed and t.misses == 0),
            "elapsed_s": round(elapsed, 1),
            "output": self._output.raw_dir if self._output else None,
            "recording": self._recording if self.running else None,
            "experiment": self._experiment and self.running,
        }

    @property
    def still_recording(self) -> str | None:
        """The recording this session left running, if Motif still has it."""
        return self._recording if self._motif is not None else None
