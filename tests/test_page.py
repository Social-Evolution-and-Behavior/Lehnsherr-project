"""The page's script, executed under node against a DOM shim."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_STATIC = Path(__file__).resolve().parents[1] / "src" / "lehnsherr" / "static"
_PROBE = Path(__file__).resolve().parent / "js" / "dom_probe.js"

node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")


def _click(control, *, dialog="ok", status="idle", script=""):
    out = subprocess.run(
        [str(node), str(_PROBE), str(_STATIC), control, dialog, status, script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 0, f"probe failed: {out.stderr}"
    return json.loads(out.stdout)


def test_the_page_script_runs_without_error():
    r = _click("rescan-btn")
    assert r["loadError"] is None, r["loadError"]
    assert r["missingIds"] == []
    assert r["errorLine"] in (None, ""), r["errorLine"]


def test_status_model_and_events_render():
    r = _click("rescan-btn")
    assert "confirmed ants" in r["counters"] and "01:01:01" in r["counters"]
    assert "cuda:0" in r["modelInfo"]
    assert any("track 7" in e for e in r["events"]), r["events"]


def test_model_panel_locked_while_running():
    assert _click("rescan-btn", status="running")["modelLocked"] is True
    assert _click("rescan-btn")["modelLocked"] is False


@pytest.mark.parametrize(
    ("control", "endpoint"),
    [
        ("rescan-btn", "/api/sources/rescan"),
        ("model-load-btn", "/api/model"),
        ("model-browse-btn", "/api/files/dialog"),
        ("alert-rearm-btn", "/api/alert/rearm"),
        ("alert-save-btn", "/api/alert/save"),
        ("alert-load-btn", "/api/alert/load"),
        ("alert-clear-btn", "/api/alert/zones"),
        ("area-clear-btn", "/api/area/zone"),
        ("area-save-btn", "/api/area/save"),
        ("area-load-btn", "/api/area/load"),
    ],
)
def test_a_control_issues_the_request_it_promises(control, endpoint):
    r = _click(control)
    assert r["found"], f"#{control} is missing from index.html"
    assert r["listeners"] >= 1, f"#{control} has no click handler"
    assert r["clickError"] is None, r["clickError"]
    urls = [q["url"] for q in r["requests"]]
    assert any(u.startswith(endpoint) for u in urls), (control, urls)


def test_record_without_a_camera_says_so():
    r = _click("rec-btn")
    assert "camera" in r["errorLine"].lower()


def test_fullscreen_enlarges_the_video_only():
    r = _click("fullscreen-btn")
    assert r["fullscreenId"] == "video-wrap" and r["requests"] == []


def test_zone_click_maps_to_full_resolution():
    r = _click("alert-draw-btn", script="zone")
    puts = [q for q in r["requests"] if q["url"] == "/api/alert/zones"]
    assert len(puts) == 1, r["requests"]
    assert puts[0]["body"] == {
        "zones": [{"shape": "rect", "points": [[200, 100], [600, 300]]}]
    }


def test_an_ellipse_from_four_clicks():
    r = _click("alert-draw-btn", script="ellipse")
    assert r["overlay"].count("<circle") == 4
    puts = [q for q in r["requests"] if q["url"] == "/api/alert/zones"]
    assert puts and puts[0]["body"]["zones"][-1]["shape"] == "ellipse"


def test_tracking_area_drawn_from_its_own_panel():
    r = _click("area-draw-btn", script="ellipse")
    puts = [q for q in r["requests"] if q["url"].endswith("/zone")]
    assert [q["url"] for q in puts] == ["/api/area/zone"], r["requests"]
    assert puts[0]["body"]["zone"]["shape"] == "ellipse"


def _starts(r):
    return [q["body"] for q in r["requests"] if q["url"] == "/api/session/start"]


def test_picking_a_camera_starts_its_preview_without_saving():
    r = _click("", script="pick")
    assert r["camFound"]
    assert _starts(r) == [
        {"source": "motif://h/1", "save_tracking": False, "replace": True}
    ], r["requests"]


def test_a_typed_video_is_previewed_too():
    r = _click("preview-btn", script="typed")
    assert _starts(r) == [
        {"source": "/tmp/v.avi", "save_tracking": False, "replace": True}
    ], r["requests"]


def test_record_sends_the_experiment_settings():
    r = _click("", script="pickrec")
    assert _starts(r) == [
        {
            "source": "motif://h/1",
            "replace": True,
            "record": True,
            "name": "exp1",
            "duration": "01:00:00",
            "codec": "lq",
            "save_tracking": True,
            "output_dir": "/tmp/out",
        }
    ], r["requests"]


def test_record_turns_into_stop_while_recording():
    assert "Record" in _click("", status="idle")["recLabel"]
    assert "Stop" in _click("", status="recording")["recLabel"]


def test_stop_ends_the_recording_then_goes_back_to_the_preview():
    r = _click("rec-btn", status="recording")
    urls = [q["url"] for q in r["requests"] if q["method"] == "POST"]
    assert urls == ["/api/session/stop", "/api/session/start"], r["requests"]
    assert _starts(r)[0]["save_tracking"] is False


def test_alert_draw_adds_a_zone_to_the_list():
    r = _click("alert-draw-btn", script="zone")
    puts = [q for q in r["requests"] if q["url"] == "/api/alert/zones"]
    assert puts and len(puts[0]["body"]["zones"]) == 1, r["requests"]


def test_each_alert_zone_has_its_own_delete_button():
    r = _click("", script="zonedel")
    assert r["delFound"], "no × for alert zone 2"
    dels = [q for q in r["requests"] if q["method"] == "DELETE"]
    assert [q["url"] for q in dels] == ["/api/alert/zones/1"]


def test_hovering_a_zone_row_highlights_it():
    r = _click("", script="zonehover")
    views = [q["body"] for q in r["requests"] if q["url"] == "/api/view"]
    assert views == [{"highlight_zone": 1}, {"highlight_zone": None}]


def test_a_source_that_sends_nothing_is_shown_on_the_page():
    r = _click("rescan-btn", status="nosource")
    assert "No frame from motif://h/1" in r["sourceNow"], r["sourceNow"]


def test_a_recording_is_shown_on_the_page():
    r = _click("rescan-btn", status="recording")
    assert "Recording: /mnt/DATA/1/exp1_20261221/000000.mp4" in r["sourceNow"]
