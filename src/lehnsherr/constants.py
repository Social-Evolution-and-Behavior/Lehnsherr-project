"""Every tunable value and default in one place."""

from __future__ import annotations

# --- zone alert (adapted from yoto live) ------------------------------------
#: Seconds a confirmed ant must stay inside the ROI before the trigger fires.
LIVE_ALERT_DWELL_S: float = 1.0
#: "manual" (a button re-arms) or "auto" (re-arm once the zone is empty).
LIVE_ALERT_REARM: str = "manual"
LIVE_ALERT_REARM_CHOICES: tuple[str, ...] = ("manual", "auto")
#: Seconds the zone must stay empty before an automatic re-arm.
LIVE_ALERT_REARM_EMPTY_S: float = 30.0
#: For automatic re-arm, a detection at least this confident inside the zone
#: keeps it occupied even when its track is not confirmed.
LIVE_ALERT_REARM_BOX_CONF: float = 0.3
#: Longest frame interval counted toward the time in zone, so a stalled feed
#: cannot add one lump of time (the camera runs at ~8.6 fps: 0.12 s/frame).
LIVE_ALERT_MAX_STEP_S: float = 0.5
#: Bot User OAuth Token (xoxb-), scope chat:write.  A secret.  The first file
#: that exists is used.
LIVE_ALERT_TOKEN_FILES: tuple[str, ...] = (
    "~/.config/lehnsherr/slack.txt",
    "~/.config/yoto/slack.txt",
)
#: Seconds a closing session waits for unsent messages.
LIVE_ALERT_DRAIN_S: float = 3.0
#: Slack allows about one message per second per channel.
LIVE_ALERT_SLACK_MIN_INTERVAL_S: float = 1.0
#: A message still unsent after this many seconds of retrying is dropped.
LIVE_ALERT_SLACK_GIVE_UP_S: float = 300.0
#: Recent alert events kept for the page.
LIVE_ALERT_EVENTS_KEPT: int = 20
#: An ellipse drawn with at least this many points is fitted to them.
LIVE_ALERT_ELLIPSE_MIN_POINTS: int = 4
#: Slack channel the alert posts to unless another is set.
LIVE_ALERT_CHANNEL: str = "#yoto-alerts"
#: Live status lines kept on the terminal, redrawn in place.  0 prints all.
LIVE_STATUS_TAIL_LINES: int = 5

# --- detection -----------------------------------------------------------------
#: Lowest box confidence kept.
DETECT_CONF: float = 0.25
#: Inference size; Amadeus trains at 1024.
DETECT_IMGSZ: int = 1024
#: Amadeus's eight heading classes, clockwise from straight up.
HEADING_CLASSES: tuple[str, ...] = (
    "upper",
    "upper_right",
    "right",
    "lower_right",
    "lower",
    "lower_left",
    "left",
    "upper_left",
)

# --- anonymous tracker ----------------------------------------------------------
#: A detection farther than this many ant lengths from a track's prediction
#: cannot join it.
TRACK_GATE_LENGTHS: float = 1.5
#: A track is confirmed once matched in K of the last N frames.
TRACK_CONFIRM_K: int = 5
TRACK_CONFIRM_N: int = 6
#: Consecutive missed frames after which a track is dropped.
TRACK_MAX_MISSES: int = 4
#: The step that carries a track across the zone border must land within this
#: many ant lengths of the track's prediction (ants step ~2 px, p99 ~11 px at
#: 8.6 fps).  A longer jump is a hand-off to another box, not a crossing.
TRACK_CROSS_MAX_LENGTHS: float = 0.5
#: Weight of heading disagreement (0..1 of a half turn) in the match cost.
TRACK_HEADING_WEIGHT: float = 0.2
#: Smoothing of the velocity estimate (weight of the newest step).
TRACK_VELOCITY_ALPHA: float = 0.5

# --- web view ---------------------------------------------------------------------
#: Longest side of the browser stream, in pixels.
VIEW_MAX_SIDE: int = 1280
VIEW_JPEG_QUALITY: int = 80
VIEW_MAX_FPS: float = 10.0
#: BGR colours.
VIEW_COLOR_CONFIRMED: tuple[int, int, int] = (0, 200, 0)
VIEW_COLOR_UNCONFIRMED: tuple[int, int, int] = (150, 150, 150)
VIEW_COLOR_ZONE: tuple[int, int, int] = (255, 215, 0)
#: The tracking area's outline (BGR grey).
VIEW_COLOR_AREA: tuple[int, int, int] = (160, 160, 160)
#: Where the page remembers the last model.
STATE_FILE: str = "~/.config/lehnsherr/state.json"

# -- output (same layout as yoto) ---------------------------------------------
TRACKING_DIR: str = "tracking"
RAW_DATA_DIR: str = "raw_data"

# -- Motif image stream ---------------------------------------------------------
#: How long a Motif source waits for one frame before it reports that the
#: stream sends nothing.  A camera at 1 fps still clears this easily.
MOTIF_FRAME_TIMEOUT_S: float = 10.0
