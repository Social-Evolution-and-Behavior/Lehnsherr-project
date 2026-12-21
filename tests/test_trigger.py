from __future__ import annotations

from lehnsherr.alert import AlertController
from lehnsherr.sinks import Ant, FrameResult
from lehnsherr.track import Tracker
from lehnsherr.trigger import TrackSink

ZONE = {"shape": "rect", "points": [[200, 0], [400, 400]]}
FPS = 8.6


class FakeSender:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def start(self):
        pass

    def reload_token(self):
        pass

    def status(self):
        return {"pending": 0}

    def send(self, channel, text):
        if self.fail:
            raise RuntimeError("slack down")
        self.sent.append(text)
        return True

    def close(self):
        pass


def ant(x, y):
    return Ant(x, y, 34.0, 12.0, 0.0, 90.0, 0.9)


def make(tmp_path, fail=False, dwell=1.0):
    sender = FakeSender(fail)
    c = AlertController("/nonexistent", sender=sender)
    c.set_zone(ZONE)
    c.update({"enabled": True, "channel": "#t", "dwell_s": dwell})
    ts = TrackSink(Tracker(), lambda: c.zone)
    sink = c.begin_session(
        replay=True, csv_path=str(tmp_path / "ev.csv"), recording=None, estimator=ts
    )
    return c, ts, sink, sender


def feed(ts, sink, frames):
    for i, ants in enumerate(frames):
        r = FrameResult(i, i / FPS, ants)
        ts.handle(r)
        sink.handle(r)


def fires(c):
    return [e for e in c.describe()["events"] if e["event"] == "fire"]


def test_confirmed_entry_fires_once(tmp_path):
    c, ts, sink, sender = make(tmp_path)
    feed(ts, sink, [[ant(100 + 8 * i, 100)] for i in range(60)])  # walks in
    assert len(fires(c)) == 1 and len(sender.sent) == 1
    assert "entered the zone" in sender.sent[0]


