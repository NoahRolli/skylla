"""Erster Bewegungstest fuer den SO-101 Follower.

Bewegt nur Handgelenk-Drehung und Greifer, langsam und in kleinen Schritten.
Start: Arm liegt in der Ruheposition auf dem Tisch.
Abbrechen jederzeit mit Ctrl+C.
"""
import time

from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

PORT = "/dev/tty.usbmodem5AAF2879361"

config = SO101FollowerConfig(
    port=PORT,
    id="noah_follower",          # gleiche ID wie bei der Kalibrierung
    max_relative_target=5.0,     # max. 5 Grad pro Schritt, zur Sicherheit
)
robot = SO101Follower(config)
robot.connect(calibrate=False)

try:
    start = robot.get_observation()
    print("Startpositionen (Grad):")
    for k, v in start.items():
        if k.endswith(".pos"):
            print(f"  {k:20s} {v:7.1f}")

    def move_to(target: dict, seconds: float = 2.0):
        """Faehrt in kleinen Schritten zum Ziel."""
        steps = int(seconds * 30)
        now = robot.get_observation()
        for i in range(1, steps + 1):
            action = {
                k: now[k] + (target[k] - now[k]) * i / steps for k in target
            }
            robot.send_action(action)
            time.sleep(1 / 30)

    base = {k: v for k, v in start.items() if k.endswith(".pos")}

    print("Handgelenk dreht +20 Grad ...")
    move_to({**base, "wrist_roll.pos": base["wrist_roll.pos"] + 20})
    print("Handgelenk dreht -20 Grad ...")
    move_to({**base, "wrist_roll.pos": base["wrist_roll.pos"] - 20}, 3.0)
    print("Handgelenk zurueck ...")
    move_to(base)

    print("Greifer bewegt sich etwas ...")
    g = base["gripper.pos"]  # Skala 0-100
    move_to({**base, "gripper.pos": g + 15 if g < 50 else g - 15})
    print("Greifer zurueck ...")
    move_to(base)

    print("Fertig, alles hat funktioniert.")
finally:
    # Beim Trennen geht das Drehmoment aus: Arm in Ruheposition lassen!
    robot.disconnect()
