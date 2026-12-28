"""Kameras unter macOS finden – mit Namen, in derselben Reihenfolge wie OpenCV.

OpenCV (AVFoundation) nummeriert die Kameras nach ihrer uniqueID sortiert.
Mit pyobjc lesen wir dieselbe Liste samt Namen aus. Ohne pyobjc dient
`system_profiler` als Ersatz. Daraus wählt Skylla automatisch die Armkamera:
die erste Kamera, die nicht die eingebaute MacBook-Kamera und kein iPhone ist.
"""
from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass

from . import config

log = logging.getLogger("skylla.cameras")

# Namen, die nicht die Armkamera sind
NICHT_ARM = ("facetime", "macbook", "built-in", "integriert", "iphone", "ipad",
             "desk view", "schreibtisch", "continuity", "virtual", "obs")


@dataclass
class Cam:
    index: int
    name: str
    uid: str

    @property
    def is_arm(self) -> bool:
        n = self.name.lower()
        return not any(w in n for w in NICHT_ARM)


def _via_avfoundation() -> list[Cam]:
    from AVFoundation import AVCaptureDevice, AVMediaTypeMuxed, AVMediaTypeVideo

    devs = list(AVCaptureDevice.devicesWithMediaType_(AVMediaTypeVideo))
    devs += list(AVCaptureDevice.devicesWithMediaType_(AVMediaTypeMuxed))
    devs.sort(key=lambda d: str(d.uniqueID()))            # wie OpenCV
    return [Cam(i, str(d.localizedName()), str(d.uniqueID())) for i, d in enumerate(devs)]


def via_system_profiler() -> list[Cam]:
    """Frische Liste aus einem eigenen Prozess (sieht auch neu eingesteckte Kameras)."""
    try:
        out = subprocess.run(["system_profiler", "SPCameraDataType", "-json"],
                             capture_output=True, text=True, timeout=15).stdout
        items = json.loads(out or "{}").get("SPCameraDataType", [])
    except Exception as e:
        log.warning("system_profiler fehlgeschlagen: %s", e)
        return []
    cams = [(str(it.get("_name", "?")), str(it.get("spcamera_unique-id", it.get("_name", ""))))
            for it in items]
    cams.sort(key=lambda c: c[1])
    return [Cam(i, n, u) for i, (n, u) in enumerate(cams)]


def list_cameras() -> list[Cam]:
    try:
        return _via_avfoundation()
    except ImportError:
        return via_system_profiler()
    except Exception as e:
        log.warning("AVFoundation-Abfrage fehlgeschlagen: %s", e)
        return via_system_profiler()


def allowed(c: Cam) -> bool:
    """Nur Robotik-Kameras (Arm, später die Kamera von oben) – nie FaceTime/iPhone."""
    if config.CAMERA_NAME and config.CAMERA_NAME.lower() in c.name.lower():
        return True
    return c.is_arm


def pick(cams: list[Cam]) -> int | None:
    """Armkamera wählen: Name aus .env > erste Nicht-MacBook-Kamera > keine (None).
    Die eingebaute MacBook-Kamera wird bewusst nie genommen."""
    if config.CAMERA_NAME:
        for c in cams:
            if config.CAMERA_NAME.lower() in c.name.lower():
                return c.index
    for c in cams:
        if c.is_arm:
            return c.index
    return None
