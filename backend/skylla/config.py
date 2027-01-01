"""Skylla-Konfiguration.

Alles kommt aus Umgebungsvariablen bzw. der Datei skylla/.env (siehe .env.example).
Standardwerte sind bewusst sicher: Server nur auf localhost, Port automatisch suchen.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # .../skylla

try:  # python-dotenv ist optional
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass


def _env(key: str, default: str) -> str:
    return os.getenv(key, default).strip()


# --- Server ---------------------------------------------------------------
HOST = _env("SKYLLA_HOST", "127.0.0.1")          # nur lokal; von aussen später via Caddy
HTTP_PORT = int(_env("SKYLLA_HTTP_PORT", "8010"))
# Vertrauter Reverse-Proxy (Caddy auf Olymp): nur von dort wird X-Forwarded-For geglaubt
TRUSTED_PROXIES = {ip.strip() for ip in _env("SKYLLA_TRUSTED_PROXIES", "").split(",") if ip.strip()}
# Wer Skylla direkt ansprechen darf, wenn es nicht nur auf 127.0.0.1 lauscht:
# nur der Mac selbst und Caddy – alle anderen im Heimnetz werden abgewiesen
ALLOWED_IPS = {ip.strip() for ip in _env("SKYLLA_ALLOWED_IPS", "127.0.0.1,::1").split(",") if ip.strip()}
# Schlüssel für die Panel-Anmeldung über Kleis; fehlt die Datei, ist sie aus
KLEIS_KEY_FILE = Path(_env("SKYLLA_KLEIS_KEY_FILE", "/etc/olymp/kleis-grant-skylla.key"))
# Token, mit dem Metis (HA) Sprachbefehle schicken darf; hier liegt nur der SHA-256-Hash
METIS_TOKEN_HASH_FILE = Path(_env("SKYLLA_METIS_TOKEN_HASH_FILE", str(ROOT / "data" / "metis-token.sha256")))

# 3D-Modell der Wohnung (Daedalus): leer = aus. Der Token liegt nur in dieser Datei
DAEDALUS_URL = _env("SKYLLA_DAEDALUS_URL", "").rstrip("/")
DAEDALUS_TOKEN_FILE = Path(_env("SKYLLA_DAEDALUS_TOKEN_FILE", str(ROOT / "data" / "daedalus-token")))

# --- Arm --------------------------------------------------------------------
ROBOT_ID = _env("SKYLLA_ROBOT_ID", "noah_follower")
SERIAL_PORT = _env("SKYLLA_SERIAL_PORT", "")      # leer = automatisch suchen
P_COEFF = int(_env("SKYLLA_P", "20"))             # Servo-Steifigkeit (LeRobot-Standard 16)
LOOP_HZ = 30                                      # Takt der Arm-Schleife
READ_EVERY = 3                                    # nur jeden 3. Takt Positionen lesen (10 Hz)

JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
KEYS = [f"{j}.pos" for j in JOINTS]

# Grenzen für manuelle Eingaben (Grad, Greifer 0..100)
LIMITS = {
    "shoulder_pan.pos": (-110.0, 110.0),
    "shoulder_lift.pos": (-100.0, 100.0),
    "elbow_flex.pos": (-100.0, 100.0),
    "wrist_flex.pos": (-100.0, 100.0),
    "wrist_roll.pos": (-170.0, 170.0),
    "gripper.pos": (0.0, 100.0),
}

# --- Kamera / Vision ------------------------------------------------------------
CAMERA_INDEX = int(_env("SKYLLA_CAMERA", "0"))    # nur Notlösung, wenn keine Armkamera erkannt wird
CAMERA_NAME = _env("SKYLLA_CAMERA_NAME", "")      # Teil des Kameranamens; leer = automatisch
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
JPEG_QUALITY = 75
# Hand-Tracking: Bild für MediaPipe verkleinern (Pi: 0.5 = 320×240, deutlich schneller;
# die Punkte sind relativ, die Steuerung bleibt gleich) und wie viele Hände gesucht werden
HAND_SCALE = min(1.0, max(0.25, float(_env("SKYLLA_HAND_SCALE", "1.0"))))
HAND_MAX = int(_env("SKYLLA_HAND_MAX", "2"))

# Kamera von oben (Pi Camera Module über rpicam-vid); 0 = nicht benutzen, drehen: 0 oder 180
OVERHEAD = _env("SKYLLA_OVERHEAD", "1") == "1"
OVERHEAD_WIDTH, OVERHEAD_HEIGHT, OVERHEAD_FPS = 1280, 720, 10
OVERHEAD_ROTATE = int(_env("SKYLLA_OVERHEAD_ROTATE", "0"))

MODELS_DIR = ROOT / "models"
HAND_MODEL = MODELS_DIR / "hand_landmarker.task"
HAND_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
                  "hand_landmarker/float16/latest/hand_landmarker.task")

# --- Frontend -------------------------------------------------------------
FRONTEND_DIST = ROOT / "frontend" / "dist"


def clamp(key: str, value: float) -> float:
    lo, hi = LIMITS[key]
    return max(lo, min(hi, float(value)))
