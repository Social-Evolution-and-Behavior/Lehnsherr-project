"""Command line: ``lehnsherr run`` (live, with the web page).

``lehnsherr replay VIDEO`` is the same session with the video as the camera.
"""

from __future__ import annotations

import argparse
import logging
import sys

from lehnsherr.constants import DETECT_CONF, DETECT_IMGSZ


def _str_to_bool(v: str) -> bool:
    if v.lower() in ("true", "1", "yes"):
        return True
    if v.lower() in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError("expected True or False")


def _add_model_args(p: argparse.ArgumentParser, required: bool) -> None:
    p.add_argument("--model", required=required, help="Amadeus OBB weights (.pt)")
    p.add_argument(
        "--conf", type=float, default=DETECT_CONF, help="lowest box confidence"
    )
    p.add_argument("--imgsz", type=int, default=DETECT_IMGSZ, help="inference size")
    p.add_argument("--device", default="auto", help="auto, cpu or cuda:N")


def _add_run_args(p: argparse.ArgumentParser) -> None:
    """Options shared by ``run`` and ``replay`` (they are the same session)."""
    _add_model_args(p, required=False)
    p.add_argument("--zone", help="alert zone file (the page's Zone alert Save)")
    p.add_argument(
        "--track-zone", help="tracking area file (the page's Tracking area Save)"
    )
    p.add_argument(
        "--host",
        default="127.0.0.1",
        help="0.0.0.0 to reach the page from another computer",
    )
    p.add_argument(
        "--port",
        type=int,
        default=None,
        metavar="N",
        help="page port (default: 8020, or the next free port above it). "
        "An explicit value is never moved: if it is taken, this fails.",
    )
    p.add_argument(
        "--slack-token-file",
        help="default: ~/.config/lehnsherr/slack.txt, then ~/.config/yoto/slack.txt",
    )
    p.add_argument(
        "--api-key-file", help="Motif 'host key' file (not needed for the local Motif)"
    )
    p.add_argument(
        "--replay-speed",
        type=float,
        default=1.0,
        metavar="X",
        help="Speed for a video or folder source (default: 1.0, the video's "
        "own frame rate). 0 replays as fast as the decoder manages.",
    )
    p.add_argument(
        "--replay-loop",
        type=_str_to_bool,
        default=False,
        metavar="BOOL",
        help="Start a video or folder source again at the end (default: "
        "False, end the session).",
    )
    p.add_argument(
        "--output-dir",
        default=None,
        help="Where to write tracking data. Default: next to the Motif "
        "recording, in <recording>/tracking/raw_data/. Required for "
        "non-Motif sources and when no recording is active.",
    )
    p.add_argument(
        "--save-tracking",
        type=_str_to_bool,
        default=True,
        metavar="BOOL",
        help="Write <name>_tracks.csv and <name>_events.csv (default: True). "
        "False saves nothing, so no output folder is needed.",
    )
    p.add_argument(
        "--recordings-root",
        default="/mnt/motif_raw_video",
        metavar="DIR",
        help="Share Motif's copy moves recordings to (default: "
        "/mnt/motif_raw_video). A recording's tracks go to "
        "<DIR>/<year>/<host>/<serial>/<recording>/tracking/raw_data/, where "
        "the video lands after the copy. Empty: next to the recording.",
    )
    p.add_argument(
        "--recording-codec",
        default=None,
        metavar="NAME",
        help="Motif codec for a recording started from the page "
        "(default: Motif's own StoreCodecDefault).",
    )
    p.add_argument(
        "--events-csv",
        help="alert log when --save-tracking False "
        "(default: ~/lehnsherr_events.csv)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lehnsherr", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="live: camera -> page, ROI trigger, Slack")
    run.add_argument(
        "--source", help="motif://host/serial, a video, a folder, or a webcam index"
    )
    _add_run_args(run)

    rep = sub.add_parser(
        "replay",
        help="test the system on a recording: exactly run --source VIDEO",
    )
    rep.add_argument(
        "video", help="a video file or a folder of videos (played in order)"
    )
    _add_run_args(rep)
    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    from lehnsherr.server import serve

    return serve(args)


def main(argv: list[str] | None = None) -> int:
    from lehnsherr.console import watch_terminal

    watch_terminal()  # before logging, so status lines never erase a warning
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    args = build_parser().parse_args(argv)
    from lehnsherr.exceptions import LehnsherrError

    try:
        if args.command == "replay":
            args.source = args.video
        return _cmd_run(args)
    except LehnsherrError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
