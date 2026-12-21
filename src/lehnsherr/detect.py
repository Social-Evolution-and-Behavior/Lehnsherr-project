"""Oriented-box ant detector: an Amadeus-trained Ultralytics OBB model."""

from __future__ import annotations

import math
import os
from typing import Any, NamedTuple

from lehnsherr.constants import DETECT_CONF, DETECT_IMGSZ, HEADING_CLASSES
from lehnsherr.exceptions import LehnsherrError
from lehnsherr.sinks import Ant, FrameResult
from lehnsherr.sources import LiveFrame


class ModelSettings(NamedTuple):
    path: str
    conf: float = DETECT_CONF
    imgsz: int = DETECT_IMGSZ
    #: "auto" (GPU if there is one), "cpu", or a torch device such as "cuda:0".
    device: str = "auto"


def heading_table(names: list[str]) -> list[float] | None:
    """Degrees per class index, or ``None`` if the classes are not headings."""
    if sorted(names) != sorted(HEADING_CLASSES):
        return None
    return [HEADING_CLASSES.index(n) * 45.0 for n in names]


def resolve_device(device: str) -> str:
    if device != "auto":
        return device
    try:
        import torch

        return "cuda:0" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def _load(path: str) -> Any:
    from ultralytics import YOLO

    return YOLO(path)


class ObbDetector:
    """Callable ``LiveFrame -> FrameResult``.  Loads the model once."""

    def __init__(self, settings: ModelSettings) -> None:
        if not os.path.isfile(settings.path):
            raise LehnsherrError(f"Model file not found: {settings.path}")
        try:
            model = _load(settings.path)
        except Exception as exc:
            raise LehnsherrError(f"Cannot load model {settings.path}: {exc}") from exc
        if getattr(model, "task", None) != "obb":
            raise LehnsherrError(
                f"{os.path.basename(settings.path)} is not an oriented-box (OBB) "
                f"model (task {getattr(model, 'task', None)!r}); use the model "
                "Amadeus trained (yolo11n-obb ... weights/best.pt)."
            )
        self.settings = settings
        self.model = model
        names = model.names
        self.classes: list[str] = [names[i] for i in sorted(names)]
        self._headings = heading_table(self.classes)
        self.device = resolve_device(settings.device)
        try:  # fail now, on the page, rather than on every frame later
            import numpy as np

            self.detect(np.zeros((64, 64, 3), np.uint8))
        except Exception as exc:
            raise LehnsherrError(
                f"The model loaded but cannot run on {self.device}: {exc}"
            ) from exc

    def detect(self, image: Any) -> list[Ant]:
        res = self.model.predict(
            image,
            imgsz=self.settings.imgsz,
            conf=self.settings.conf,
            device=self.device,
            # Each heading is its own class: per-class NMS would keep two
            # boxes on one ant whenever the model hesitates between headings.
            agnostic_nms=True,
            verbose=False,
        )[0]
        obb = res.obb
        if obb is None or len(obb) == 0:
            return []
        xywhr = obb.xywhr.cpu().numpy()
        confs = obb.conf.cpu().numpy()
        cls = obb.cls.cpu().numpy().astype(int)
        ants = []
        for (x, y, w, h, r), c, k in zip(xywhr, confs, cls):
            if h > w:  # long side first, angle along it
                w, h, r = h, w, r + math.pi / 2
            heading = self._headings[k] if self._headings else None
            ants.append(
                Ant(
                    float(x),
                    float(y),
                    float(w),
                    float(h),
                    float(math.degrees(r)),
                    heading,
                    float(c),
                )
            )
        return ants

    def __call__(self, frame: LiveFrame) -> FrameResult:
        return FrameResult(
            frame.frame_number, frame.timestamp, self.detect(frame.image)
        )
