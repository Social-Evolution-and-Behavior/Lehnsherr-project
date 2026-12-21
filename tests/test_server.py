from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from lehnsherr import detect
from lehnsherr.alert import AlertController
from lehnsherr.manager import SessionManager
from lehnsherr.server import build_app
from lehnsherr.view import ViewSink


class FakeSender:
    def start(self):
        pass

    def reload_token(self):
        pass

    def status(self):
        return {"state": "ok", "sent": 0, "failed": 0, "pending": 0}

    def send(self, c, t):
        return True

    def close(self):
        pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("lehnsherr.manager.STATE_FILE", str(tmp_path / "state.json"))
    alert = AlertController("", sender=FakeSender())
    view = ViewSink()
    view.alert = alert
    manager = SessionManager(view, alert)
    app = build_app(manager, view, alert, probe_webcams=False)
    monkeypatch.setattr("lehnsherr.server.discover_sources", lambda **k: [])
    return TestClient(app), manager, tmp_path


def _obb(monkeypatch):
    names = {i: n for i, n in enumerate(detect.HEADING_CLASSES)}
    model = SimpleNamespace(
        task="obb", names=names, predict=lambda img, **k: [SimpleNamespace(obb=None)]
    )
    monkeypatch.setattr(detect, "_load", lambda p: model)


def test_page_and_status(client):
    c, _, _ = client
    assert "lehnsherr" in c.get("/").text
    assert c.get("/api/status").json()["state"] == "idle"
    assert c.get("/api/sources").json() == {"sources": []}


def test_model_endpoint_200_400(client, monkeypatch):
    c, _, tmp = client
    p = tmp / "best.pt"
    p.write_bytes(b"x")
    assert c.post("/api/model", json={"path": str(tmp / "nope.pt")}).status_code == 400
    _obb(monkeypatch)
    r = c.post("/api/model", json={"path": str(p)})
    assert r.status_code == 200 and len(r.json()["classes"]) == 8
    assert (tmp / "state.json").exists()


def test_model_locked_while_running_409(client, monkeypatch):
    c, manager, tmp = client
    monkeypatch.setattr(type(manager), "running", property(lambda self: True))
    p = tmp / "best.pt"
    p.write_bytes(b"x")
    _obb(monkeypatch)
    assert c.post("/api/model", json={"path": str(p)}).status_code == 409


def test_start_without_model_409(client):
    c, _, _ = client
    r = c.post("/api/session/start", json={"source": "/tmp/x.avi"})
    assert r.status_code == 409 and "model" in r.json()["detail"].lower()


def test_view_toggles(client):
    c, _, _ = client
    assert c.get("/api/view").json() == {
        "show_tracks": True,
        "show_unconfirmed": False,
        "show_zone": True,
        "highlight_zone": None,
    }
    r = c.put("/api/view", json={"show_unconfirmed": True})
    assert r.json()["show_unconfirmed"] is True


def test_alert_zone_and_settings(client):
    c, _, tmp = client
    r = c.put(
        "/api/alert/zones",
        json={"zones": [{"shape": "rect", "points": [[0, 0], [10, 10]]}]},
    )
    assert r.status_code == 200 and r.json()["zones"][0]["shape"] == "rect"
    assert c.put("/api/alert", json={"dwell_s": 0}).status_code == 400
    assert (
        c.put("/api/alert", json={"dwell_s": 2.5}).json()["settings"]["dwell_s"] == 2.5
    )
    f = tmp / "z.json"
    assert c.post("/api/alert/save", json={"path": str(f)}).status_code == 200
    assert c.post("/api/alert/load", json={"path": str(f)}).status_code == 200


def test_tracking_area_endpoints(client):
    c, _, tmp = client
    area = {"shape": "rect", "points": [[0, 0], [100, 100]]}
    r = c.put("/api/area/zone", json={"zone": area})
    assert r.status_code == 200 and r.json()["track_zone"]["shape"] == "rect"
    out = {"shape": "rect", "points": [[50, 50], [200, 200]]}
    assert c.put("/api/alert/zones", json={"zones": [out]}).status_code == 400
    f = tmp / "a.json"
    assert c.post("/api/area/save", json={"path": str(f)}).status_code == 200
    assert c.post("/api/area/load", json={"path": str(f)}).status_code == 200
    assert c.put("/api/area/zone", json={"zone": None}).json()["track_zone"] is None


