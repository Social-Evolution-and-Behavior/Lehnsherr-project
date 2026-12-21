# Adapted from yoto v1.2.0-4-gbe2b686 src/yoto/live/server.py (simplified)
"""The web page: camera, model, live view, ROI drawing and the zone alert."""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from lehnsherr.constants import (
    DETECT_CONF,
    DETECT_IMGSZ,
    LIVE_ALERT_TOKEN_FILES,
    VIEW_JPEG_QUALITY,
    VIEW_MAX_FPS,
)
from lehnsherr.discovery import discover_sources
from lehnsherr.exceptions import LehnsherrError, LiveSessionError

logger = logging.getLogger(__name__)

#: Default page port: not 8000 (often taken) nor yoto live's 8010.
DEFAULT_PORT: int = 8020
#: Ports above the default to try when ``--port`` is not given.
PORT_SEARCH: int = 20

_STATIC = Path(__file__).parent / "static"
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


class _StartBody(BaseModel):
    source: str
    output_dir: str | None = None
    save_tracking: bool | None = None
    record: bool = False
    name: str | None = None
    #: hh:mm:ss or mm:ss; empty records until Stop.
    duration: str | None = None
    codec: str | None = None
    #: End a running preview first (camera switch, Record from preview).
    replace: bool = False


class _ModelBody(BaseModel):
    path: str
    conf: float = DETECT_CONF
    imgsz: int = DETECT_IMGSZ
    device: str = "auto"


class _ViewBody(BaseModel):
    show_tracks: bool | None = None
    show_unconfirmed: bool | None = None
    show_zone: bool | None = None
    #: The alert zone drawn thicker (page zone list); null for none.
    highlight_zone: int | None = None


class _AlertBody(BaseModel):
    enabled: bool | None = None
    dwell_s: float | None = None
    rearm: str | None = None
    rearm_empty_s: float | None = None
    channel: str | None = None


class _ZoneBody(BaseModel):
    zone: dict | None = None


class _ZonesBody(BaseModel):
    zones: list[dict] | None = None


class _FileBody(BaseModel):
    path: str


class _FileDialogBody(BaseModel):
    path: str | None = None
    mode: Literal["open", "save"] = "open"
    title: str = "lehnsherr file"


def _page_html() -> str:
    """The page, with asset URLs stamped by modification time (no stale JS)."""
    html = (_STATIC / "index.html").read_text()
    for asset in ("app.js", "style.css"):
        try:
            stamp = int((_STATIC / asset).stat().st_mtime)
        except OSError:
            continue
        html = html.replace(f"/static/{asset}", f"/static/{asset}?v={stamp}")
    return html


