"""Bewegungslogik für die Modi (ohne Hardware-Zugriff, gut testbar).

- l_pose():   aufrechte L-Stellung, Kamera schaut nach vorne
- Follow:     Handsteuerung mit einer Hand:
                Zeigefinger ausgestreckt  -> Arm folgt der Hand
                jede andere Haltung       -> Greifen: Abstand Daumen zu den übrigen Fingern
                                             steuert den Greifer stufenlos (offen = auf, Faust = zu)
                keine Hand (1,5 s)        -> folgt Noahs Gesicht bzw. dem gewählten Objekt (Argos)
              Selbst arbeiten (Sprachbefehl "search for …"): Hände werden ignoriert, der Arm
                schwenkt langsam hin und her, bis Argos den Gegenstand sieht, und peilt ihn dann an.
- Ramp:       sanfte, zeitgesteuerte Fahrt zu einer Pose (fürs Parken)
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field

from . import config

# --- Werte aus follow_hand.py (Stand 23.12.2026) ---------------------------
INVERT_PAN, INVERT_TILT, INVERT_LIFT, INVERT_REACH = True, False, False, False
NUTZE_SCHULTER, NUTZE_REICHWEITE = True, True
# Vor/zurück höchstens so viele Grad pro Kamerabild (30/s): 0.5 = 15°/s.
# Vorher ohne Grenze: Hand am Start zu klein -> Arm schnellte nach vorne.
REACH_MAX_SCHRITT = float(os.getenv("SKYLLA_REACH_STEP", "0.5"))
# Zurück darf schneller gehen als vor: kommt die Hand nah, weicht der Arm zügig aus (30°/s)
REACH_ZURUECK_SCHRITT = float(os.getenv("SKYLLA_REACH_BACK_STEP", "1.0"))
LIFT_GAIN, REACH_GAIN = 0.08, 25.0
ZIEL_GROESSE, GROESSE_TOTZONE = 0.22, 0.03
LIFT_LIMIT, REACH_LIMIT = 35.0, 30.0
GAIN, TILT_GAIN = 5.0, 6.0
HAND_GLAETTUNG, TOTZONE = 0.5, 0.12
PAN_LIMIT, TILT_LIMIT = 60.0, 40.0
STABIL = 5
GLAETTUNG, MAX_SCHRITT = 0.45, 4.0        # Befehl läuft weich hinter dem Ziel her
GREIFER_ZU, GREIFER_AUF = 5.0, 90.0
# Greifen: Abstand Daumenspitze zu Mittel-/Ring-/Kleinfingerspitze, relativ zur Handlänge.
# Der Zeigefinger zählt bewusst nicht mit: Zeigen verändert den Greifer dann nicht.
GRIFF_ZU, GRIFF_AUF = 0.45, 1.15
GRIFF_GLAETTUNG = 0.5
GREIFER_GANZ_ZU = 0.0
# Gesicht/Objekt folgen (aus Argos), wenn keine Hand im Bild ist
HAND_GNADE = 1.5               # s ohne Hand, bevor wieder dem Gesicht/Objekt gefolgt wird
ZIEL_SCALE = 1.4               # Tempo relativ zur Hand (Argos liefert ~8 statt 30 Bilder/s)
ZIEL_TOTZONE = TOTZONE * 1.5   # etwas grösser, damit der Arm nicht pendelt
PRO_BILD = 0.3                 # Anteil pro Kamerabild (~30/s statt ~8 Argos-Ergebnisse/s)
ABKLINGEN = 0.85               # Ablage pro Bild verkleinern (Arm bewegt sich schon hin)
# Ellbogen hilft beim Hoch/Runter: Unterarm heben, statt nur das Handgelenk zu kippen.
# Geht er bei Hand oben nach unten, in .env SKYLLA_INVERT_ELBOW=1 setzen.
NUTZE_ELLBOGEN = True
ELBOW_GAIN = 0.10
INVERT_ELBOW = os.getenv("SKYLLA_INVERT_ELBOW", "0") == "1"
# Grad um die L-Stellung (negativ = Unterarm hoch). Positiv = Unterarm runter: begrenzt, sonst sackt
# der Arm beim Folgen zu weit ab. Anpassbar mit SKYLLA_ELBOW_DOWN in .env.
ELBOW_MIN = -60.0
ELBOW_MAX = float(os.getenv("SKYLLA_ELBOW_DOWN", "15"))
# Zurückweichen (Hand nah an der Kamera) braucht den Ellbogen weiter unten: dafür gilt die alte Grenze
ELBOW_REACH_MAX = 40.0
# Suchen: so lange nichts gesehen -> langsam schwenken
# Suchmuster wie ein Rasenmäher in Spalten: in einer Spalte von unten nach oben (bzw. oben
# nach unten) schauen, dann ein Stück zur Seite, nächste Spalte in Gegenrichtung.
# Am Rand dreht die Seitwärtsrichtung um. Handgelenk + = Kamera schaut nach unten.
SUCH_WARTEN = 1.0              # s ohne Treffer, bevor gesucht wird
SUCH_TEMPO = 15.0              # Grad pro Sekunde zur Seite (Basis)
SUCH_PAN = 55.0                # bis so weit nach links/rechts
SUCH_SCHRITT = 18.0            # so weit zur Seite pro Spalte (Kamera sieht ~60° breit)
TILT_TEMPO = 20.0              # Grad pro Sekunde hoch/runter (Handgelenk)
SUCH_UNTEN, SUCH_OBEN = 65.0, 5.0     # Handgelenk: weit runter auf die Matte, oben knapp unter die Waagrechte
SUCH_TILT_LIMIT = 70.0                # beim Suchen darf das Handgelenk weiter abknicken als beim Folgen
# Suchhaltung: Arm zuerst hoch (Überblick von oben), dann nur Basis + Handgelenk bewegen.
# Ellbogen negativ = Unterarm hoch. Passt die Höhe nicht: in .env anpassen.
SUCH_SCHULTER = float(os.getenv("SKYLLA_SEARCH_SHOULDER", "0"))
SUCH_ELLBOGEN = float(os.getenv("SKYLLA_SEARCH_ELBOW", "-15"))
# Gefunden: Greifer kurz auf-zu-auf als Zeichen
SIGNAL_DAUER = 1.4
SIGNAL_TAKT = 0.35


def l_pose(rest: dict[str, float]) -> dict[str, float]:
    """L-Stellung; die Handgelenk-Drehung bleibt, wie sie ist (Kamera auf 12 Uhr)."""
    pose = {k: 0.0 for k in config.KEYS}
    pose["gripper.pos"] = 50.0
    pose["wrist_roll.pos"] = rest["wrist_roll.pos"]
    return pose


def smooth_step(command: dict[str, float], target: dict[str, float]) -> None:
    """Befehl einen Takt Richtung Ziel bewegen (begrenzt pro Takt)."""
    for k, ziel in target.items():
        delta = (ziel - command[k]) * GLAETTUNG
        command[k] += max(-MAX_SCHRITT, min(MAX_SCHRITT, delta))


def _clip(v: float, lim: float) -> float:
    return max(-lim, min(lim, v))


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


@dataclass
class Follow:
    """Handsteuerung. update() einmal pro neuem Kamerabild."""
    modus: str = "warten"               # warten | folgen | greifen
    kandidat: str | None = None
    zaehler: int = 0
    hand: list[float] = field(default_factory=lambda: [0.0, 0.0])
    groesse: float | None = None
    reach: float = 0.0
    griff: float | None = None
    greif_prozent: float = 0.0
    hand_zuletzt: float = 0.0
    quelle: str = "-"                   # hand | gesicht | objekt | -
    ziel_pos: list[float] | None = None
    suchen: bool = False                # Sprachbefehl "search for …": schwenken, bis gefunden
    such_richtung: float = 0.0          # zur Seite: +1 / -1 (0 = noch nicht gestartet)
    such_zeit: float = 0.0
    tilt_richtung: float = 1.0          # +1 = nach unten schauen, -1 = nach oben
    pan_ziel: float | None = None       # nächste Spalte
    signal_bis: float = 0.0             # Greifer-Zeichen läuft bis dann
    signal_greifer: float = 50.0        # Greiferstellung vor dem Zeichen
    signalisiert: bool = False          # pro Suche nur einmal
    gefunden: bool = False              # gefunden + Zeichen gegeben: Arm steht still, wartet auf "yes"/"no"
    such_ellbogen: float = SUCH_ELLBOGEN  # Suchhöhe ("higher"/"lower" ändert sie, arm.py speichert)
    zuletzt_gesehen: float = 0.0

    @property
    def sucht(self) -> bool:
        """Gerade am Schwenken (Gegenstand nicht im Bild)."""
        return self.suchen and self.quelle == "suche"

    @property
    def folgt(self) -> bool:
        return self.modus == "folgen"

    @property
    def greifen(self) -> bool:
        return self.modus == "greifen"

    def reset(self) -> None:
        self.__init__()

    def update(self, ziel: dict[str, float], lm: list[tuple[float, float]] | None, g: str,
               gesehen=None, selbst: bool = False) -> None:
        """gesehen: neues Argos-Ziel (Gesicht oder gewähltes Objekt) oder None.
        selbst: Arm arbeitet selbst (Suche) – Hände zählen dann nicht."""
        jetzt = time.monotonic()
        if jetzt < self.signal_bis:     # Gefunden-Zeichen: Greifer auf-zu-auf
            takt = int((self.signal_bis - jetzt) / SIGNAL_TAKT)
            ziel["gripper.pos"] = GREIFER_AUF if takt % 2 == 0 else 20.0
        elif self.signal_bis:
            ziel["gripper.pos"], self.signal_bis = self.signal_greifer, 0.0
            if self.suchen:
                self.gefunden = True    # Zeichen fertig: anhalten und auf Rückmeldung warten
        if self.gefunden:
            return
        if selbst:
            lm = None
        if lm:
            self.hand_zuletzt = jetzt
        if not lm:                      # keine Hand: Gesicht/Objekt folgen, sonst stehen bleiben
            self.kandidat, self.zaehler = None, 0
            if self.modus == "folgen":
                self.modus = "warten"
            if not selbst and jetzt - self.hand_zuletzt < HAND_GNADE:
                self.quelle = "-"
                return
            if gesehen is None:         # kein neues Argos-Ergebnis: trotzdem flüssig weiter
                if self.suchen and self.quelle == "suche":
                    self._schwenken(ziel, jetzt)
                elif self.ziel_pos is not None and self.quelle in ("gesicht", "objekt"):
                    self._nachfuehren(ziel)
                return
            if gesehen is False:        # Argos sieht nichts Passendes
                self.ziel_pos = None
                if self.suchen and jetzt - self.zuletzt_gesehen > SUCH_WARTEN:
                    self._schwenken(ziel, jetzt)
                else:
                    self.quelle = "-"
                return
            self.zuletzt_gesehen = jetzt
            if self.suchen and not self.signalisiert:   # zum ersten Mal gefunden -> Zeichen geben
                self.signalisiert = True
                self.signal_greifer = ziel["gripper.pos"]
                self.signal_bis = jetzt + SIGNAL_DAUER
            self.quelle = gesehen.quelle
            self.ziel_pos = [gesehen.cx, gesehen.cy]
            self._nachfuehren(ziel)
            return
        self.ziel_pos = None
        self.quelle = "hand" if self.modus == "folgen" else "-"
        if g == self.kandidat:
            self.zaehler += 1
        else:
            self.kandidat, self.zaehler = g, 1
        if self.zaehler >= STABIL:
            neu = "folgen" if g == "Zeigen" else "greifen"
            if neu != self.modus:
                self.modus, self.griff = neu, None
                if neu == "folgen":     # Glättung der Handposition neu starten
                    self.hand = [sum(p[0] for p in lm) / len(lm) - 0.5, sum(p[1] for p in lm) / len(lm) - 0.5]

        if self.modus == "greifen" and g != "Zeigen":
            laenge = max(_dist(lm[0], lm[9]), 1e-6)
            roh = sum(_dist(lm[4], lm[i]) for i in (12, 16, 20)) / 3 / laenge
            self.griff = roh if self.griff is None else self.griff + (roh - self.griff) * GRIFF_GLAETTUNG
            a = max(0.0, min(1.0, (self.griff - GRIFF_ZU) / (GRIFF_AUF - GRIFF_ZU)))
            if a < 0.10:
                a = 0.0
            self.greif_prozent = a * 100
            ziel["gripper.pos"] = GREIFER_GANZ_ZU + a * (GREIFER_AUF - GREIFER_GANZ_ZU)
            return
        if not (self.modus == "folgen" and g == "Zeigen"):
            return

        roh_x = sum(p[0] for p in lm) / len(lm) - 0.5
        roh_y = sum(p[1] for p in lm) / len(lm) - 0.5
        self.hand[0] += (roh_x - self.hand[0]) * HAND_GLAETTUNG
        self.hand[1] += (roh_y - self.hand[1]) * HAND_GLAETTUNG
        cx, cy = self.hand
        self._lenken(ziel, cx, cy, 1.0, TOTZONE)
        if NUTZE_REICHWEITE:  # kleine Hand = weit weg -> strecken
            roh = _dist(lm[0], lm[9])
            self.groesse = roh if self.groesse is None else self.groesse + (roh - self.groesse) * 0.3
            fehler = ZIEL_GROESSE - self.groesse
            if abs(fehler) > GROESSE_TOTZONE:
                roh_schritt = REACH_GAIN * fehler * (-1 if INVERT_REACH else 1)
                schritt = max(-REACH_ZURUECK_SCHRITT, min(REACH_MAX_SCHRITT, roh_schritt))
                neu = _clip(self.reach + schritt, REACH_LIMIT)
                dr, self.reach = neu - self.reach, neu
                ziel["shoulder_lift.pos"] = _clip(ziel["shoulder_lift.pos"] + dr, LIFT_LIMIT + REACH_LIMIT)
                ziel["elbow_flex.pos"] = max(ELBOW_MIN, min(ELBOW_REACH_MAX, ziel["elbow_flex.pos"] - 1.5 * dr))
                ziel["wrist_flex.pos"] = _clip(ziel["wrist_flex.pos"] + 0.5 * dr, TILT_LIMIT)

    def _nachfuehren(self, ziel: dict[str, float]) -> None:
        """Gesicht/Objekt in kleinen Schritten pro Kamerabild anpeilen statt ruckartig pro
        Argos-Ergebnis (~8/s). Die Ablage schrumpft, weil der Arm sich ja schon hinbewegt;
        das nächste Argos-Ergebnis setzt sie wieder richtig."""
        self._lenken(ziel, *self.ziel_pos, ZIEL_SCALE * PRO_BILD, ZIEL_TOTZONE)
        self.ziel_pos = [v * ABKLINGEN for v in self.ziel_pos]

    def weitersuchen(self, ziel: dict[str, float]) -> None:
        """Nach "no, wrong": weitersuchen, zuerst ein Stück zur Seite."""
        self.gefunden = self.signalisiert = False
        self.signal_bis, self.zuletzt_gesehen, self.ziel_pos = 0.0, 0.0, None
        richtung = self.such_richtung or 1.0
        self.pan_ziel = _clip(ziel["shoulder_pan.pos"] + richtung * SUCH_SCHRITT, SUCH_PAN)

    def _schwenken(self, ziel: dict[str, float], jetzt: float) -> None:
        """Suchmuster in Spalten: hoch/runter fahren, dann ein Stück zur Seite."""
        ziel["gripper.pos"] = GREIFER_GANZ_ZU      # beim Suchen immer mit geschlossenem Greifer
        if self.quelle != "suche":
            self.such_zeit = jetzt
        self.quelle = "suche"
        dt = min(0.3, jetzt - self.such_zeit)
        self.such_zeit = jetzt
        pan, tilt = ziel["shoulder_pan.pos"], ziel["wrist_flex.pos"]
        if self.such_richtung == 0:     # Start: Arm hoch, zuerst nach unten schauen, dann zur grösseren Seite
            self.such_richtung = -1.0 if pan > 0 else 1.0
            self.tilt_richtung = 1.0
            self.pan_ziel = pan
            ziel["shoulder_lift.pos"] = SUCH_SCHULTER
            ziel["elbow_flex.pos"] = max(ELBOW_MIN, min(ELBOW_MAX, self.such_ellbogen))
        if self.pan_ziel is not None and abs(self.pan_ziel - pan) > 0.5:   # zur nächsten Spalte
            schritt = SUCH_TEMPO * dt
            pan += max(-schritt, min(schritt, self.pan_ziel - pan))
            ziel["shoulder_pan.pos"] = pan
            return
        ende = SUCH_UNTEN if self.tilt_richtung > 0 else SUCH_OBEN
        tilt += self.tilt_richtung * TILT_TEMPO * dt
        if (tilt - ende) * self.tilt_richtung >= 0:  # Spalte fertig: umdrehen, ein Stück zur Seite
            tilt = ende
            self.tilt_richtung *= -1
            naechste = pan + self.such_richtung * SUCH_SCHRITT
            if abs(naechste) > SUCH_PAN:            # am Rand: Seitwärtsrichtung umkehren
                self.such_richtung *= -1
                naechste = pan + self.such_richtung * SUCH_SCHRITT
            self.pan_ziel = _clip(naechste, SUCH_PAN)
        ziel["wrist_flex.pos"] = _clip(tilt, SUCH_TILT_LIMIT)

    def _lenken(self, ziel: dict[str, float], cx: float, cy: float, scale: float, totzone: float) -> None:
        """Ziel (cx, cy relativ zur Bildmitte) in die Bildmitte holen: Basis, Handgelenk,
        Schulter und Ellbogen teilen sich die Arbeit."""
        if abs(cx) > totzone / 2:
            d = scale * GAIN * 2 * cx * (-1 if INVERT_PAN else 1)
            ziel["shoulder_pan.pos"] = _clip(ziel["shoulder_pan.pos"] - d, PAN_LIMIT)
        if abs(cy) > totzone / 2:
            d = scale * TILT_GAIN * 2 * cy * (-1 if INVERT_TILT else 1)
            grenze = SUCH_TILT_LIMIT if self.suchen else TILT_LIMIT   # nach dem Finden nicht hochspringen
            ziel["wrist_flex.pos"] = _clip(ziel["wrist_flex.pos"] + d, grenze)
        if NUTZE_SCHULTER:  # Schulter übernimmt nach und nach den Ausschlag des Handgelenks
            d = LIFT_GAIN * ziel["wrist_flex.pos"] * (-1 if INVERT_LIFT else 1)
            neu = _clip(ziel["shoulder_lift.pos"] + d, LIFT_LIMIT)
            if neu != ziel["shoulder_lift.pos"]:
                ziel["wrist_flex.pos"] -= LIFT_GAIN * ziel["wrist_flex.pos"]
            ziel["shoulder_lift.pos"] = neu
        if NUTZE_ELLBOGEN:  # Ellbogen übernimmt ebenfalls einen Teil -> Unterarm hebt/senkt sich
            d = ELBOW_GAIN * ziel["wrist_flex.pos"] * (-1 if INVERT_ELBOW else 1)
            neu = max(ELBOW_MIN, min(ELBOW_MAX, ziel["elbow_flex.pos"] + d))
            if neu != ziel["elbow_flex.pos"]:
                ziel["wrist_flex.pos"] -= ELBOW_GAIN * ziel["wrist_flex.pos"]
            ziel["elbow_flex.pos"] = neu


@dataclass
class Ramp:
    """Lineare Fahrt durch mehrere Posen: [(pose, sekunden), ...]."""
    start: dict[str, float]
    segmente: list[tuple[dict[str, float], float]]
    t0: float = field(default_factory=time.monotonic)

    def pose(self) -> tuple[dict[str, float], bool]:
        """Aktuelle Sollpose und ob die Fahrt fertig ist."""
        t = time.monotonic() - self.t0
        von = self.start
        for nach, dauer in self.segmente:
            if t < dauer:
                a = t / dauer
                return {k: von[k] + (nach[k] - von[k]) * a for k in nach}, False
            t -= dauer
            von = nach
        return dict(von), True
