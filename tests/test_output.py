from __future__ import annotations

import csv
import os

import pytest

from lehnsherr.exceptions import LiveSessionError
from lehnsherr.output import TrackWriter, resolve_output_dirs
from lehnsherr.sinks import Ant
from lehnsherr.track import Track


def test_recording_lands_next_to_the_video(tmp_path):
    rec = str(tmp_path / "exp_cam_0" / "000000.mp4")
    p = resolve_output_dirs(rec, None, save_tracking=True)
    assert p.raw_dir == str(tmp_path / "exp_cam_0" / "tracking" / "raw_data")
    assert p.stem == "000000"
    assert p.tracks_csv.endswith("000000_tracks.csv")
    assert p.events_csv.endswith("000000_events.csv")


def test_output_dir_wins_with_a_folder_per_recording(tmp_path):
    rec = "/mnt/motif/exp_cam_0/000000.mp4"
    p = resolve_output_dirs(rec, str(tmp_path), save_tracking=True)
    assert p.raw_dir == str(tmp_path / "000000" / "tracking" / "raw_data")


def test_no_recording_needs_output_dir(tmp_path):
    p = resolve_output_dirs(None, str(tmp_path), save_tracking=True)
    assert p.raw_dir == str(tmp_path / "tracking" / "raw_data")
    assert p.stem.startswith("live_")
    with pytest.raises(LiveSessionError, match="--output-dir"):
        resolve_output_dirs(None, None, save_tracking=True)
    assert resolve_output_dirs(None, None, save_tracking=False) is None


def test_track_writer_rows(tmp_path):
    path = str(tmp_path / "a" / "t.csv")
    w = TrackWriter(path)
    a = Ant(10, 20, 34, 12, 0, 90.0, 0.9)
    t = Track(3, 10, 20, 0, 0, 90.0, True, True, False, 0, a)
    w.write(
        5, 0.58, [t, Track(4, 1, 1, 0, 0, None, False, False, False, 2, None)], None
    )
    w.close()
    rows = list(csv.reader(open(path)))
    assert rows[0][0] == "frame" and len(rows) == 2  # the coasting track is skipped
    assert rows[1][:3] == ["5", "0.580", "3"]
    assert os.path.isfile(path)


def test_a_recording_with_a_share_writes_where_motif_copies_it(tmp_path):
    rec = "/mnt/DATA/19061573/exp_20261221_150000/000000.mp4"
    p = resolve_output_dirs(
        rec,
        None,
        save_tracking=True,
        recordings_root=str(tmp_path),
        host="HiResScanner1",
        year=2026,
    )
    want = tmp_path / "2026" / "HiResScanner1" / "19061573" / "exp_20261221_150000"
    assert p.raw_dir == str(want / "tracking" / "raw_data")
    assert p.stem == "000000"


def test_a_share_that_is_not_mounted_is_an_error(tmp_path):
    with pytest.raises(LiveSessionError, match="not mounted"):
        resolve_output_dirs(
            "/mnt/DATA/1/exp/000000.mp4",
            None,
            save_tracking=True,
            recordings_root=str(tmp_path / "nope"),
            host="h",
            year=2026,
        )


def test_motif_reports_the_recording_folder_not_a_file(tmp_path):
    # What Motif really returns: the recording's folder, no extension.
    rec = "/mnt/DATA/19061573/ydjc_test_20261221_162507"
    p = resolve_output_dirs(
        rec,
        None,
        save_tracking=True,
        recordings_root=str(tmp_path),
        host="HiResScanner1",
        year=2026,
    )
    want = tmp_path / "2026/HiResScanner1/19061573/ydjc_test_20261221_162507"
    assert p.raw_dir == str(want / "tracking" / "raw_data")
    assert p.stem == "ydjc_test_20261221_162507"
    local = resolve_output_dirs(str(tmp_path / "rec_1"), None, save_tracking=True)
    assert local.raw_dir == str(tmp_path / "rec_1" / "tracking" / "raw_data")
    assert local.stem == "rec_1"


def test_a_restarted_session_adds_to_the_tracks_file(tmp_path):
    path = str(tmp_path / "raw" / "x_tracks.csv")
    for frame in (1, 2):
        w = TrackWriter(path)
        w.write(frame, 0.0, [], None)
        w._rows.writerow([frame])
        w.close()
    rows = list(csv.reader(open(path)))
    assert rows[0][0] == "frame" and [r[0] for r in rows[1:]] == ["1", "2"]
