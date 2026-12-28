"""Dritter Test: Grenzen schrittweise austesten, dazu einige ruckartige Bewegungen.

Pro Gelenk faehrt der Arm in Stufen immer naeher an die kalibrierten Anschlaege:
  50 % -> 70 % -> 85 % -> 95 % des Weges von der Mitte zum Anschlag (nie 100 %).
Danach optional eine RUCK-Runde: schnelle Hin-und-her-Bewegungen bei 60 %.

Vor jeder Stufe fragt das Skript:
  Enter = ausfuehren, s = Rest dieses Gelenks ueberspringen, q = beenden (zurueck in Ruheposition)
Abbrechen jederzeit mit Ctrl+C (Arm sackt dann ab, Hand bereithalten).
"""
import time

from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

PORT = "/dev/tty.usbmodem5AAF2879361"
STUFEN = [0.50, 0.70, 0.85, 0.95]
RUCK_ANTEIL = 0.60
RUCK_DAUER = 0.35          # Sekunden pro schneller Bewegung
JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
NAMEN = {
    "shoulder_pan": "Basis drehen",
    "shoulder_lift": "Schulter heben/senken",
    "elbow_flex": "Ellbogen beugen/strecken",
    "wrist_flex": "Handgelenk kippen",
    "wrist_roll": "Handgelenk drehen",
    "gripper": "Greifer auf/zu",
}

robot = SO101Follower(SO101FollowerConfig(port=PORT, id="noah_follower", max_relative_target=8.0))

# Feetech-Bus verliert beim Verbinden ab und zu ein Paket -> bis zu 5 Versuche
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


class Beenden(Exception):
    pass


def current():
    obs = robot.get_observation()
    return {f"{j}.pos": obs[f"{j}.pos"] for j in JOINTS}


def move_to(target, seconds=3.0):
    start = current()
    steps = max(1, int(seconds * 30))
    for i in range(1, steps + 1):
        robot.send_action({k: start[k] + (target[k] - start[k]) * i / steps for k in target})
        time.sleep(1 / 30)
    time.sleep(0.4)


def half_range(joint):
    """Halber Bewegungsbereich: Grad fuer Gelenke (0 = Mitte), fuer den Greifer 50 (Skala 0-100)."""
    if joint == "gripper":
        return 50.0
    cal = robot.bus.calibration[joint]
    res = robot.bus.resolution(robot.bus._id_to_model(cal.id)) - 1
    return (cal.range_max - cal.range_min) / 2 * 360 / res


def frage(text):
    a = input(text).strip().lower()
    if a == "q":
        raise Beenden
    return a


try:
    rest = current()
    L = {f"{j}.pos": 0.0 for j in JOINTS[:-1]}
    L["gripper.pos"] = 50.0

    print("Kalibrierte Bereiche:")
    for j in JOINTS:
        h = half_range(j)
        mitte = 50.0 if j == "gripper" else 0.0
        print(f"  {NAMEN[j]:26s} {mitte - h:6.0f} ... {mitte + h:6.0f}")

    input("\nPlatz frei, Hand bereit? Enter zum Aufrichten in die L-Stellung ...")
    move_to(L, 5.0)

    try:
        for j in JOINTS:
            k = f"{j}.pos"
            mitte = L[k]
            h = half_range(j)
            print(f"\n=== {NAMEN[j]} ===")

            uebersprungen = False
            for anteil in STUFEN:
                lo, hi = mitte - h * anteil, mitte + h * anteil
                if frage(f"  Stufe {int(anteil * 100)} %: {lo:.0f} -> {hi:.0f}. Enter / s / q: ") == "s":
                    uebersprungen = True
                    break
                move_to({**L, k: hi}, 2.5)
                move_to({**L, k: lo}, 4.0)
                move_to(L, 2.0)

            if uebersprungen:
                move_to(L, 2.0)
                continue

            if frage(f"  RUCK-Runde ({int(RUCK_ANTEIL * 100)} %, schnell). Enter / s / q: ") != "s":
                lo, hi = mitte - h * RUCK_ANTEIL, mitte + h * RUCK_ANTEIL
                for _ in range(3):
                    move_to({**L, k: hi}, RUCK_DAUER)
                    move_to({**L, k: lo}, RUCK_DAUER)
                move_to(L, 1.5)
    except Beenden:
        print("Beendet.")

    print("\nZurueck in die Ruheposition ...")
    move_to(rest, 5.0)
    print("Fertig.")
finally:
    robot.disconnect()
