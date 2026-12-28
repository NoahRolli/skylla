"""Etappe 2: Skylla folgt deiner Hand.

Ein Skript fuer Arm UND Kamera (kein zweites Terminal noetig).
Gesten:
  Offene Hand  -> Arm folgt der Hand: Basis links/rechts, Handgelenk + Schulter hoch/runter,
                  Ellbogen + Schulter naeher/weiter (ueber die Handgroesse im Bild)
  Faust        -> Stopp, Arm bleibt stehen
  Zeigefinger  -> Greifer zu
  Peace        -> Greifer auf
Taste q im Bildfenster -> Arm legt sich hin, Drehmoment aus.

Folgt der Arm in die falsche Richtung: unten INVERT_PAN bzw. INVERT_TILT umdrehen.
Start:  python follow_hand.py [Kameranummer] [Drehung]   (Standard: 1 und 0)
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

from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

# ---------------- Einstellungen ----------------
PORT = "/dev/tty.usbmodem5AAF2879361"
KAMERA = int(sys.argv[1]) if len(sys.argv) > 1 else 1
# Bilddrehung in Grad: 0, 90 (im Uhrzeigersinn), -90 (gegen Uhrzeigersinn), 180
# Zweites Argument beim Start ueberschreibt: python follow_hand.py 0 -90
DREHUNG = int(sys.argv[2]) if len(sys.argv) > 2 else 0
DREH_CODES = {90: cv2.ROTATE_90_CLOCKWISE, -90: cv2.ROTATE_90_COUNTERCLOCKWISE, 180: cv2.ROTATE_180}
INVERT_PAN = True         # True, wenn die Basis in die falsche Richtung dreht
INVERT_TILT = False       # True, wenn das Handgelenk in die falsche Richtung kippt
INVERT_LIFT = False       # True, wenn die Schulter beim Hoch/Runter in die falsche Richtung geht
INVERT_REACH = False      # True, wenn der Arm bei weiter Hand zurueckweicht statt nach vorne zu gehen
# Welche Bewegungen aktiv sind (zum Testen einzeln ausschalten)
NUTZE_SCHULTER = True     # Hoch/Runter auch mit der Schulter, nicht nur mit dem Handgelenk
NUTZE_REICHWEITE = True   # Naeher/weiter: Arm streckt sich zur Hand oder zieht sich zurueck
LIFT_GAIN = 0.08          # wie stark die Schulter das Handgelenk entlastet
REACH_GAIN = 25.0         # Grad pro Bild je 1.0 Abweichung der Handgroesse (0.05 Abweichung = 2 Grad/Bild)
ZIEL_GROESSE = 0.22       # gewuenschte Handgroesse im Bild (Abstand Handgelenk-Mittelfinger / Bildhoehe)
GROESSE_TOTZONE = 0.03
LIFT_LIMIT = 35.0         # Schulter max. +/- Grad um die L-Stellung
REACH_LIMIT = 30.0        # Strecken/Zurueckziehen max. Grad
GLAETTUNG = 0.45          # 0..1: Anteil, um den sich der Befehl pro Bild zum Ziel bewegt
MAX_SCHRITT = 4.0         # max. Grad Aenderung pro Bild und Gelenk (Sicherheit)
P_WERT = 20               # Servo-Steifigkeit (LeRobot-Standard 16), hoeher = zackiger
GAIN = 5.0                # Basis: Grad pro Bild bei Hand ganz am Rand
TILT_GAIN = 6.0           # Handgelenk hoch/runter
HAND_GLAETTUNG = 0.5      # 0..1: wie schnell der Handpunkt nachgefuehrt wird (kleiner = ruhiger)
TOTZONE = 0.12            # Bereich in der Bildmitte ohne Bewegung (0..1)
PAN_LIMIT = 60.0          # Basis max. +/- Grad
TILT_LIMIT = 40.0         # Handgelenk max. +/- Grad
STABIL = 5                # Geste muss so viele Bilder in Folge erkannt werden
# ------------------------------------------------

JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
MODELL = Path(__file__).resolve().parent.parent / "models" / "hand_landmarker.task"
MODELL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
              "hand_landmarker/float16/latest/hand_landmarker.task")
VERBINDUNGEN = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10),
                (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18),
                (18, 19), (19, 20), (0, 17)]


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def geste(lm):
    f = [dist(lm[4], lm[17]) > dist(lm[3], lm[17]) * 1.1]
    for spitze, gelenk in [(8, 6), (12, 10), (16, 14), (20, 18)]:
        f.append(dist(lm[spitze], lm[0]) > dist(lm[gelenk], lm[0]) * 1.15)
    n = sum(f)
    if n == 0:
        return "Faust"
    if n >= 4 and f[1] and f[2] and f[3] and f[4]:
        return "Offene Hand"
    if f[1:] == [True, False, False, False]:
        return "Zeigefinger"
    if f[1:] == [True, True, False, False]:
        return "Peace"
    return "?"


# ---------------- Arm verbinden ----------------
# Ohne max_relative_target: spart pro Bild einen Lesezugriff auf den Bus (fluessiger).
# Die Begrenzung uebernimmt unten die eigene Glaettung (MAX_SCHRITT).
robot = SO101Follower(SO101FollowerConfig(port=PORT, id="noah_follower",
                                          position_p_coefficient=P_WERT))
for versuch in range(1, 6):
    try:
        robot.connect(calibrate=False)
        break
    except ConnectionError as e:
        print(f"Verbindung Versuch {versuch} fehlgeschlagen: {e}")
        try:
            robot.bus.disconnect(disable_torque=False)
        except Exception:
            pass
        time.sleep(1.0)
else:
    raise SystemExit("Keine stabile Verbindung - Kabel und 12-V-Netzteil pruefen.")


def current():
    obs = robot.get_observation()
    return {f"{j}.pos": obs[f"{j}.pos"] for j in JOINTS}


def move_to(target, seconds=3.0):
    start = current()
    steps = max(1, int(seconds * 30))
    for i in range(1, steps + 1):
        robot.send_action({k: start[k] + (target[k] - start[k]) * i / steps for k in target})
        time.sleep(1 / 30)


# ---------------- Kamera + Modell ----------------
if not MODELL.exists():
    print("Lade Handmodell herunter ...")
    urllib.request.urlretrieve(MODELL_URL, MODELL)
landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
    base_options=mp_tasks.BaseOptions(model_asset_path=str(MODELL)),
    running_mode=vision.RunningMode.VIDEO, num_hands=1,
    min_hand_detection_confidence=0.6, min_tracking_confidence=0.5))
cap = cv2.VideoCapture(KAMERA, cv2.CAP_AVFOUNDATION)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
cap.set(cv2.CAP_PROP_FPS, 30)
cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # immer das neueste Bild, keine Verzoegerung

def parken(rest, ziel_l=None):
    """Sanft in die Ruheposition: erst Mitte, dann langsam runter, warten bis angekommen, dann loslassen."""
    if ziel_l is not None:
        move_to(ziel_l, 3.0)
    move_to(rest, 8.0)
    # warten, bis alle Gelenke wirklich angekommen sind (max. 4 s), dabei Ziel weiter halten
    ende = time.monotonic() + 4.0
    while time.monotonic() < ende:
        jetzt = current()
        if all(abs(jetzt[k] - rest[k]) < 3.0 for k in rest):
            break
        robot.send_action(rest)
        time.sleep(0.05)
    time.sleep(0.5)


rest = current()
ziel = {f"{j}.pos": 0.0 for j in JOINTS[:-1]}
ziel["gripper.pos"] = 50.0
# Handgelenk-Drehung NICHT auf 0 stellen, sondern so lassen, wie sie jetzt ist
# (Kamera vor dem Start von Hand auf 12 Uhr drehen).
ziel["wrist_roll.pos"] = rest["wrist_roll.pos"]
print(f"Handgelenk-Drehung bleibt bei {rest['wrist_roll.pos']:.1f} Grad")

try:
    print("Arm richtet sich auf ...")
    move_to(ziel, 5.0)
    if not cap.isOpened():
        raise SystemExit(f"Kamera {KAMERA} laesst sich nicht oeffnen.")
    print("Bereit. Offene Hand = folgen, Faust = stopp, Zeigefinger = Greifer zu, Peace = auf. q = Ende.")

    start = time.monotonic()
    modus, kandidat, zaehler = "Stopp", None, 0
    reach = [0.0]
    hand = [0.0, 0.0]
    hand_groesse = [None]
    befehl = current()
    fps, letzte = 0.0, time.monotonic()
    while True:
        ok, frame = cap.read()
        if not ok:
            print("Kein Kamerabild.")
            break
        if DREHUNG in DREH_CODES:
            frame = cv2.rotate(frame, DREH_CODES[DREHUNG])
        h, w = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        res = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb),
                                          int((time.monotonic() - start) * 1000))

        if res.hand_landmarks:
            lm = res.hand_landmarks[0]
            pts = [(int(p.x * w), int(p.y * h)) for p in lm]
            for a, b in VERBINDUNGEN:
                cv2.line(frame, pts[a], pts[b], (80, 200, 255), 2)
            g = geste(lm)
            # Geste erst nach einigen stabilen Bildern uebernehmen
            if g == kandidat:
                zaehler += 1
            else:
                kandidat, zaehler = g, 1
            if zaehler == STABIL:
                if g == "Offene Hand":
                    modus = "Folgen"
                elif g == "Faust":
                    modus = "Stopp"
                elif g == "Zeigefinger":
                    ziel["gripper.pos"] = 5.0
                elif g == "Peace":
                    ziel["gripper.pos"] = 90.0

            if modus == "Folgen" and g == "Offene Hand":
                roh_x = sum(p.x for p in lm) / 21 - 0.5   # -0.5 .. +0.5
                roh_y = sum(p.y for p in lm) / 21 - 0.5
                hand[0] += (roh_x - hand[0]) * HAND_GLAETTUNG   # Zittern der Erkennung glaetten
                hand[1] += (roh_y - hand[1]) * HAND_GLAETTUNG
                cx, cy = hand
                if abs(cx) > TOTZONE / 2:
                    d = GAIN * 2 * cx * (-1 if INVERT_PAN else 1)
                    ziel["shoulder_pan.pos"] = max(-PAN_LIMIT, min(PAN_LIMIT, ziel["shoulder_pan.pos"] - d))
                if abs(cy) > TOTZONE / 2:
                    d = TILT_GAIN * 2 * cy * (-1 if INVERT_TILT else 1)
                    ziel["wrist_flex.pos"] = max(-TILT_LIMIT, min(TILT_LIMIT, ziel["wrist_flex.pos"] + d))
                # Schulter uebernimmt nach und nach den Ausschlag des Handgelenks
                if NUTZE_SCHULTER:
                    d = LIFT_GAIN * ziel["wrist_flex.pos"] * (-1 if INVERT_LIFT else 1)
                    neu = max(-LIFT_LIMIT, min(LIFT_LIMIT, ziel["shoulder_lift.pos"] + d))
                    ziel["wrist_flex.pos"] -= LIFT_GAIN * ziel["wrist_flex.pos"] if neu != ziel["shoulder_lift.pos"] else 0
                    ziel["shoulder_lift.pos"] = neu
                # Reichweite ueber die Handgroesse: kleine Hand = weit weg -> strecken
                if NUTZE_REICHWEITE:
                    groesse_roh = dist(lm[0], lm[9])
                    hand_groesse[0] = groesse_roh if hand_groesse[0] is None else hand_groesse[0] + (groesse_roh - hand_groesse[0]) * 0.3
                    groesse = hand_groesse[0]
                    fehler = ZIEL_GROESSE - groesse
                    if abs(fehler) > GROESSE_TOTZONE:
                        global_reach = REACH_GAIN * fehler * (-1 if INVERT_REACH else 1)
                        reach_neu = max(-REACH_LIMIT, min(REACH_LIMIT, reach[0] + global_reach))
                        dr = reach_neu - reach[0]
                        reach[0] = reach_neu
                        # Strecken: Schulter nach vorne, Ellbogen auf
                        ziel["shoulder_lift.pos"] = max(-LIFT_LIMIT - REACH_LIMIT, min(LIFT_LIMIT + REACH_LIMIT, ziel["shoulder_lift.pos"] + dr))
                        ziel["elbow_flex.pos"] = max(-REACH_LIMIT * 1.5, min(REACH_LIMIT * 1.5, ziel["elbow_flex.pos"] - 1.5 * dr))
                        # Handgelenk gleicht aus, damit die Kamera ihren Blickwinkel behaelt
                        ziel["wrist_flex.pos"] = max(-TILT_LIMIT, min(TILT_LIMIT, ziel["wrist_flex.pos"] + 0.5 * dr))
                    cv2.putText(frame, f"Groesse {groesse:.2f} (Ziel {ZIEL_GROESSE:.2f})", (10, 60),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
                cv2.circle(frame, (int((cx + 0.5) * w), int((cy + 0.5) * h)), 10, (0, 0, 255), -1)
            cv2.putText(frame, g, (10, h - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
        else:
            kandidat, zaehler = None, 0

        # Glaetten: Befehl laeuft weich hinter dem Ziel her, begrenzt pro Bild
        for k in ziel:
            delta = (ziel[k] - befehl[k]) * GLAETTUNG
            befehl[k] += max(-MAX_SCHRITT, min(MAX_SCHRITT, delta))
        robot.send_action(befehl)

        farbe = (0, 200, 0) if modus == "Folgen" else (0, 0, 255)
        cv2.putText(frame, f"Modus: {modus}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, farbe, 2)
        cv2.rectangle(frame, (int(w * (0.5 - TOTZONE / 2)), int(h * (0.5 - TOTZONE / 2))),
                      (int(w * (0.5 + TOTZONE / 2)), int(h * (0.5 + TOTZONE / 2))), (120, 120, 120), 1)
        jetzt = time.monotonic()
        fps = 0.9 * fps + 0.1 / max(jetzt - letzte, 1e-6)
        letzte = jetzt
        cv2.putText(frame, f"{fps:4.1f} fps", (w - 120, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)
        cv2.imshow("Skylla - folgt der Hand", frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break
finally:
    print("Zurueck in die Ruheposition ...")
    try:
        mitte = dict(ziel); mitte["shoulder_pan.pos"] = 0.0; mitte["wrist_flex.pos"] = 0.0
        parken(rest, mitte)
    finally:
        robot.disconnect()
        cap.release()
        cv2.destroyAllWindows()
        landmarker.close()