def _a_video(path, n=5):
    import cv2
    import numpy as np

    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8.6, (64, 48))
    for _ in range(n):
        w.write(np.zeros((48, 64, 3), np.uint8))
    w.release()


def test_start_needs_an_output_dir_unless_not_saving(client, monkeypatch):
    import time

    c, manager, tmp = client
    _obb(monkeypatch)
    assert c.post("/api/model", json={"path": __file__}).status_code == 200
    _a_video(tmp / "v.mp4")
    r = c.post("/api/session/start", json={"source": str(tmp / "v.mp4")})
    assert r.status_code == 400 and "--output-dir" in r.json()["detail"]
    r = c.post(
        "/api/session/start",
        json={"source": str(tmp / "v.mp4"), "output_dir": str(tmp / "out")},
    )
    assert r.status_code == 200
    raw = tmp / "out" / "tracking" / "raw_data"
    assert r.json()["output"].startswith(str(raw))
    for _ in range(100):
        if not manager.running:
            break
        time.sleep(0.05)
    names = sorted(p.name for p in raw.iterdir())
    assert names[0].startswith("live_") and names[0].endswith("_events.csv")
    assert names[1].endswith("_tracks.csv")
    r = c.post(
        "/api/session/start",
        json={"source": str(tmp / "v.mp4"), "save_tracking": False},
    )
    assert r.status_code == 200 and r.json()["output"] is None


def test_port_default_moves_up_explicit_fails():
    import socket

    from lehnsherr.server import bind_port

    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    port = taken.getsockname()[1]
    s, got = bind_port("127.0.0.1", None, start=port)
    assert got > port
    s.close()
    with pytest.raises(OSError):
        bind_port("127.0.0.1", port)
    taken.close()


def test_delete_one_zone_and_highlight_routes(client):
    c, _, _ = client
    a = {"shape": "rect", "points": [[0, 0], [10, 10]]}
    b = {"shape": "rect", "points": [[20, 20], [30, 30]]}
    c.put("/api/alert/zones", json={"zones": [a, b]})
    assert c.delete("/api/alert/zones/1").json()["zones"] == [a]
    assert c.delete("/api/alert/zones/7").status_code == 400
    assert c.put("/api/view", json={"highlight_zone": 0}).json()["highlight_zone"] == 0
    assert (
        c.put("/api/view", json={"highlight_zone": None}).json()["highlight_zone"]
        is None
    )


def test_status_reports_the_source_problem(client):
    c, manager, _ = client
    assert c.get("/api/status").json()["source_problem"] is None
    manager._on_source_problem("No frame from motif://h/1 in 10 s")
    assert "No frame" in c.get("/api/status").json()["source_problem"]
    manager._on_source_problem(None)
    assert c.get("/api/status").json()["source_problem"] is None


class _Motif:
    """A Motif camera: records when told, until told to stop."""

    def __init__(self):
        self.filename = None
        self.calls = []

    def call(self, endpoint, **kw):
        self.calls.append(endpoint)
        if endpoint.endswith("/recording/start"):
            self.started_with = kw
            # Motif reports the recording's folder, not a file.
            self.filename = f"/mnt/DATA/7/{kw.get('filename', 'x')}_20261221"
        elif endpoint.endswith("/recording/stop"):
            self.filename = None
        return {"camera_info": {"filename": self.filename}}


class _Cam:
    describe = "cam"

    def open(self):
        pass

    def read(self):
        import time

        import numpy as np

        from lehnsherr.sources import LiveFrame

        time.sleep(0.01)
        self.n = getattr(self, "n", -1) + 1
        return LiveFrame(np.zeros((8, 8, 3), np.uint8), self.n, time.time())

    def close(self):
        pass


