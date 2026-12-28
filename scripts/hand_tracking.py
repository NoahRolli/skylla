"""Etappe 1: Hand-Tracking mit der Handgelenk-Kamera des SO-101 (Arm bleibt aus).

Zeigt das Live-Bild, zeichnet die 21 Handpunkte ein, zaehlt die ausgestreckten Finger
und erkennt einfache Gesten: Faust, Offene Hand, Zeigefinger, Peace, Daumen hoch.
Ausserdem wird die Position der Hand im Bild ausgegeben (-1 = ganz links, +1 = ganz rechts),
das brauchen wir spaeter, damit der Arm der Hand folgt.

Start:  python hand_tracking.py          (Kamera 1 = Handgelenk)
        python hand_tracking.py 0        (andere Kamera)
Beenden: Taste q im Bildfenster
"""
import math
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_tasks
from mediapipe.tasks.python import vision

KAMERA = int(sys.argv[1]) if len(sys.argv) > 1 else 1
# Bilddrehung: 0, 90, -90, 180 (zweites Argument, Standard 0)
DREHUNG = int(sys.argv[2]) if len(sys.argv) > 2 else 0
DREH_CODES = {90: cv2.ROTATE_90_CLOCKWISE, -90: cv2.ROTATE_90_COUNTERCLOCKWISE, 180: cv2.ROTATE_180}
MODELL = Path(__file__).resolve().parent.parent / "models" / "hand_landmarker.task"
MODELL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
              "hand_landmarker/float16/latest/hand_landmarker.task")

# Verbindungen zwischen den 21 Handpunkten (zum Zeichnen)
VERBINDUNGEN = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8),
                (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16),
                (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]

if not MODELL.exists():
    print("Lade Handmodell herunter (ca. 8 MB) ...")
    urllib.request.urlretrieve(MODELL_URL, MODELL)

landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
    base_options=mp_tasks.BaseOptions(model_asset_path=str(MODELL)),
    running_mode=vision.RunningMode.VIDEO,
    num_hands=2,
    min_hand_detection_confidence=0.6,
    min_tracking_confidence=0.5,
))


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def finger_status(lm):
    """Welche Finger sind gestreckt? Funktioniert auch, wenn die Hand gedreht ist."""
    handgelenk = lm[0]
    finger = []
    # Daumen: Spitze weiter weg von der Kleinfinger-Basis als das Gelenk davor
    finger.append(dist(lm[4], lm[17]) > dist(lm[3], lm[17]) * 1.1)
    # Zeige-, Mittel-, Ring-, Kleinfinger: Spitze deutlich weiter vom Handgelenk als das Mittelgelenk
    for spitze, gelenk in [(8, 6), (12, 10), (16, 14), (20, 18)]:
        finger.append(dist(lm[spitze], handgelenk) > dist(lm[gelenk], handgelenk) * 1.15)
    return finger  # [Daumen, Zeige, Mittel, Ring, Klein]


def geste(f):
    anzahl = sum(f)
    if anzahl == 0:
        return "Faust"
    if anzahl == 5:
        return "Offene Hand"
    if f == [False, True, False, False, False]:
        return "Zeigefinger"
    if f == [False, True, True, False, False]:
        return "Peace"
    if f == [True, False, False, False, False]:
        return "Daumen hoch"
    return f"{anzahl} Finger"


cap = cv2.VideoCapture(KAMERA, cv2.CAP_AVFOUNDATION)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
cap.set(cv2.CAP_PROP_FPS, 30)
if not cap.isOpened():
    sys.exit(f"Kamera {KAMERA} laesst sich nicht oeffnen. Andere Nummer probieren: python hand_tracking.py 0")

print("Laeuft. Beenden mit q im Bildfenster.")
start = time.monotonic()
letzte_zeit, fps = start, 0.0
letzte_ausgabe = ""

while True:
    ok, frame = cap.read()
    if not ok:
        print("Kein Bild von der Kamera.")
        break

    if DREHUNG in DREH_CODES:
        frame = cv2.rotate(frame, DREH_CODES[DREHUNG])
    h, w = frame.shape[:2]
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    ts = int((time.monotonic() - start) * 1000)
    result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

    infos = []
    for i, lm in enumerate(result.hand_landmarks):
        pts = [(int(p.x * w), int(p.y * h)) for p in lm]
        for a, b in VERBINDUNGEN:
            cv2.line(frame, pts[a], pts[b], (80, 200, 255), 2)
        for p in pts:
            cv2.circle(frame, p, 4, (255, 255, 255), -1)

        g = geste(finger_status(lm))
        seite = result.handedness[i][0].category_name   # "Left"/"Right" (aus Kamerasicht)
        cx = sum(p.x for p in lm) / 21                  # Mitte der Hand, 0..1
        cy = sum(p.y for p in lm) / 21
        pos_x = cx * 2 - 1                              # -1 links ... +1 rechts
        cv2.putText(frame, g, (pts[0][0] - 40, pts[0][1] + 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
        cv2.circle(frame, (int(cx * w), int(cy * h)), 8, (0, 0, 255), -1)
        infos.append(f"{seite}: {g}, x={pos_x:+.2f}")

    jetzt = time.monotonic()
    fps = 0.9 * fps + 0.1 / max(jetzt - letzte_zeit, 1e-6)
    letzte_zeit = jetzt
    cv2.putText(frame, f"{fps:4.1f} fps", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

    ausgabe = " | ".join(infos) if infos else "keine Hand"
    if ausgabe != letzte_ausgabe:
        print(ausgabe)
        letzte_ausgabe = ausgabe

    cv2.imshow("SO-101 Handgelenk-Kamera", frame)
    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()
landmarker.close()
