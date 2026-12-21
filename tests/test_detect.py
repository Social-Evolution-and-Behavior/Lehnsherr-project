from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from lehnsherr import detect
from lehnsherr.constants import HEADING_CLASSES
from lehnsherr.exceptions import LehnsherrError

MODEL = (
    "/home/yohann/Videos/Matteo/p38b_magnet_day3_2026_12_11_14_08_44_cam_0/1_7/"
    "amadeus_p38b_magnet_day3_2026_12_11_14_08_44_cam_0_3/main/yolo11n-obb/"
    "training/dataset10000_lr00.01_lrf1_seed0/weights/best.pt"
)
VIDEO = (
    "/home/yohann/Videos/Matteo/p38b_magnet_day3_2026_12_11_14_08_44_cam_0/1_7/"
    "p38b_magnet_day3_2026_12_11_14_08_44_cam_0_3.avi"
)


def test_heading_mapping():
    assert detect.heading_table(list(HEADING_CLASSES)) == [
        0.0,
        45.0,
        90.0,
        135.0,
        180.0,
        225.0,
        270.0,
        315.0,
    ]
    assert detect.heading_table(["ant"]) is None


def test_rejects_non_obb(tmp_path, monkeypatch):
    p = tmp_path / "m.pt"
    p.write_bytes(b"x")
    monkeypatch.setattr(
        detect, "_load", lambda path: SimpleNamespace(task="detect", names={0: "a"})
    )
    with pytest.raises(LehnsherrError, match="not an oriented-box"):
        detect.ObbDetector(detect.ModelSettings(str(p)))


def test_missing_model_file():
    with pytest.raises(LehnsherrError, match="not found"):
        detect.ObbDetector(detect.ModelSettings("/nonexistent/best.pt"))


def test_cpu_fallback(monkeypatch):
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    assert detect.resolve_device("auto") == "cpu"
    assert detect.resolve_device("cuda:1") == "cuda:1"


@pytest.mark.slow
@pytest.mark.skipif(
    not (os.path.isfile(MODEL) and os.path.isfile(VIDEO)), reason="data"
)
def test_detects_on_real_frame():
    import cv2

    cap = cv2.VideoCapture(VIDEO)
    ok, img = cap.read()
    cap.release()
    assert ok
    det = detect.ObbDetector(detect.ModelSettings(MODEL))
    ants = det.detect(img)
    assert 3 <= len(ants) <= 40
    assert all(a.w >= a.h for a in ants)
    assert all(a.heading_deg is not None for a in ants)


def test_overlapping_boxes_removed_across_heading_classes(tmp_path, monkeypatch):
    """Each heading is its own class, so per-class NMS keeps two boxes on one
    ant (seen on video 3: 1743 pairs in 5000 frames); NMS must be agnostic."""
    import numpy as np

    calls = {}

    class Model:
        task = "obb"
        names = {i: n for i, n in enumerate(HEADING_CLASSES)}

        def predict(self, image, **kw):
            calls.update(kw)
            return [SimpleNamespace(obb=None)]

    p = tmp_path / "m.pt"
    p.write_bytes(b"x")
    monkeypatch.setattr(detect, "_load", lambda path: Model())
    det = detect.ObbDetector(detect.ModelSettings(str(p), device="cpu"))
    det.detect(np.zeros((8, 8, 3), np.uint8))
    assert calls.get("agnostic_nms") is True


def test_warmup_failure_is_reported_at_load(tmp_path, monkeypatch):
    """I3: a device that cannot run the model fails at load, not silently later."""

    class Model:
        task = "obb"
        names = {i: n for i, n in enumerate(HEADING_CLASSES)}

        def predict(self, image, **kw):
            raise RuntimeError("CUDA error: no kernel image")

    p = tmp_path / "m.pt"
    p.write_bytes(b"x")
    monkeypatch.setattr(detect, "_load", lambda path: Model())
    with pytest.raises(LehnsherrError, match="cannot run"):
        detect.ObbDetector(detect.ModelSettings(str(p), device="cuda:0"))
