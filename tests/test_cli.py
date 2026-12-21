from __future__ import annotations

from lehnsherr import cli


def test_replay_is_run_with_the_video_as_source(monkeypatch):
    seen = []
    monkeypatch.setattr("lehnsherr.server.serve", lambda args: seen.append(args) or 0)
    assert cli.main(["replay", "/v.avi", "--model", "m.pt", "--output-dir", "/o"]) == 0
    assert (
        cli.main(["run", "--source", "/v.avi", "--model", "m.pt", "--output-dir", "/o"])
        == 0
    )
    a, b = (vars(x) for x in seen)
    for d in (a, b):
        d.pop("command"), d.pop("video", None)
    assert a == b
