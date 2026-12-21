# Adapted from yoto v1.2.0-4-gbe2b686 src/yoto/live/motif.py
"""Motif helpers: API key lookup, and starting / stopping a recording.

Motif enforces a recording's duration itself, so a recording started
here keeps its length even if Lehnsherr dies.  Keys are never logged.
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import time
from typing import Any

from lehnsherr.exceptions import LiveSessionError

logger = logging.getLogger(__name__)

#: Fallback locations for the ``host key`` file, in order.
DEFAULT_KEY_FILES: tuple[str, ...] = (
    "config.txt",
    os.path.expanduser("~/.config/lehnsherr/motif.txt"),
    os.path.expanduser("~/.config/yoto/motif.txt"),
)

LOCAL_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})

#: The command a Motif machine provides to print its own API key; it is
#: also how ``motifapi`` finds the key when none is given.
LOCAL_KEY_COMMAND: str = "recnode-apikey"


def is_local_host(host: str) -> bool:
    return host in LOCAL_HOSTS or host == socket.gethostname()


def local_api_key() -> str | None:
    """This computer's Motif API key from ``recnode-apikey``, or None.

    The key is never logged.
    """
    exe = shutil.which(LOCAL_KEY_COMMAND)
    if exe is None:
        return None
    try:
        out = subprocess.run(
            [exe], capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        logger.debug("%s failed", LOCAL_KEY_COMMAND)
        return None
    key = (out.stdout or "").strip()
    return key or None


def resolve_api_key(host: str, api_key_file: str | None = None) -> str:
    """Find the Motif API key for *host*.

    Order: ``$MOTIF_API_KEY``, then *api_key_file*, then each of
    :data:`DEFAULT_KEY_FILES`.  Key files hold one ``host key`` pair per
    line.  The key is never logged, and the not-found error lists only
    the paths tried — never any key it did read.
    """
    env = os.environ.get("MOTIF_API_KEY")
    if env:
        return env

    candidates = [api_key_file] if api_key_file else []
    candidates.extend(DEFAULT_KEY_FILES)

    tried: list[str] = []
    for path in candidates:
        if not path:
            continue
        tried.append(path)
        if not os.path.isfile(path):
            continue
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == host:
                    return parts[1]

    # The Motif on this computer can give its own key: no file needed.
    if is_local_host(host):
        key = local_api_key()
        if key:
            return key
        tried.append(LOCAL_KEY_COMMAND)

    raise LiveSessionError(
        f"No Motif API key for host {host!r}.  Set $MOTIF_API_KEY or add a "
        f"'{host} <key>' line to one of: {', '.join(tried)}"
    )


#: How long to wait for Motif to report the file of a recording it was
#: told to start, and how often to ask.
RECORDING_START_TIMEOUT: float = 15.0
RECORDING_START_POLL: float = 0.5


def connect(host: str, api_key: str | None) -> Any:
    """A ``motifapi.MotifApi`` for *host*."""
    from motifapi import MotifApi

    return MotifApi(host, api_key)


def recording_of(api: Any, serial: str) -> str | None:
    """Path of the recording camera *serial* is writing, or ``None``."""
    return api.call(f"camera/{serial}").get("camera_info", {}).get("filename") or None


def start_recording(
    api: Any,
    serial: str,
    *,
    filename: str | None = None,
    duration: int | None = None,
    codec: str | None = None,
    timeout: float = RECORDING_START_TIMEOUT,
    poll: float = RECORDING_START_POLL,
) -> str:
    """Start a recording; return its file once Motif reports it.

    Only what is given is sent: no *filename* keeps Motif's own name, no
    *codec* its ``StoreCodecDefault``.  *duration* is whole seconds.
    """
    extra: dict[str, Any] = {}
    if filename:
        extra["filename"] = filename
    if duration:
        extra["duration"] = int(duration)
    if codec:
        extra["codec"] = codec
    api.call(f"camera/{serial}/recording/start", **extra)
    deadline = time.monotonic() + timeout
    while True:
        got = recording_of(api, serial)
        if got:
            logger.info("Recording started: %s", got)
            return got
        if time.monotonic() >= deadline:
            raise LiveSessionError(
                f"Motif was told to record on camera {serial}, but the "
                f"recording did not start within {timeout:g} s (no file "
                "reported).  Check the camera in the Motif interface."
            )
        time.sleep(poll)


def stop_recording(api: Any, serial: str) -> None:
    api.call(f"camera/{serial}/recording/stop")
    logger.info("Recording stopped on camera %s", serial)


def active_recording_filename(
    host: str, api_key: str | None, serial: str
) -> str | None:
    """Path of the recording camera *serial* is writing, or ``None``.

    Asked once at Start, as yoto live does; any failure means "no
    recording" (the output rules then need ``--output-dir``).
    """
    try:
        return recording_of(connect(host, api_key), serial)
    except Exception:  # noqa: BLE001 - an unreachable Motif is reported later
        logger.warning("Could not ask Motif %s for camera %s's recording", host, serial)
        return None
