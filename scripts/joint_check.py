#!/usr/bin/env python3
"""Gelenk-Test: bewegt alle sechs Gelenke nacheinander ein kleines Stück hin und her.

Prüft, ob jedes Gelenk wirklich folgt, und eignet sich zum Vergleichen mit dem 3D-Modell.
Läuft auf dem Pi und geht über die Skylla-App, darum gelten alle Gelenkgrenzen. Vom Mac aus:

    scp ~/vsCode/skylla/scripts/joint_check.py skylla:/tmp/ && ssh -t skylla python3 /tmp/joint_check.py

Strg+C hält den Arm an Ort und Stelle an. Braucht nur Python.
"""
import getpass
import json
import sys
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8010"
TEMPO = 20.0      # Grad pro Sekunde
TAKT = 0.1        # s zwischen zwei Schritten
# Gelenk, Name, Ausschlag in Grad (Greifer in Prozent), was man sehen sollte
GELENKE = [
    ("shoulder_pan.pos", "Base", 15, "ganzer Arm dreht zur Seite"),
    ("shoulder_lift.pos", "Shoulder", 10, "Oberarm kippt vor und zurück"),
    ("elbow_flex.pos", "Elbow", 10, "Unterarm senkt und hebt sich"),
    ("wrist_flex.pos", "Wrist", 20, "Hand nickt"),
    ("wrist_roll.pos", "Wrist roll", 30, "Hand dreht sich um ihre Achse"),
    ("gripper.pos", "Gripper", 25, "Greifer geht auf und zu"),
]
cookie = ""


def call(pfad, daten=None):
    global cookie
    req = urllib.request.Request(URL + pfad, None if daten is None else json.dumps(daten).encode(),
                                 {"Content-Type": "application/json", "Cookie": cookie})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            neu = r.headers.get("Set-Cookie")
            if neu:
                cookie = neu.split(";")[0]
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            grund = json.load(e).get("detail", "")
        except ValueError:
            grund = ""
        sys.exit(f"Skylla lehnt ab ({e.code}): {grund}")
    except urllib.error.URLError as e:
        sys.exit(f"Skylla nicht erreichbar: {e.reason}")


def fahre(key, von, bis):
    """Sanft in kleinen Schritten, danach kurz warten und die echte Stellung zurückgeben."""
    schritte = max(1, round(abs(bis - von) / (TEMPO * TAKT)))
    for i in range(1, schritte + 1):
        s = call("/api/joint", {"key": key, "value": round(von + (bis - von) * i / schritte, 2)})
        if s["mode"] != "halten":
            sys.exit(f"Abgebrochen: Der Arm ist nicht mehr im Modus Hold ({s['state']}).")
        time.sleep(TAKT)
    time.sleep(0.7)
    return call("/api/status")["present"][key]


def aufrichten():
    s = call("/api/mode", {"mode": "halten"})
    ende = time.monotonic() + 15
    while time.monotonic() < ende:
        time.sleep(0.3)
        s = call("/api/status")
        if all(abs(s["present"][k] - s["target"][k]) < 6 for k in s["target"]):
            break
    time.sleep(0.7)
    return call("/api/status")


def main():
    call("/api/auth/login", {"password": getpass.getpass("Skylla-Passwort: ")})
    s = call("/api/status")
    if s["state"] not in ("bereit", "aktiv"):
        sys.exit(f"Arm nicht bereit: {s['state']} {s['error']}")
    print("\nDer Arm richtet sich gleich auf und bewegt sich. Platz rundherum frei?")
    input("Enter = los, Strg+C = abbrechen ")
    s = aufrichten()
    fehler = []
    for key, name, weg, sichtbar in GELENKE:
        mitte = s["target"][key]
        lo, hi = s["limits"][key]
        a, b = max(lo, mitte - weg), min(hi, mitte + weg)
        print(f"{name:<11}{sichtbar:<34}", end="", flush=True)
        oben = fahre(key, mitte, b)
        unten = fahre(key, b, a)
        fahre(key, a, mitte)
        soll, ist = b - a, oben - unten
        ok = soll > 0 and ist >= 0.7 * soll
        print(f"{'ok' if ok else 'PRÜFEN'}   Soll {soll:.0f}, gemessen {ist:.0f}")
        if not ok:
            fehler.append(name)
    print("\n" + ("Alle Gelenke folgen." if not fehler else "Folgen nicht richtig: " + ", ".join(fehler)))
    input("Enter = parken, Strg+C = so stehen lassen ")
    call("/api/mode", {"mode": "parken"})
    print("Parkt. Das dauert gut zehn Sekunden.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nAngehalten. Falls der Arm aufgerichtet ist, hält er seine Stellung. Parken geht in der Skylla-App.")
