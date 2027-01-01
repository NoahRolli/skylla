"""Kamera + Hand-Tracking als Hintergrund-Thread.

Übergangslösung: Die Handgesten wandern später nach Argos (Phase 4 dort).
Skylla fragt dann Argos statt MediaPipe direkt – die Schnittstelle (HandResult)
bleibt gleich, darum kennt der Rest von Skylla MediaPipe nicht.

Die Kamera wird bei Fehlern automatisch neu geöffnet (Arm aus- und eingesteckt).
Ruhemodus: Liefert wach() False (niemand schaut zu, Arm folgt nicht), wird die Kamera
geschlossen und es läuft keine Erkennung – Skylla braucht dann fast keine Rechenzeit.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
import urllib.request
from dataclasses import dataclass, field

import cv2

from . import config
from .argos_bridge import ArgosWorker
from .cameras import LINUX, allowed, fresh_list, list_cameras, pick

log = logging.getLogger("skylla.vision")

VERBINDUNGEN = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10),
                (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18),
                (18, 19), (19, 20), (0, 17)]
# Farben im Eos-8-Design (BGR): ein Blau, Bernstein für das, was der Arm verfolgt
BLAU = (245, 186, 92)        # #5cbaf5
BERNSTEIN = (92, 182, 255)   # #ffb65c
GRAU = (190, 182, 174)       # #aeb6be (leiser Text: unbekannt / nicht erlaubt)
GRUND = (12, 6, 2)           # #02060c (Hintergrund der Beschriftung)
CYAN = BLAU                  # alte Namen, falls noch irgendwo benutzt


def _label(frame, text: str, x: int, y: int, farbe) -> None:
    """Beschriftung: Text in der Rahmenfarbe auf dunklem Kästchen, oberhalb des Rahmens."""
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
    y0 = max(th + 6, y)
    cv2.rectangle(frame, (x, y0 - th - 6), (x + tw + 8, y0), GRUND, -1)
    cv2.putText(frame, text, (x + 4, y0 - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, farbe, 1, cv2.LINE_AA)


@dataclass
class HandResult:
    seq: int = 0                                   # zählt neue Bilder
    landmarks: list[tuple[float, float]] = field(default_factory=list)   # 21 Punkte, 0..1
    gesture: str = "-"
    side: str = "-"                                # links | rechts (deine Hand) | -


# MediaPipe nimmt ein gespiegeltes Selfie-Bild an. Die Armkamera spiegelt nicht, darum
# ist MediaPipes "Left" deine rechte Hand. Stimmt es bei dir nicht: SKYLLA_SWAP_HANDS=1.
_SEITE = {"Left": "rechts", "Right": "links"}
if os.getenv("SKYLLA_SWAP_HANDS", "0") == "1":
    _SEITE = {"Left": "links", "Right": "rechts"}


def _d(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def geste(lm: list[tuple[float, float]]) -> str:
    """Zeigen = nur der Zeigefinger ausgestreckt (Daumen egal), sonst Greifen."""
    f = []
    for spitze, gelenk in [(8, 6), (12, 10), (16, 14), (20, 18)]:
        f.append(_d(lm[spitze], lm[0]) > _d(lm[gelenk], lm[0]) * 1.15)
    if f[0] and not any(f[1:]):
        return "Zeigen"
    return "Greifen"


class VisionService:
    def __init__(self) -> None:
        self.camera_index = config.CAMERA_INDEX
        self.cameras: list = []            # [Cam(index, name, uid)] in OpenCV-Reihenfolge
        self.devices_changed = False       # Kamera ein-/ausgesteckt seit dem Start
        self.ok = False
        self.fps = 0.0
        self.error = ""
        self.hand = HandResult()
        self.hand_select = "beide"               # links | rechts | beide (in data/settings.json)
        self.argos = ArgosWorker()
        self.target_label: str | None = None    # gewähltes Objekt (nur fürs Hervorheben)
        self.target_members: set[str] = set()   # bei einer Kategorie: alle Namen darin
        self._jpeg: bytes | None = None
        self.wach = lambda: True                 # setzt main.py (Ruhemodus)
        self.sleeping = False
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._reopen = threading.Event()
        self._thread = threading.Thread(target=self._run, name="vision", daemon=True)

    # --- API -----------------------------------------------------------
    def start(self) -> None:
        self.cameras = list_cameras()
        self.camera_index = pick(self.cameras)
        names = ", ".join(f"{c.index}={c.name}" for c in self.cameras) or "keine gefunden"
        log.info("Kameras: %s -> nehme %s", names,
                 self.camera_index if self.camera_index is not None else "keine (Armkamera fehlt)")
        self._thread.start()
        self.argos.start()
        threading.Thread(target=self._watch, name="camera-watch", daemon=True).start()

    def camera_list(self) -> list[dict]:
        return [{"index": c.index, "name": c.name, "arm": c.is_arm} for c in self.cameras if allowed(c)]

    def stop(self) -> None:
        self.argos.stop()
        self._stop.set()
        self._thread.join(timeout=3)

    def select_camera(self, index: int) -> None:
        if not any(c.index == int(index) and allowed(c) for c in self.cameras):
            raise ValueError("Only the arm camera (or the overhead camera) can be used")
        self.camera_index = int(index)
        self._reopen.set()

    def latest_jpeg(self, timeout: float = 1.0) -> bytes | None:
        with self._cond:
            self._cond.wait(timeout)
            return self._jpeg

    # --- intern ----------------------------------------------------------
    def _draw_argos(self, frame) -> None:
        r = self.argos.result
        # Gefunden und wartet auf yes/no: die gefundene Stelle bleibt bernsteinfarben stehen
        gef = self.argos.show_found
        treffer = self.argos.last_hit.get(gef) if gef else None
        if treffer is not None:
            x, y, bw, bh = treffer[1]
            cv2.rectangle(frame, (x, y), (x + bw, y + bh), BERNSTEIN, 2, cv2.LINE_8)
            _label(frame, f"{treffer[3]}?", x, y, BERNSTEIN)
        # Ohne gewähltes Objekt verfolgt der Arm das grösste bekannte Gesicht
        bekannte = [f for f in r.faces if f.known]
        ziel_gesicht = max(bekannte, key=lambda f: f.size) if bekannte and not self.target_label else None
        for o in r.objects:
            x, y, bw, bh = o.box
            farbe = BERNSTEIN if (o.label == self.target_label or o.label in self.target_members) else BLAU
            cv2.rectangle(frame, (x, y), (x + bw, y + bh), farbe, 1, cv2.LINE_8)
            _label(frame, f"{o.label} {o.conf:.0%}", x, y, farbe)
        for f in r.faces:
            x, y, bw, bh = f.box
            farbe = BERNSTEIN if f is ziel_gesicht else BLAU if f.known else GRAU
            cv2.rectangle(frame, (x, y), (x + bw, y + bh), farbe, 1, cv2.LINE_8)
            _label(frame, f.label if f.known else "?", x, y, farbe)

    def _watch(self) -> None:
        """Merkt, wenn eine Kamera ein- oder ausgesteckt wird (macOS zeigt sie dem
        laufenden Prozess oft nicht – dann startet main.py den Dienst neu)."""
        start = {c.uid for c in fresh_list()}
        while not self._stop.wait(5.0):
            jetzt = fresh_list()
            # Linux: Liste ist verlässlich, auch "vorher keine Kamera" zählt
            if (LINUX or (jetzt and start)) and {c.uid for c in jetzt} != start:
                if not self.devices_changed:
                    log.info("Kameraliste hat sich geändert: %s", ", ".join(c.name for c in jetzt))
                self.devices_changed = True

    def _landmarker(self):
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision

        if not config.HAND_MODEL.exists():
            config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
            log.info("Lade Handmodell herunter ...")
            urllib.request.urlretrieve(config.HAND_MODEL_URL, config.HAND_MODEL)
        return vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=mp_tasks.BaseOptions(model_asset_path=str(config.HAND_MODEL)),
            running_mode=vision.RunningMode.VIDEO, num_hands=config.HAND_MAX,
            min_hand_detection_confidence=0.6, min_tracking_confidence=0.5))

    def _open(self):
        if LINUX:
            cap = cv2.VideoCapture(self.camera_index, cv2.CAP_V4L2)
            # MJPEG statt Rohbildern: sonst schafft USB 2 bei 640×480 oft nur wenige Bilder/s
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        else:
            cap = cv2.VideoCapture(self.camera_index, cv2.CAP_AVFOUNDATION)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run(self) -> None:
        import mediapipe as mp

        landmarker = self._landmarker()
        start = time.monotonic()
        last_ts = -1
        cap = None
        letzte = time.monotonic()
        while not self._stop.is_set():
            if not self.wach():                    # Ruhemodus: Kamera zu, nichts rechnen
                if cap is not None:
                    cap.release()
                    cap = None
                    log.info("Ruhemodus – Kamera geschlossen")
                self.sleeping, self.ok, self.fps = True, False, 0.0
                self.error = "Sleeping – wakes when the page is open"
                self.hand = HandResult(self.hand.seq, [], "-", "-")
                self._stop.wait(0.5)
                continue
            if self.sleeping:
                self.sleeping = False
                log.info("Aufgewacht")
            if self.camera_index is None:          # keine Armkamera: MacBook-Kamera bleibt aus
                self.ok, self.error, self.fps = False, "Arm camera not connected", 0.0
                self._stop.wait(1.0)
                continue
            if cap is None or self._reopen.is_set():
                if cap is not None:
                    cap.release()
                self._reopen.clear()
                cap = self._open()
                if not cap.isOpened():
                    self.ok, self.error = False, f"Camera {self.camera_index} not available"
                    cap.release()
                    cap = None
                    time.sleep(2.0)
                    continue
            ok, frame = cap.read()
            if not ok:
                self.ok, self.error = False, "No camera image"
                cap.release()
                cap = None
                time.sleep(1.0)
                continue
            self.ok, self.error = True, ""
            self.argos.submit(frame.copy())        # Gesichter/Objekte im Hintergrund
            h, w = frame.shape[:2]
            ts = int((time.monotonic() - start) * 1000)
            if ts <= last_ts:
                ts = last_ts + 1
            last_ts = ts
            klein = frame
            if config.HAND_SCALE < 1.0:            # Pi: kleineres Bild für MediaPipe = schneller
                klein = cv2.resize(frame, None, fx=config.HAND_SCALE, fy=config.HAND_SCALE,
                                   interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(klein, cv2.COLOR_BGR2RGB)
            res = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

            lm: list[tuple[float, float]] = []
            g, seite = "-", "-"
            kandidaten = []                        # (landmarks, geste, seite) der erlaubten Hände
            for i, hand_lm in enumerate(res.hand_landmarks or []):
                punkte = [(p.x, p.y) for p in hand_lm]
                try:
                    s_ = _SEITE.get(res.handedness[i][0].category_name, "-")
                except (IndexError, AttributeError):
                    s_ = "-"
                erlaubt = self.hand_select == "beide" or s_ == self.hand_select
                gi = geste(punkte)
                pts = [(int(x * w), int(y * h)) for x, y in punkte]
                farbe = BLAU if erlaubt else GRAU
                for a, b in VERBINDUNGEN:
                    cv2.line(frame, pts[a], pts[b], farbe, 2 if erlaubt else 1, cv2.LINE_AA)
                if erlaubt:
                    for p in pts:
                        cv2.circle(frame, p, 3, (255, 255, 255), -1, cv2.LINE_AA)
                cv2.putText(frame, "L" if s_ == "links" else "R" if s_ == "rechts" else "?",
                            (pts[0][0] - 6, pts[0][1] + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, farbe, 2, cv2.LINE_AA)
                if erlaubt:
                    kandidaten.append((punkte, gi, s_))
            if kandidaten:
                # Bei zwei erlaubten Händen: die zeigende hat Vorrang, sonst die grössere (nähere)
                lm, g, seite = max(kandidaten, key=lambda k: (k[1] == "Zeigen", _d(k[0][0], k[0][9])))
            self.hand = HandResult(self.hand.seq + 1, lm, g, seite)
            self._draw_argos(frame)

            jetzt = time.monotonic()
            self.fps = 0.9 * self.fps + 0.1 / max(jetzt - letzte, 1e-6)
            letzte = jetzt
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, config.JPEG_QUALITY])
            if ok:
                with self._cond:
                    self._jpeg = buf.tobytes()
                    self._cond.notify_all()
        if cap is not None:
            cap.release()
        landmarker.close()