def build_app(
    manager: Any, view: Any, alert: Any, *, probe_webcams: bool = True
) -> FastAPI:
    from lehnsherr.detect import ModelSettings

    app = FastAPI()
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")

    @app.middleware("http")
    async def _no_store(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        if request.url.path.startswith("/static/") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store, must-revalidate"
        return response

    cache: dict[str, Any] = {"sources": None}

    def _discover() -> list[dict[str, Any]]:
        found = discover_sources(
            api_key_file=manager.api_key_file, probe_webcams=probe_webcams
        )
        return [s._asdict() for s in found]

    @app.get("/")
    def index() -> HTMLResponse:
        return HTMLResponse(_page_html())

    @app.get("/api/status")
    def status() -> JSONResponse:
        return JSONResponse(manager.status())

    @app.get("/api/sources")
    def sources() -> JSONResponse:
        if cache["sources"] is None:
            cache["sources"] = _discover()
        return JSONResponse({"sources": cache["sources"]})

    @app.post("/api/sources/rescan")
    def rescan() -> JSONResponse:
        cache["sources"] = _discover()
        return JSONResponse({"sources": cache["sources"]})

    @app.post("/api/session/start")
    def start(body: _StartBody) -> JSONResponse:
        from lehnsherr.duration import parse_hms

        try:
            dur = parse_hms(body.duration) if (body.duration or "").strip() else None
            manager.start(
                body.source,
                output_dir=body.output_dir or None,
                save_tracking=body.save_tracking,
                record=body.record,
                name=(body.name or "").strip() or None,
                duration_s=dur,
                codec=(body.codec or "").strip() or None,
                replace=body.replace,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (LiveSessionError, LehnsherrError, Exception) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(manager.status())

    @app.post("/api/session/stop")
    def stop() -> JSONResponse:
        try:
            finished = manager.stop(stop_recording=True)
        except Exception as exc:  # noqa: BLE001 - Motif unreachable
            manager.stop()
            raise HTTPException(
                status_code=502,
                detail=f"Session stopped, but Motif did not stop recording: {exc}",
            ) from exc
        return JSONResponse({**manager.status(), "finished": finished})

    @app.get("/api/model")
    def get_model() -> JSONResponse:
        return JSONResponse(manager.model_status())

    @app.post("/api/model")
    def post_model(body: _ModelBody) -> JSONResponse:
        try:
            manager.set_model(
                ModelSettings(
                    os.path.expanduser(body.path), body.conf, body.imgsz, body.device
                )
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except LehnsherrError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(manager.model_status())

    @app.post("/api/files/dialog")
    def file_dialog(request: Request, body: _FileDialogBody) -> JSONResponse:
        """Open the desktop's file dialog; loopback clients only."""
        from lehnsherr.folder_dialog import choose_file

        client = request.client.host if request.client else None
        if client not in LOOPBACK_HOSTS:
            raise HTTPException(
                status_code=409,
                detail="A file dialog would open on the machine running lehnsherr, "
                "not the one you are browsing from — type the path instead.",
            )
        try:
            chosen = choose_file(
                body.path or None, save=body.mode == "save", title=body.title
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return JSONResponse({"path": chosen, "cancelled": chosen is None})

    def _view_state() -> dict[str, Any]:
        return {
            "show_tracks": view.show_tracks,
            "show_unconfirmed": view.show_unconfirmed,
            "show_zone": view.show_zone,
            "highlight_zone": view.highlight_zone,
        }

    @app.get("/api/view")
    def get_view() -> JSONResponse:
        return JSONResponse(_view_state())

    @app.put("/api/view")
    def put_view(body: _ViewBody) -> JSONResponse:
        for k, v in body.model_dump().items():
            if v is not None or (k == "highlight_zone" and k in body.model_fields_set):
                setattr(view, k, v)
        return JSONResponse(_view_state())

    def _alert_call(action: Callable[[Any], None]) -> JSONResponse:
        try:
            action(alert)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(alert.describe())

    @app.get("/api/alert")
    def get_alert() -> JSONResponse:
        return _alert_call(lambda a: None)

    @app.put("/api/alert")
    def put_alert(body: _AlertBody) -> JSONResponse:
        changes = {k: v for k, v in body.model_dump().items() if v is not None}
        return _alert_call(lambda a: a.update(changes))

    @app.put("/api/alert/zones")
    def put_zones(body: _ZonesBody) -> JSONResponse:
        return _alert_call(lambda a: a.set_zones(body.zones))

    @app.delete("/api/alert/zones/{index}")
    def delete_zone(index: int) -> JSONResponse:
        return _alert_call(lambda a: a.remove_zone(index))

    @app.post("/api/alert/rearm")
    def rearm() -> JSONResponse:
        return _alert_call(lambda a: a.rearm())

    @app.post("/api/alert/save")
    def alert_save(body: _FileBody) -> JSONResponse:
        return _alert_call(lambda a: a.save(body.path))

    @app.post("/api/alert/load")
    def alert_load(body: _FileBody) -> JSONResponse:
        return _alert_call(lambda a: a.load(body.path))

    @app.put("/api/area/zone")
    def put_area(body: _ZoneBody) -> JSONResponse:
        return _alert_call(lambda a: a.set_track_zone(body.zone))

    @app.post("/api/area/save")
    def area_save(body: _FileBody) -> JSONResponse:
        return _alert_call(lambda a: a.save_track_zone(body.path))

    @app.post("/api/area/load")
    def area_load(body: _FileBody) -> JSONResponse:
        return _alert_call(lambda a: a.load_track_zone(body.path))

    @app.get("/video.mjpg")
    def video() -> StreamingResponse:
        subscription = view.open_subscription()

        def stream() -> Any:
            try:
                yield from view.jpeg_frames(subscription)
            finally:
                subscription.release()

        return StreamingResponse(
            stream(),
            media_type="multipart/x-mixed-replace; boundary=lehnsherrframe",
            background=BackgroundTask(subscription.release),
        )

    @app.get("/api/snapshot.png")
    def snapshot(timeout: float = 5.0) -> Response:
        try:
            png = view.snapshot_png(timeout=timeout)
        except TimeoutError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return Response(content=png, media_type="image/png")

    return app


def bind_port(
    host: str, port: int | None, *, start: int = DEFAULT_PORT
) -> tuple[Any, int]:
    """Bind the page's socket here, so a taken port raises in this thread.

    No *port*: *start*, or the next free one above it (as yoto live).  An
    explicit port is never second-guessed: taken means ``OSError``.
    """
    import socket

    family = socket.AF_INET6 if host and ":" in host else socket.AF_INET
    tries = [port] if port is not None else range(start, start + PORT_SEARCH)
    for p in tries:
        sock = socket.socket(family=family)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, p))
            sock.set_inheritable(True)
            return sock, p
        except OSError:
            sock.close()
            if port is not None or p == tries[-1]:
                raise
    raise OSError("no free port")


def _token_file(explicit: str | None) -> str:
    if explicit:
        return explicit
    for f in LIVE_ALERT_TOKEN_FILES:
        if os.path.isfile(os.path.expanduser(f)):
            return os.path.expanduser(f)
    return os.path.expanduser(LIVE_ALERT_TOKEN_FILES[0])


def serve(args: Any) -> int:
    """``lehnsherr run``: build everything, serve the page, wait for Ctrl+C."""
    import uvicorn

    from lehnsherr.alert import AlertController
    from lehnsherr.detect import ModelSettings
    from lehnsherr.manager import SessionManager, load_state
    from lehnsherr.view import ViewSink

    alert = AlertController(_token_file(args.slack_token_file))
    if getattr(args, "track_zone", None):
        alert.load_track_zone(args.track_zone)
    if args.zone:
        alert.load(args.zone)
    view = ViewSink(scale=2, quality=VIEW_JPEG_QUALITY, max_fps=VIEW_MAX_FPS)
    view.alert = alert
    events = args.events_csv or os.path.expanduser("~/lehnsherr_events.csv")
    manager = SessionManager(
        view,
        alert,
        api_key_file=args.api_key_file,
        events_csv=events,
        output_dir=getattr(args, "output_dir", None),
        save_tracking=getattr(args, "save_tracking", True),
        replay_speed=getattr(args, "replay_speed", 1.0),
        replay_loop=getattr(args, "replay_loop", False),
        recordings_root=getattr(args, "recordings_root", None),
        recording_codec=getattr(args, "recording_codec", None),
    )

    model = args.model or (load_state().get("model") or {}).get("path")
    if model:
        try:
            manager.set_model(ModelSettings(model, args.conf, args.imgsz, args.device))
            print(f"Model: {model} on {manager.detector.device}")
        except LehnsherrError as exc:
            print(f"Model not loaded: {exc}")
    if args.source:
        try:
            manager.start(args.source)
        except Exception as exc:  # noqa: BLE001 - the page can retry
            print(f"Could not start {args.source}: {exc}")

    app = build_app(manager, view, alert)
    try:
        sock, port = bind_port(args.host, args.port)
    except OSError as exc:
        manager.stop()
        alert.shutdown()
        view.shutdown()
        print(f"Error: cannot serve on {args.host}:{args.port}: {exc}")
        return 2
    config = uvicorn.Config(app, host=args.host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [sock]},
        name="lehnsherr-server",
        daemon=True,
    )
    thread.start()
    print(f"Live view at http://{args.host}:{port}")
    if args.host in LOOPBACK_HOSTS:
        print(f"  Remote box? forward it:  ssh -L {port}:localhost:{port} <host>")
    if manager.save_tracking:
        where = manager.output_dir or (
            f"{manager.recordings_root}/<year>/<host>/<serial>/<recording>"
            if manager.recordings_root
            else "next to the Motif recording"
        )
        print(f"  Tracking saved to {where} (tracking/raw_data/)")
    else:
        print(f"  Tracking not saved; alert log: {events}")
    if args.host not in LOOPBACK_HOSTS:
        print("  WARNING: the page is unauthenticated and streams the camera.")
    stopping = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    while not stopping.is_set() and thread.is_alive():
        time.sleep(0.2)
    manager.stop()
    left = manager.still_recording
    if left:
        print(
            f"WARNING: Motif is still recording {left}.  Only the page's Stop "
            "button stops a recording: restart lehnsherr and press Stop, or "
            "stop it in the Motif interface."
        )
    alert.shutdown()
    view.shutdown()
    server.should_exit = True
    return 0