def test_flicker_never_fires(tmp_path):
    # Bursts of 1-4 frames that cross the border, with a time in zone short
    # enough that only the confirmation rule can stop them.
    c, ts, sink, sender = make(tmp_path, dwell=0.1)
    frames = []
    for i in range(200):
        k = i % 10
        burst = 1 + (i // 10) % 4
        frames.append([ant(185 + 10 * k, 200)] if k < burst else [])
    feed(ts, sink, frames)
    assert fires(c) == []


def test_born_inside_never_fires(tmp_path):
    c, ts, sink, sender = make(tmp_path)
    feed(ts, sink, [[ant(250 + i, 200)] for i in range(100)])
    assert fires(c) == []


def test_rearm_then_fires_again(tmp_path):
    c, ts, sink, sender = make(tmp_path)
    walk_in = [[ant(100 + 8 * i, 100)] for i in range(40)]
    feed(ts, sink, walk_in)
    assert len(fires(c)) == 1
    c.rearm()
    ts.tracker.reset()
    feed(ts, sink, walk_in)
    assert len(fires(c)) == 2


def test_slack_failure_logged(tmp_path):
    c, ts, sink, sender = make(tmp_path, fail=True)
    feed(ts, sink, [[ant(100 + 8 * i, 100)] for i in range(60)])
    ev = fires(c)
    assert len(ev) == 1 and ev[0]["slack"] == "error"
    sink.close()
    rows = (tmp_path / "ev.csv").read_text().splitlines()
    assert rows[0].startswith("utc,frame,event,track")
    assert rows[1].split(",")[2] == "fire" and rows[1].endswith(",error")


def test_handoff_to_static_box_inside_never_fires(tmp_path):
    # C1: a confirmed ant walking just outside the zone loses its box for a
    # frame while a static false box sits just inside, within the gate.
    c, ts, sink, sender = make(tmp_path, dwell=0.5)
    frames = []
    for i in range(30):
        ants = [] if i == 12 else [ant(140 + 2 * i, 100)]  # stays outside (x<200)
        if i >= 12:
            ants.append(ant(205, 100))  # debris just inside, appears at the dropout
        frames.append(ants)
    frames += [[ant(205, 100)] for _ in range(40)]  # the ant has left; debris stays
    feed(ts, sink, frames)
    assert fires(c) == []


def test_redrawn_zone_needs_a_new_crossing(tmp_path):
    # C2: an ant resting outside zone 1 is inside a newly drawn zone 2.
    c, ts, sink, sender = make(tmp_path, dwell=0.5)
    feed(ts, sink, [[ant(100 + (i % 2), 100)] for i in range(20)])  # rests at x~100
    c.set_zone({"shape": "rect", "points": [[50, 50], [150, 150]]})
    feed(ts, sink, [[ant(100 + (i % 2), 100)] for i in range(40)])
    assert fires(c) == []


def test_fires_and_logs_with_slack_disabled(tmp_path):
    # I1: the trigger and its log do not depend on the Slack switch.
    c, ts, sink, sender = make(tmp_path)
    c.update({"enabled": False})
    feed(ts, sink, [[ant(100 + 8 * i, 100)] for i in range(60)])
    ev = fires(c)
    assert len(ev) == 1 and ev[0]["slack"] == "slack off" and sender.sent == []


def test_one_missed_frame_pauses_the_timer(tmp_path):
    # I2: an ant inside, missed every 4th frame, still fires.
    c, ts, sink, sender = make(tmp_path, dwell=1.0)
    frames = [[ant(100 + 10 * i, 100)] for i in range(12)]  # walks in (x>200 at i>=11)
    x = frames[-1][0].x
    frames += [[] if i % 4 == 3 else [ant(x + i, 100)] for i in range(40)]
    feed(ts, sink, frames)
    assert len(fires(c)) == 1


def test_tracker_error_clears_positions():
    # I7
    class Boom:
        def update(self, *a):
            raise RuntimeError("x")

    ts = TrackSink(Boom(), lambda: None)
    ts.tracks = ["stale"]
    try:
        ts.handle(FrameResult(0, 0.0, []))
    except RuntimeError:
        pass
    assert ts.tracks == []


AREA = {"shape": "rect", "points": [[0, 0], [600, 600]]}


def test_alert_zone_must_be_inside_tracking_area():
    import pytest

    c = AlertController("/nonexistent", sender=FakeSender())
    c.set_track_zone({"shape": "rect", "points": [[0, 0], [300, 300]]})
    with pytest.raises(ValueError, match="inside the tracking area"):
        c.set_zone(ZONE)  # 200-400 wide: pokes out
    assert c.zone is None
    c.set_track_zone(AREA)
    c.set_zone(ZONE)
    # A tracking area that would leave the alert zone outside is refused.
    with pytest.raises(ValueError, match="alert zone"):
        c.set_track_zone({"shape": "rect", "points": [[0, 0], [300, 300]]})
    assert c.track_zone.points == ((0.0, 0.0), (600.0, 600.0))
    assert c.describe()["track_zone"]["shape"] == "rect"


def test_ants_outside_tracking_area_are_not_tracked():
    c = AlertController("/nonexistent", sender=FakeSender())
    c.set_track_zone(AREA)
    ts = TrackSink(Tracker(), lambda: c.zone, lambda: c.track_zone)
    for i in range(10):
        ts.handle(FrameResult(i, i / FPS, [ant(100 + 5 * i, 100), ant(900, 900)]))
    xs = [t.x for t in ts.snapshot()]
    assert len(xs) == 1 and xs[0] < 600


def test_tracking_area_file_round_trip(tmp_path):
    c = AlertController("/nonexistent", sender=FakeSender())
    c.note_image_size([1000, 1000])
    c.set_track_zone(AREA)
    c.save_track_zone(str(tmp_path / "area.json"))
    d = AlertController("/nonexistent", sender=FakeSender())
    d.load_track_zone(str(tmp_path / "area.json"))
    assert d.track_zone == c.track_zone
    import pytest

    with pytest.raises(ValueError):
        d.load_track_zone(str(tmp_path / "nope.json"))


TWO = [
    {"shape": "rect", "points": [[200, 0], [300, 400]]},
    {"shape": "rect", "points": [[700, 0], [800, 400]]},
]


def test_several_alert_zones_act_as_one(tmp_path):
    sender = FakeSender()
    c = AlertController("/nonexistent", sender=sender)
    c.set_zones(TWO)
    c.update({"enabled": True, "channel": "#t", "dwell_s": 1.0})
    ts = TrackSink(Tracker(), lambda: c.zone)
    sink = c.begin_session(
        replay=True, csv_path=str(tmp_path / "ev.csv"), recording=None, estimator=ts
    )
    # Walks into the second zone only.
    feed(ts, sink, [[ant(600 + 8 * i, 100)] for i in range(40)])
    assert len(fires(c)) == 1
    assert len(c.describe()["zones"]) == 2


def test_each_alert_zone_must_be_inside_the_area():
    import pytest

    c = AlertController("/nonexistent", sender=FakeSender())
    c.set_track_zone({"shape": "rect", "points": [[0, 0], [500, 500]]})
    with pytest.raises(ValueError, match="inside the tracking area"):
        c.set_zones(TWO)
    assert c.zone is None


def test_zones_file_round_trip_and_old_single_zone_file(tmp_path):
    import json

    c = AlertController("/nonexistent", sender=FakeSender())
    c.set_zones(TWO)
    c.save(str(tmp_path / "z.json"))
    d = AlertController("/nonexistent", sender=FakeSender())
    d.load(str(tmp_path / "z.json"))
    assert d.zone == c.zone
    old = {"version": 1, "zone": ZONE, "settings": {}}
    (tmp_path / "old.json").write_text(json.dumps(old))
    d.load(str(tmp_path / "old.json"))
    assert len(d.describe()["zones"]) == 1


def test_remove_one_alert_zone():
    c = AlertController("/nonexistent", sender=FakeSender())
    a = {"shape": "rect", "points": [[0, 0], [10, 10]]}
    b = {"shape": "rect", "points": [[20, 20], [30, 30]]}
    c.set_zones([a, b])
    c.remove_zone(0)
    assert c.describe()["zones"] == [b]
    try:
        c.remove_zone(4)
    except ValueError as exc:
        assert "no alert zone 4" in str(exc)
    else:
        raise AssertionError("removing a missing zone must refuse")
    c.remove_zone(0)
    assert c.describe()["zones"] == []
