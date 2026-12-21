# Lehnsherr project

Live region-of-interest (ROI) trigger for **untagged** ants. A camera watches the
arena; an oriented-box YOLO model (trained with AMADEUS(https://github.com/jpmyrmecol/AMADEUS)) finds every ant on every
frame; an tracker follows them; when an ant **walks into** the ROI, it triggers a response. 

A false detection must never fire it, so only a **confirmed** track counts — one
matched in 5 of its last 6 frames — and only if it was **seen outside** the ROI
first: a box that flickers, or an ant that first appears already inside the ROI,
never fires.

Most of this project (camera sources, frame loop, zone, Slack, web page) are
adapted from [yoto](https://github.com/Social-Evolution-and-Behavior/yoto)'s live
mode; each such file names the yoto version it came from. yoto is not needed.

## Install

```bash
pip install .            # or: pip install -e ".[dev]" for tests
```

Python ≥ 3.10. A GPU is used when there is one; otherwise the CPU.

## Live

```bash
lehnsherr run --model /path/weights/best.pt
```

Open the address it prints (<http://127.0.0.1:8020>, or the next free port above it). Pick the camera (Motif cameras are listed;
the local Motif needs no key, a remote one reads `~/.config/lehnsherr/motif.txt`
with one `host key` line) — or type a video path to replay it — then **Start**.

- **Model**: path to the `.pt` (Browse… opens a file dialog), confidence, image
  size (AMADEUS trains at 1024) and device. Only an oriented-box (OBB) model is
  accepted. The last model is remembered.
- **Tracking area**: draw where ants are tracked (usually an ellipse round the
  dish). Detections outside it are ignored. Without one, the whole frame is
  tracked. *Save* / *Load* keep it in its own file (`--track-zone`).
- **Zone alert**: add one or more zones (rectangle, ellipse or polygon) with
  *Add zone*. They act as one ROI: an ant entering any of them triggers the
  alert. Each must lie inside the tracking area; the page refuses it otherwise.
  Each zone is listed with a **×** that deletes only that one; pointing at a
  row draws that zone thicker on the video.
  Set *Time in zone*, the Slack channel, and tick *Alert enabled*. *Save* / *Load*
  keep the zone in a file (same format as yoto live's zone files).
- Re-arm: *manual* (the button) or *auto* (once the ROI has been empty for a while).

`--host 0.0.0.0` makes the page reachable from another computer (it has no
login: use it on a trusted network only).

### Output (same rules as yoto live)

Each session writes `<name>_tracks.csv` (every tracked ant, every frame) and
`<name>_events.csv` (the alerts) to a `tracking/raw_data/` folder:

- Motif camera that is recording: in the recordings share, where Motif's copy
  puts the video afterwards —
  `<--recordings-root>/<year>/<host>/<serial>/<recording>/tracking/raw_data/`
  (default root `/mnt/motif_raw_video`). Motif records to a disk only its own
  computer sees, so this is where video and tracks meet. `--recordings-root ""`:
  next to the video instead.
- `--output-dir DIR` (or *Output folder* on the page): there instead — a
  recording gets its own sub-folder; without a recording the name is
  `live_<date>_<time>`.
- No recording and no output folder: Start is refused.
- `--save-tracking False` (or untick *Save tracking*): nothing is saved; alerts
  are still logged to `~/lehnsherr_events.csv` (`--events-csv`).

### Starting an experiment (recording)

*Camera* only chooses what to look at: clicking a camera (or *Preview* on a
typed video path) shows it at once, tracked, with nothing saved. The
*Experiment* panel under the video holds **● Record** and its settings —
filename (Motif's name for the recording), duration (`hh:mm:ss`; empty records
until Stop), codec (empty: Motif's default), *Track while recording*, and an
optional output folder. Record starts Motif on the camera shown, with tracking
and the alert on it; if the camera already records, that recording is tracked.
For a video, Record only saves the tracks. Switching camera is refused during
an experiment.

- Only **■ Stop** (Record's button while recording) stops the recording; it
  asks first, then goes back to the preview. Ctrl+C,
  closing the page or a crash leave Motif recording; Lehnsherr warns on exit.
- A duration is enforced by Motif itself; the session ends when it does.
- `--recording-codec NAME`: Motif codec (default: Motif's `StoreCodecDefault`).

### Slack

Put a bot token (`xoxb-…`, scope `chat:write`) in `~/.config/lehnsherr/slack.txt`
(`chmod 600`). `~/.config/yoto/slack.txt` is used if that file does not exist.
Invite the bot to the channel.

## Replay (test the system on a recording)

```bash
lehnsherr replay video.avi --model best.pt --output-dir out/
```

`lehnsherr run --source video.avi`: Exactly the same page, session and output,
with the video standing in for the camera at its own frame rate
(`--replay-speed`, `--replay-loop`). A folder of videos is played in natural
order (`_2` before `_10`). Alerts are marked `[REPLAY]`.

## Development

```bash
make test-fast   # unit tests
make test        # + the tests that need the real model and video
make lint
```

The page's JavaScript is executed under node against a DOM shim
(`tests/test_page.py`); those tests are skipped without node.

## Licence

MIT.
