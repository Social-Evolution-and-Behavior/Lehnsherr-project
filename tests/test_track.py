from __future__ import annotations

from lehnsherr.sinks import Ant
from lehnsherr.track import Tracker, TrackSettings
from lehnsherr.zone import Zone


def ant(x, y, heading=90.0):
    return Ant(x, y, 34.0, 12.0, 0.0, heading, 0.9)


def run(frames, zone=None, settings=None):
    tr = Tracker(settings or TrackSettings())
    out = []
    for i, ants in enumerate(frames):
        out.append(tr.update(i, ants, zone))
    return out


def test_straight_walker_confirms_on_frame_5():
    out = run([[ant(100 + 5 * i, 100)] for i in range(8)])
    confirmed = [any(t.confirmed for t in ts) for ts in out]
    assert confirmed == [False, False, False, False, True, True, True, True]
    assert len({t.id for ts in out for t in ts}) == 1


def test_flicker_never_confirms():
    frames = [[ant(300, 300)] if i % 2 else [] for i in range(40)]
    out = run(frames)
    assert not any(t.confirmed for ts in out for t in ts)


def test_gap_within_max_misses_keeps_id():
    frames = [[ant(100 + 5 * i, 100)] for i in range(6)]
    frames += [[] for _ in range(3)]
    frames += [[ant(100 + 5 * i, 100)] for i in range(9, 12)]
    out = run(frames)
    ids = {t.id for ts in out for t in ts}
    assert len(ids) == 1
    assert out[-1][0].confirmed


def test_gap_beyond_max_misses_new_id():
    frames = [[ant(100 + 5 * i, 100)] for i in range(6)]
    frames += [[] for _ in range(6)]
    frames += [[ant(100 + 5 * i, 100)] for i in range(12, 14)]
    out = run(frames)
    assert out[-1][0].id != out[0][0].id
    assert not out[-1][0].confirmed


def test_crossing_keeps_two_tracks():
    frames = []
    for i in range(30):
        frames.append(
            [ant(100 + 6 * i, 100 + 6 * i, 135.0), ant(100 + 6 * i, 274 - 6 * i, 45.0)]
        )
    out = run(frames)
    for ts in out[5:]:
        assert sum(t.confirmed for t in ts) == 2
    assert len({t.id for ts in out for t in ts if t.confirmed}) == 2


def test_seen_outside_latches():
    zone = Zone("rect", ((200.0, 0.0), (400.0, 400.0)))
    out = run([[ant(150 + 10 * i, 100)] for i in range(15)], zone=zone)
    assert not out[0][0].seen_outside or out[0][0].x < 200
    assert out[0][0].seen_outside
    assert out[-1][0].x > 200 and out[-1][0].seen_outside


def test_born_inside_not_seen_outside():
    zone = Zone("rect", ((0.0, 0.0), (400.0, 400.0)))
    out = run([[ant(100 + 2 * i, 100)] for i in range(10)], zone=zone)
    assert out[-1][0].confirmed and not out[-1][0].seen_outside
