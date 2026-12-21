"""Zone shapes, watch list parsing and the dwell state machine (pure code)."""

from __future__ import annotations

from typing import NamedTuple

import pytest

from lehnsherr.zone import AlertSettings, DwellAlert, Fire, Zone


class Pos(NamedTuple):
    x: float
    y: float
    source: str
    age_s: float = 0.0
    unambiguous: bool = False
    box_conf: float | None = None


RECT = Zone("rect", ((100.0, 100.0), (200.0, 200.0)))
IN = (150.0, 150.0)
OUT = (500.0, 500.0)


def dec(xy=IN):
    return Pos(xy[0], xy[1], "track")


def pred(xy=IN):
    return Pos(xy[0], xy[1], "predicted", 0.3)


def settings(**kw):
    kw.setdefault("dwell_s", 2.0)  # the values below were worked out for 2 s
    return AlertSettings.defaults()._replace(enabled=True, **kw)


def run(alert, frames, zone=RECT, st=None, confs=None):
    """frames: list of position dicts, 10 fps.  Returns {frame: Fire}."""
    st = st or settings()
    fires = {}
    for i, pos in enumerate(frames):
        c = confs[i] if confs else ()
        f = alert.step(i, i / 10, pos, c, zone, st)
        if f is not None:
            fires[i] = f
    return fires


def test_rect_ellipse_polygon_contains():
    assert RECT.contains(150, 150)
    assert RECT.contains(100, 200)
    assert not RECT.contains(99.9, 150)
    flipped = Zone("rect", ((200.0, 200.0), (100.0, 100.0)))
    assert flipped.contains(150, 150)
    ell = Zone("ellipse", ((0.0, 0.0), (100.0, 50.0)))
    assert ell.contains(50, 25)
    assert ell.contains(100, 25)
    assert not ell.contains(95, 5)
    assert not Zone("ellipse", ((0.0, 0.0), (0.0, 50.0))).contains(0, 25)
    # concave "C": notch cut out of the right side
    poly = Zone(
        "polygon",
        ((0, 0), (10, 0), (10, 3), (4, 3), (4, 7), (10, 7), (10, 10), (0, 10)),
    )
    assert poly.contains(2, 5)
    assert poly.contains(8, 1)
    assert not poly.contains(8, 5)
    assert not poly.contains(12, 5)


def test_zone_from_dict_rejects_bad_input():
    ok = Zone.from_dict({"shape": "rect", "points": [[0, 0], [5, 5]]})
    assert ok.points == ((0.0, 0.0), (5.0, 5.0))
    assert Zone.from_dict(ok.to_dict()) == ok
    for bad in (
        {"shape": "star", "points": [[0, 0], [1, 1]]},
        {"shape": "rect", "points": [[0, 0]]},
        {"shape": "polygon", "points": [[0, 0], [1, 1]]},
        {"shape": "rect", "points": [[0, float("nan")], [1, 1]]},
        {"shape": "rect"},
        "nope",
    ):
        with pytest.raises(ValueError):
            Zone.from_dict(bad)


def test_decoded_dwell_fires_after_x_seconds():
    fires = run(DwellAlert(), [{"7": dec()}] * 40)
    assert list(fires) == [20]
    f = fires[20]
    assert isinstance(f, Fire)
    assert f.tag == "7" and f.source == "track" and f.frame == 20
    assert f.dwell_s == pytest.approx(2.0)


def test_leaving_resets():
    frames = [{"7": dec()}] * 15 + [{"7": dec(OUT)}] + [{"7": dec()}] * 15
    assert run(DwellAlert(), frames) == {}
    frames = [{"7": dec()}] * 15 + [{}] + [{"7": dec()}] * 25
    assert list(run(DwellAlert(), frames)) == [35]


def test_tie_goes_to_lowest_id():
    fires = run(DwellAlert(), [{"12": dec(), "9": dec(), "100": dec()}] * 25)
    assert fires[20].tag == "9"


def test_manual_stays_fired_until_rearm():
    a = DwellAlert()
    fires = run(a, [{"7": dec()}] * 40 + [{}] * 400)
    assert list(fires) == [20]
    assert not a.armed
    a.rearm()
    assert a.armed
    again = [{"7": dec()}] * 25
    f = a.step(1000, 100.0, again[0], (), RECT, settings())
    assert f is None
    for i in range(1, 25):
        f = a.step(1000 + i, 100.0 + i / 10, again[i], (), RECT, settings())
        if f:
            break
    assert f is not None and f.frame == 1020


def test_auto_rearms_after_empty():
    st = settings(rearm="auto", rearm_empty_s=30.0)
    a = DwellAlert()
    frames = [{"7": dec()}] * 25 + [{}] * 400
    run(a, frames, st=st)
    assert a.armed
    a = DwellAlert()
    seen = None
    for i, pos in enumerate(frames):
        a.step(i, i / 10, pos, (), RECT, st)
        if i > 20 and a.armed and seen is None:
            seen = i
    # fired at 20, first empty frame 25 (t=2.5), re-arm at t=32.5 -> 325
    assert seen == 325


