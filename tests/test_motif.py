"""Tests for the Motif client helpers used by ``yoto live``."""

from __future__ import annotations


import pytest

from lehnsherr.exceptions import LiveSessionError
from lehnsherr import motif

# --------------------------------------------------------------------------
# resolve_api_key
# --------------------------------------------------------------------------


def test_resolve_api_key_prefers_env(monkeypatch, tmp_path):
    key_file = tmp_path / "config.txt"
    key_file.write_text("os-motif05 fromfile\n")
    monkeypatch.setenv("MOTIF_API_KEY", "fromenv")
    assert motif.resolve_api_key("os-motif05", str(key_file)) == "fromenv"


def test_resolve_api_key_reads_matching_host(monkeypatch, tmp_path):
    monkeypatch.delenv("MOTIF_API_KEY", raising=False)
    key_file = tmp_path / "config.txt"
    key_file.write_text("os-motif01 aaa\nos-motif05 bbb\n")
    assert motif.resolve_api_key("os-motif05", str(key_file)) == "bbb"


def test_resolve_api_key_unknown_host_lists_paths_tried(monkeypatch, tmp_path):
    monkeypatch.delenv("MOTIF_API_KEY", raising=False)
    key_file = tmp_path / "config.txt"
    key_file.write_text("os-motif01 aaa\n")
    with pytest.raises(LiveSessionError) as exc:
        motif.resolve_api_key("os-motif99", str(key_file))
    assert str(key_file) in str(exc.value)
    # The error must not leak a key that *was* found for another host.
    assert "aaa" not in str(exc.value)


# --------------------------------------------------------------------------
# recording helpers
# --------------------------------------------------------------------------


class _StubApi:
    """Minimal stand-in for motifapi.MotifApi."""

    def __init__(self, filenames):
        # filenames is consumed one entry per camera/<serial> call
        self._filenames = list(filenames)
        self.calls = []

    def call(self, endpoint, **kwargs):
        self.calls.append((endpoint, kwargs))
        if endpoint.endswith("/recording/start"):
            return {}
        if endpoint.endswith("/recording/stop"):
            return {}
        fn = self._filenames.pop(0) if self._filenames else None
        return {"camera_info": {"filename": fn}}


def test_local_host_key_comes_from_recnode_apikey(monkeypatch, tmp_path):
    monkeypatch.delenv("MOTIF_API_KEY", raising=False)
    monkeypatch.setattr(motif, "DEFAULT_KEY_FILES", ())
    monkeypatch.setattr(motif, "local_api_key", lambda: "localkey")
    for host in ("localhost", "127.0.0.1"):
        assert motif.resolve_api_key(host, str(tmp_path / "none.txt")) == "localkey"


def test_remote_host_never_uses_the_local_key(monkeypatch, tmp_path):
    monkeypatch.delenv("MOTIF_API_KEY", raising=False)
    monkeypatch.setattr(motif, "DEFAULT_KEY_FILES", ())
    monkeypatch.setattr(motif, "local_api_key", lambda: "localkey")
    with pytest.raises(LiveSessionError) as exc:
        motif.resolve_api_key("os-motif99", str(tmp_path / "none.txt"))
    assert "localkey" not in str(exc.value)


def test_a_key_file_still_wins_for_the_local_host(monkeypatch, tmp_path):
    monkeypatch.delenv("MOTIF_API_KEY", raising=False)
    monkeypatch.setattr(motif, "local_api_key", lambda: "localkey")
    key_file = tmp_path / "config.txt"
    key_file.write_text("localhost fromfile\n")
    assert motif.resolve_api_key("localhost", str(key_file)) == "fromfile"


def test_local_api_key_runs_the_command(monkeypatch):
    import subprocess

    monkeypatch.setattr(motif.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(
        motif.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="abc123\n"),
    )
    assert motif.local_api_key() == "abc123"
    monkeypatch.setattr(motif.shutil, "which", lambda name: None)
    assert motif.local_api_key() is None


def test_start_recording_sends_only_what_was_given_and_waits_for_the_file():
    api = _StubApi([None, None, "/mnt/DATA/19061573/exp_20261221_150000/000000.mp4"])
    got = motif.start_recording(api, "19061573", filename="exp", poll=0)
    assert got.endswith("000000.mp4")
    assert api.calls[0] == ("camera/19061573/recording/start", {"filename": "exp"})
    api = _StubApi(["/x/0.mp4"])
    motif.start_recording(api, "1", duration=3600, codec="lq", poll=0)
    assert api.calls[0][1] == {"duration": 3600, "codec": "lq"}


def test_start_recording_that_never_starts_says_so():
    api = _StubApi([])
    with pytest.raises(LiveSessionError, match="did not start"):
        motif.start_recording(api, "1", timeout=0.01, poll=0)


def test_stop_recording_calls_motif():
    api = _StubApi([])
    motif.stop_recording(api, "1")
    assert api.calls == [("camera/1/recording/stop", {})]
