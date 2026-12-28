"""Zweiter Bewegungstest: ganzer SO-101 Follower.

Ablauf: Ruheposition -> aufrichten in die L-Stellung (wie bei der Kalibrierung)
-> Basis links/rechts -> Handgelenk kippen -> Greifer auf/zu -> zurueck in Ruheposition.
Alles langsam. Abbrechen jederzeit mit Ctrl+C (Arm sackt dann ab, Hand bereithalten).
"""
import time

from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

PORT = "/dev/tty.usbmodem5AAF2879361"
JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]

robot = SO101Follower(SO101FollowerConfig(
    port=PORT,
    id="noah_follower",
    max_relative_target=5.0,   # max. 5 Grad pro Schritt
))
robot.connect(calibrate=False)


def current():
    obs = robot.get_observation()
    return {f"{j}.pos": obs[f"{j}.pos"] for j in JOINTS}


def move_to(target: dict, seconds: float = 3.0):
    """Faehrt gleichmaessig in kleinen Schritten zum Ziel."""
    start = current()
    steps = max(1, int(seconds * 30))
    for i in range(1, steps + 1):
        robot.send_action({k: start[k] + (target[k] - start[k]) * i / steps for k in target})
        time.sleep(1 / 30)
    time.sleep(0.3)


try:
    rest = current()
    print("Ruheposition (Grad, Greifer 0-100):")
    for k, v in rest.items():
        print(f"  {k:20s} {v:7.1f}")

    # L-Stellung = Mittelstellung aus der Kalibrierung (ca. 0 Grad je Gelenk)
    L = {f"{j}.pos": 0.0 for j in JOINTS[:-1]}
    L["gripper.pos"] = 50.0

    input("\nHand in die Naehe vom Arm, Platz rundherum frei? Enter zum Starten ...")

    print("1/6 Aufrichten in die L-Stellung ...")
    move_to(L, 5.0)

    print("2/6 Basis nach links ...")
    move_to({**L, "shoulder_pan.pos": 30.0}, 3.0)
    print("    ... und nach rechts")
    move_to({**L, "shoulder_pan.pos": -30.0}, 4.0)
    move_to(L, 2.0)

    print("3/6 Schulter und Ellbogen etwas nach vorne ...")
    move_to({**L, "shoulder_lift.pos": 15.0, "elbow_flex.pos": -15.0}, 3.0)
    move_to(L, 3.0)

    print("4/6 Handgelenk kippen ...")
    move_to({**L, "wrist_flex.pos": 30.0}, 2.0)
    move_to({**L, "wrist_flex.pos": -30.0}, 3.0)
    move_to(L, 2.0)

    print("5/6 Greifer auf und zu ...")
    move_to({**L, "gripper.pos": 80.0}, 1.5)
    move_to({**L, "gripper.pos": 20.0}, 1.5)
    move_to(L, 1.0)

    print("6/6 Zurueck in die Ruheposition ...")
    move_to(rest, 5.0)
    print("Fertig, der ganze Arm hat sich bewegt.")
finally:
    robot.disconnect()   # Drehmoment aus