def test_auto_does_not_rearm_while_occupied():
    st = settings(rearm="auto", rearm_empty_s=30.0)
    a = DwellAlert()
    run(a, [{"7": dec()}] * 1000, st=st)
    assert not a.armed
    a = DwellAlert()
    run(a, [{"7": dec()}] * 25 + [{"7": pred()}] * 500, st=st)
    assert not a.armed


def test_undecoded_box_keeps_zone_occupied_for_rearm():
    st = settings(rearm="auto", rearm_empty_s=30.0)
    frames = [{"7": dec()}] * 25 + [{}] * 400
    a = DwellAlert()
    run(a, frames, st=st, confs=[()] * 25 + [(0.35,)] * 400)
    assert not a.armed
    a = DwellAlert()
    run(a, frames, st=st, confs=[()] * 25 + [(0.2,)] * 400)
    assert a.armed


def test_reset_timers_clears_progress():
    a = DwellAlert()
    st = settings()
    for i in range(15):
        a.step(i, i / 10, {"7": dec()}, (), RECT, st)
    assert a.timers["7"] > 1.0
    a.reset_timers()
    assert not a.timers
    assert a.armed


def test_stalled_feed_adds_at_most_max_step():
    a = DwellAlert()
    st = settings()
    a.step(0, 0.0, {"7": dec()}, (), RECT, st)
    assert a.step(1, 60.0, {"7": dec()}, (), RECT, st) is None
    assert a.timers["7"] == pytest.approx(0.5)


def test_an_ellipse_from_four_edge_points_is_fitted_exactly():
    import math

    pts = [
        [500 + 300 * math.cos(t), 400 + 200 * math.sin(t)] for t in (0.3, 1.9, 3.5, 5)
    ]
    z = Zone.from_dict({"shape": "ellipse", "points": pts})
    (xa, ya), (xb, yb) = z.points
    assert (xa, ya, xb, yb) == pytest.approx((200, 200, 800, 600))
    # Stored as corners, so a saved zone reloads unchanged.
    assert Zone.from_dict(z.to_dict()) == z
    assert z.contains(500, 400) and not z.contains(790, 590)


def test_a_circle_from_many_noisy_clicks_is_a_close_fit():
    import math
    import random

    rng = random.Random(3)
    pts = [
        [
            600 + 150 * math.cos(t) + rng.gauss(0, 2),
            300 + 150 * math.sin(t) + rng.gauss(0, 2),
        ]
        for t in [i * 0.7 for i in range(9)]
    ]
    (xa, ya), (xb, yb) = Zone.from_dict({"shape": "ellipse", "points": pts}).points
    assert (xa + xb) / 2 == pytest.approx(600, abs=3)
    assert (yb - ya) / 2 == pytest.approx(150, abs=3)


def test_an_ellipse_needs_four_points_spread_around_it():
    for pts in (
        [[0, 0], [10, 0], [5, 8]],  # three is not enough
        [[0, 0], [1, 1], [2, 2], [3, 3]],  # on a line
        [[5, 5]] * 4,  # all one place
    ):
        with pytest.raises(ValueError):
            Zone.from_dict({"shape": "ellipse", "points": pts})


def clf(xy=IN):
    return Pos(xy[0], xy[1], "classified")


def test_settings_validated():
    s = AlertSettings.defaults()
    assert s.rearm == "manual" and not s.enabled
    n = s.validated({"dwell_s": 5, "enabled": True})
    assert n.dwell_s == 5 and n.enabled
    for bad in ({"dwell_s": 0}, {"rearm": "x"}, {"enabled": 1}, {"nope": 1}):
        with pytest.raises(ValueError):
            s.validated(bad)


def test_zone_inside_another():
    from lehnsherr.zone import Zone

    dish = Zone.from_dict({"shape": "ellipse", "points": [[0, 0], [1000, 800]]})
    small = Zone.from_dict({"shape": "rect", "points": [[400, 300], [600, 500]]})
    corner = Zone.from_dict({"shape": "rect", "points": [[0, 0], [100, 100]]})
    assert small.inside(dish)
    assert not corner.inside(dish)  # the rectangle's corner pokes out
    assert not dish.inside(small)
    # A polygon edge leaving a concave area between two inside vertices.
    u = Zone.from_dict(
        {
            "shape": "polygon",
            "points": [
                [0, 0],
                [300, 0],
                [300, 300],
                [200, 300],
                [200, 100],
                [100, 100],
                [100, 300],
                [0, 300],
            ],
        }
    )
    bridge = Zone.from_dict(
        {"shape": "polygon", "points": [[50, 250], [250, 250], [250, 280], [50, 280]]}
    )
    assert not bridge.inside(u)