@pytest.fixture
def motif_cam(client, monkeypatch):
    c, manager, tmp = client
    _obb(monkeypatch)
    assert c.post("/api/model", json={"path": __file__}).status_code == 200
    cam = _Motif()
    monkeypatch.setattr("lehnsherr.motif.resolve_api_key", lambda h, f=None: "k")
    monkeypatch.setattr("lehnsherr.motif.connect", lambda h, k: cam)
    monkeypatch.setattr("lehnsherr.sources.parse_source", lambda s, **k: _Cam())
    (tmp / "share").mkdir()
    manager.recordings_root = str(tmp / "share")
    return c, manager, tmp, cam


def test_record_starts_motif_and_tracks_go_to_the_share(motif_cam):
    import datetime

    c, manager, tmp, cam = motif_cam
    r = c.post(
        "/api/session/start",
        json={
            "source": "motif://hrs/7",
            "record": True,
            "name": "exp",
            "duration": "01:00:00",
        },
    )
    assert r.status_code == 200, r.json()
    st = r.json()
    assert st["recording"] == "/mnt/DATA/7/exp_20261221"
    year = datetime.date.today().year
    assert st["output"] == str(
        tmp
        / "share"
        / str(year)
        / "hrs"
        / "7"
        / "exp_20261221"
        / "tracking"
        / "raw_data"
    )
    # Ctrl-C / shutdown stops the session, never the recording.
    manager.stop()
    assert cam.filename is not None


def test_the_stop_button_also_stops_the_recording(motif_cam):
    c, manager, tmp, cam = motif_cam
    c.post("/api/session/start", json={"source": "motif://hrs/7", "record": True})
    assert cam.filename
    c.post("/api/session/stop")
    assert cam.filename is None and not manager.running


def test_a_bad_duration_starts_nothing(motif_cam):
    c, manager, tmp, cam = motif_cam
    r = c.post(
        "/api/session/start",
        json={"source": "motif://hrs/7", "record": True, "duration": "1h"},
    )
    assert r.status_code == 400 and "hh:mm:ss" in r.json()["detail"]
    assert cam.calls == [] and not manager.running


def test_a_camera_switch_replaces_the_preview(motif_cam):
    c, manager, tmp, cam = motif_cam
    assert (
        c.post(
            "/api/session/start",
            json={"source": "motif://hrs/7", "save_tracking": False},
        ).status_code
        == 200
    )
    r = c.post(
        "/api/session/start", json={"source": "motif://hrs/8", "save_tracking": False}
    )
    assert r.status_code == 409
    r = c.post(
        "/api/session/start",
        json={"source": "motif://hrs/8", "save_tracking": False, "replace": True},
    )
    assert r.status_code == 200 and r.json()["source"] == "motif://hrs/8"
    assert not [e for e in cam.calls if "/recording/" in e]  # never starts/stops


def test_record_from_the_preview_and_no_switch_while_recording(motif_cam):
    c, manager, tmp, cam = motif_cam
    c.post(
        "/api/session/start", json={"source": "motif://hrs/7", "save_tracking": False}
    )
    r = c.post(
        "/api/session/start",
        json={
            "source": "motif://hrs/7",
            "record": True,
            "codec": "lq",
            "replace": True,
        },
    )
    assert r.status_code == 200 and r.json()["recording"]
    assert cam.started_with == {"codec": "lq"}
    r = c.post(
        "/api/session/start",
        json={"source": "motif://hrs/8", "save_tracking": False, "replace": True},
    )
    assert r.status_code == 409 and "Stop" in r.json()["detail"]
    assert manager.running and cam.filename


def test_session_ends_when_motif_stops_recording(motif_cam, monkeypatch):
    import time

    monkeypatch.setattr("lehnsherr.manager.RECORDING_POLL_S", 0.05)
    c, manager, tmp, cam = motif_cam
    c.post("/api/session/start", json={"source": "motif://hrs/7", "record": True})
    cam.filename = None  # the duration ran out on Motif's side
    for _ in range(100):
        if not manager.running:
            break
        time.sleep(0.05)
    assert not manager.running
