"""Arm aufrichten und halten, damit die Handgelenk-Kamera nach vorne schaut.

In einem Terminal starten:   python hold_pose.py
Im zweiten Terminal dann:    python hand_tracking.py <Kameranummer>
Enter hier = Arm legt sich wieder in die Ruheposition und schaltet ab.
Mit den Tasten w/s kippst du das Handgelenk hoch/runter, falls die Kamera zu tief/hoch schaut.
"""
import time

from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

PORT = "/dev/tty.usbmodem5AAF2879361"
JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]

robot = SO101Follower(SO101FollowerConfig(port=PORT, id="noah_follower", max_relative_target=5.0))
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


try:
    rest = current()
    pose = {f"{j}.pos": 0.0 for j in JOINTS[:-1]}
    pose["gripper.pos"] = 50.0
    pose["wrist_roll.pos"] = rest["wrist_roll.pos"]   # Kamera bleibt, wie sie steht (12 Uhr)
    print(f"Handgelenk-Drehung bleibt bei {rest['wrist_roll.pos']:.1f} Grad")
    print("Arm richtet sich auf ...")
    move_to(pose, 5.0)
    print("Arm haelt. Jetzt im zweiten Terminal das Hand-Tracking starten.")
    while True:
        a = input("w = Kamera hoeher, s = tiefer, Enter = hinlegen und beenden: ").strip().lower()
        if a == "w":
            pose["wrist_flex.pos"] -= 10
        elif a == "s":
            pose["wrist_flex.pos"] += 10
        else:
            break
        move_to(pose, 1.0)
    print("Zurueck in die Ruheposition ...")
    parken(rest, {**pose, "wrist_flex.pos": 0.0})
finally:
    robot.disconnect()
