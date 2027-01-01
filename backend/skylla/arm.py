"""ArmService – der einzige Teil von Skylla, der mit dem SO-101 spricht.

Ein Thread mit 30 Hz. Er sucht den Arm selbst (USB eingesteckt?), merkt fehlenden
Strom (Motoren antworten nicht) und verbindet sich automatisch neu.

Zustände:  kein_usb -> kein_strom -> bereit (Drehmoment aus) -> aktiv
           notstopp  (jederzeit; bleibt bis "Quittieren", auch über Neuverbindungen)
Modi (nur im Zustand aktiv):  halten | folgen | parken
Folgen gibt es zweimal: mit Hand (normal) oder "selbst" (Sprachbefehl "search for …":
Hände zählen nicht, der Arm sucht den Gegenstand und peilt ihn an).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from types import SimpleNamespace

from serial.tools import list_ports

from . import config
from .modes import ELBOW_MAX, ELBOW_MIN, SUCH_ELLBOGEN, Follow, Ramp, l_pose, smooth_step
from .vision import VisionService

log = logging.getLogger("skylla.arm")
WCH_VID = 0x1A86          # QinHeng CH343 auf dem Waveshare Bus-Servo-Adapter
AUFRICHTEN_TEMPO = 40.0   # Grad pro Sekunde beim Aufrichten in die L-Stellung
MAX_FEHLER = 5            # so viele Fehler in Folge -> Verbindung gilt als verloren


def find_port() -> str | None:
    if config.SERIAL_PORT:
        return config.SERIAL_PORT if os.path.exists(config.SERIAL_PORT) else None
    ports = list(list_ports.comports())
    for p in ports:
        if p.vid == WCH_VID:
            return p.device
    for p in ports:
        if "usbmodem" in p.device or "ttyACM" in p.device:   # macOS bzw. Linux
            return p.device
    return None


REST_FILE = config.ROOT / "data" / "ruheposition.json"   # nur per Knopf gespeichert


def _save_rest(rest: dict[str, float]) -> None:
    """Ruheposition merken, damit nach einem Neustart sauber geparkt werden kann."""
    try:
        REST_FILE.parent.mkdir(parents=True, exist_ok=True)
        REST_FILE.write_text(json.dumps(rest))
    except OSError as e:
        log.warning("Ruheposition nicht gespeichert: %s", e)


SETTINGS_FILE = config.ROOT / "data" / "settings.json"


def _save_settings(neu: dict) -> None:
    try:
        daten = load_settings()
        daten.update(neu)
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(daten))
    except OSError as e:
        log.warning("Einstellungen nicht gespeichert: %s", e)


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _load_limits() -> dict[str, tuple[float, float]]:
    """Harte Gelenkgrenzen: sichere Standardwerte aus config, überschrieben von den
    selbst abgemessenen Tischgrenzen in settings.json ("limits": {key: [lo, hi]})."""
    grenzen = {k: tuple(v) for k, v in config.LIMITS.items()}
    for k, lohi in load_settings().get("limits", {}).items():
        if k in grenzen and isinstance(lohi, (list, tuple)) and len(lohi) == 2:
            lo, hi = float(lohi[0]), float(lohi[1])
            if lo < hi:
                grenzen[k] = (lo, hi)
    return grenzen


def _load_rest() -> dict[str, float] | None:
    try:
        data = json.loads(REST_FILE.read_text())
        return {k: float(data[k]) for k in config.KEYS}
    except (OSError, ValueError, KeyError):
        return None


class ArmError(RuntimeError):
    """Befehl im aktuellen Zustand nicht erlaubt (Text geht ans Frontend)."""


class ArmService:
    def __init__(self, vision: VisionService) -> None:
        self.vision = vision
        self.lock = threading.RLock()
        self.robot = None
        self.port: str | None = None
        self.state = "kein_usb"
        self.mode = "-"
        self.error = ""
        self.present = {k: 0.0 for k in config.KEYS}
        self.target: dict[str, float] = {}
        self.command: dict[str, float] = {}
        self.rest: dict[str, float] | None = None
        self.follow = Follow()
        self._ramp: Ramp | None = None
        self._aufrichten: Ramp | None = None   # sanft in die L-Stellung (statt Sprung mit 120°/s)
        self._estop = False
        self._fails = 0
        self._tick_n = 0
        self._last_seq = -1
        self._argos_seq = -1
        self._argos_min_seq = 0
        self.target_label: str | None = None      # None = Noahs Gesicht folgen, sonst Objektklasse
        self.target_members: set[str] = set()     # Gegenstände, die als Ziel zählen (Kategorie: mehrere)
        self.search_elbow = float(load_settings().get("search_elbow2", SUCH_ELLBOGEN))  # Suchhöhe
        self.limits = _load_limits()           # harte Gelenkgrenzen (Tischgrenzen aus settings.json)
        self.selbst = False                       # True = arbeitet selbst (Suche), Hände zählen nicht
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="arm", daemon=True)

    # ===== API (aus dem Webserver aufgerufen) ==================================
    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Beim Beenden: sanft parken, dann Drehmoment aus."""
        if self.state == "aktiv":
            try:
                self.set_mode("parken")
                ende = time.monotonic() + 15
                while self.state == "aktiv" and time.monotonic() < ende:
                    time.sleep(0.1)
            except ArmError:
                pass
        self._stop.set()
        self._thread.join(timeout=3)
        with self.lock:
            self._drop("Service stopped")

    def estop(self) -> None:
        with self.lock:
            self._estop = True
            self._torque_off()
            self.mode, self._ramp = "-", None
            if self.robot is not None:
                self.state = "notstopp"
        log.warning("NOT-STOPP")

    def reset_estop(self) -> None:
        with self.lock:
            self._estop = False
            if self.state == "notstopp":
                self.state = "bereit"

    def set_mode(self, mode: str, selbst: bool = False) -> None:
        with self.lock:
            if self.state == "notstopp":
                raise ArmError("Emergency stop active – reset it first")
            if self.state not in ("bereit", "aktiv"):
                raise ArmError("Arm not connected")
            self.error = ""
            if mode in ("halten", "folgen"):
                if self.state == "bereit":
                    self._activate()
                if self.mode not in ("halten", "folgen"):
                    self.target = l_pose(self.rest)
                    weg = max(abs(self.target[k] - self.command[k]) for k in self.target)
                    self._aufrichten = Ramp(dict(self.command), [(dict(self.target), max(1.5, weg / AUFRICHTEN_TEMPO))])
                self.follow.reset()
                self.mode, self._ramp = mode, None
                self.selbst = selbst and mode == "folgen"
            elif mode == "parken":
                self._aufrichten = None
                if self.state != "aktiv":
                    return
                mitte = dict(self.command)
                mitte["shoulder_pan.pos"] = 0.0
                mitte["wrist_flex.pos"] = 0.0
                self._ramp = Ramp(dict(self.command), [(mitte, 3.0), (dict(self.rest), 8.0)])
                self.mode, self.selbst = "parken", False
            else:
                raise ArmError(f"Unknown mode: {mode}")
            # Argos merkt sich Treffer nur, solange der Arm selbst sucht (für "yes"/"no")
            self.vision.argos.search_label = self.target_label if self.selbst else None
            self.vision.argos.show_found = None

    def save_rest(self) -> None:
        """Aktuelle Lage als Ruheposition speichern – nur wenn der Arm locker daliegt."""
        with self.lock:
            if self.state != "bereit":
                raise ArmError("Only when Ready: fold the arm down relaxed, then save")
            _save_rest(dict(self.present))
            self.error = ""
        log.info("Ruheposition gespeichert: %s", self.present)

    def no_viewer(self) -> None:
        """Totmann: Schaut niemand mehr zu (letzter Browser zu), hört der Arm auf zu folgen."""
        with self.lock:
            if self.mode == "folgen":
                self.mode, self.selbst = "halten", False
                log.info("Kein Browser mehr verbunden – Folgen gestoppt, Arm hält")

    def set_target(self, label: str | None, members: list[str] | None = None) -> None:
        """Wem folgen, wenn keine Hand da ist: None = Noahs Gesicht, sonst ein Gegenstand.
        members: bei einer Kategorie ("Lego minifigure") alle Gegenstände darin; label = Anzeige."""
        with self.lock:
            self.target_label = label or None
            self.target_members = set(members or ([label] if label else []))
            self.vision.target_label = self.target_label
            self.vision.target_members = self.target_members
            # Geht mit jedem Bild an Argos; frei eingelernte Gegenstände tastet Argos dann selbst ab
            self.vision.argos.search_members = self.target_members
            self.follow.ziel_pos = None

    # ----- Sprachbefehle ------------------------------------------------------
    def follow_me(self) -> None:
        """Wieder der Hand folgen (ohne Hand: dem Gesicht)."""
        with self.lock:
            self.set_target(None)
            self.set_mode("folgen")

    def search(self, label: str, members: list[str] | None = None) -> None:
        """Selbst arbeiten: Gegenstand (oder irgendeinen aus einer Kategorie) suchen und anpeilen."""
        with self.lock:
            self.set_target(label, members)
            self.set_mode("folgen", selbst=True)
            self.follow.suchen = True
            self.follow.such_ellbogen = self.search_elbow
            self.target["gripper.pos"] = 0.0      # Suchen immer mit geschlossenem Greifer

    def feedback(self, richtig: bool) -> str:
        """Rückmeldung zur Suche: richtig -> lernen und stehen bleiben, falsch -> merken, weitersuchen."""
        with self.lock:
            if not (self.selbst and self.mode == "folgen" and self.target_label):
                raise ArmError("Not searching right now")
            label = self.target_label
        argos = self.vision.argos
        try:
            msg = argos.feedback(label, richtig)
        except ValueError as e:
            if "Nothing found" not in str(e):
                raise ArmError(str(e)) from e
            # Kein Ausschnitt gemerkt (z. B. Treffer schon wieder weg): trotzdem weitermachen
            msg = "Okay" if richtig else f"Okay – searching on for {label}"
        with self.lock:
            argos.show_found = None
            # Ergebnisse von vor der Rückmeldung ignorieren (sonst "findet" er sofort das Alte)
            self._argos_min_seq = argos.result.seq + 2
            if richtig:
                self.set_mode("halten")
            else:
                self.follow.weitersuchen(self.target)
        return msg

    def change_height(self, hoeher: bool) -> str:
        """Sprachbefehl "higher"/"lower": Unterarm 10° hoch/runter. Beim Suchen wird die
        Suchhöhe gespeichert und gilt auch für die nächsten Suchen."""
        schritt = -10.0 if hoeher else 10.0      # Ellbogen negativ = Unterarm hoch
        with self.lock:
            if self.state != "aktiv" or self.mode not in ("halten", "folgen"):
                raise ArmError("Arm is not active")
            neu = max(ELBOW_MIN, min(ELBOW_MAX, self.target["elbow_flex.pos"] + schritt))
            self.target["elbow_flex.pos"] = neu
            if self.selbst and self.mode == "folgen":
                self.search_elbow = self.follow.such_ellbogen = neu
                _save_settings({"search_elbow2": neu})
        return "Higher" if hoeher else "Lower"

    def hold(self) -> None:
        with self.lock:
            if self.state != "aktiv" or self.mode == "halten":
                return                  # "stop" soll einen lockeren Arm nicht aufstellen
            self.set_mode("halten")

    def set_gripper(self, offen: bool) -> None:
        with self.lock:
            if self.state != "aktiv" or self.mode not in ("halten", "folgen"):
                raise ArmError("Gripper only while the arm is active (Hold or Follow)")
            self.target["gripper.pos"] = 90.0 if offen else 0.0

    def set_hand(self, auswahl: str) -> None:
        """Welche Hand steuert: links | rechts | beide. Wird gespeichert."""
        if auswahl not in ("links", "rechts", "beide"):
            raise ArmError("Hand: left, right or both")
        self.vision.hand_select = auswahl
        _save_settings({"hand": auswahl})

    def _argos_ziel(self):
        """Neues Argos-Ergebnis -> Ziel (cx, cy, quelle), False wenn nichts Passendes, None wenn alt."""
        r = self.vision.argos.result
        if r.seq == self._argos_seq:
            return None
        if r.seq < self._argos_min_seq:
            self._argos_seq = r.seq
            return False
        self._argos_seq = r.seq
        if self.target_label:
            treffer = [o for o in r.objects if o.label in self.target_members]
            if not treffer:
                return False
            o = max(treffer, key=lambda o: o.conf)
            return SimpleNamespace(cx=o.cx, cy=o.cy, quelle="objekt")
        bekannte = [f for f in r.faces if f.known]
        if not bekannte:
            return False
        f = max(bekannte, key=lambda f: f.size)          # das grösste (nächste) bekannte Gesicht
        return SimpleNamespace(cx=f.cx, cy=f.cy, quelle="gesicht")

    def set_joint(self, key: str, value: float) -> None:
        with self.lock:
            if self.mode != "halten":
                raise ArmError("Joints can only be set in Hold mode")
            if key not in self.limits:
                raise ArmError(f"Unknown joint: {key}")
            lo, hi = self.limits[key]
            self.target[key] = max(lo, min(hi, float(value)))

    def set_limit(self, key: str, side: str) -> None:
        """Tischgrenze setzen: die aktuelle Ist-Position wird neue Unter- (min) oder Obergrenze
        (max). Nur im Zustand "bereit" – dann ist das Drehmoment aus und du führst das Gelenk
        von Hand bis kurz vor den Tisch, bevor du speicherst."""
        with self.lock:
            if key not in config.LIMITS:
                raise ArmError(f"Unknown joint: {key}")
            if side not in ("min", "max"):
                raise ArmError("side must be min or max")
            if self.state != "bereit":
                raise ArmError("Set limits in Ready: torque is off, guide the joint by hand first")
            ist = round(float(self.present[key]), 1)
            lo, hi = self.limits[key]
            neu = (ist, hi) if side == "min" else (lo, ist)
            if neu[0] >= neu[1]:
                raise ArmError("Lower limit must stay below the upper limit")
            self.limits[key] = neu
            self._persist_limits()
            self.error = ""

    def reset_limit(self, key: str) -> None:
        """Tischgrenze eines Gelenks auf den sicheren Standard aus config zurücksetzen."""
        with self.lock:
            if key not in config.LIMITS:
                raise ArmError(f"Unknown joint: {key}")
            self.limits[key] = tuple(config.LIMITS[key])
            self._persist_limits()
            self.error = ""

    def _persist_limits(self) -> None:
        """Nur die vom Standard abweichenden Grenzen in settings.json ablegen."""
        abweichend = {k: [lo, hi] for k, (lo, hi) in self.limits.items()
                      if (lo, hi) != tuple(config.LIMITS[k])}
        _save_settings({"limits": abweichend})

    def _clamp(self, pose: dict[str, float]) -> None:
        """Jeden Gelenkwert hart in die Grenze zwingen (in place) – letzte Sicherung vor dem Arm."""
        for k in pose:
            lo, hi = self.limits.get(k, config.LIMITS.get(k, (-1e9, 1e9)))
            if pose[k] < lo:
                pose[k] = lo
            elif pose[k] > hi:
                pose[k] = hi

    def _send(self, pose: dict[str, float]) -> None:
        """Pose hart begrenzen und an den Arm schicken – der einzige Weg zu den Motoren."""
        self._clamp(pose)
        self.robot.send_action(pose)

    def status(self) -> dict:
        with self.lock:
            return {
                "state": self.state, "mode": self.mode, "error": self.error,
                "port": self.port, "estop": self._estop,
                "present": dict(self.present), "target": dict(self.target),
                "following": self.follow.folgt if self.mode == "folgen" else False,
                "gripping": self.follow.greifen if self.mode == "folgen" else False,
                "source": self.follow.quelle if self.mode == "folgen" else "-",
                "target_label": self.target_label,
                "autonomous": self.selbst and self.mode == "folgen",
                "searching": self.mode == "folgen" and self.follow.sucht,
                "found": self.mode == "folgen" and self.selbst and self.follow.gefunden,
                "grip_pct": round(self.follow.greif_prozent),
                "can_restart": self.state != "aktiv" and not self._estop,
                "rest_saved": REST_FILE.exists(),
                "limits": {k: list(v) for k, v in self.limits.items()},
            }

    # ===== Thread ======================================================
    def _run(self) -> None:
        while not self._stop.is_set():
            t0 = time.monotonic()
            if self.robot is None:
                self._try_connect()
                time.sleep(1.0)
                continue
            try:
                with self.lock:
                    self._tick()
                self._fails = 0
            except Exception as e:  # Bus-Fehler, USB gezogen, Strom weg ...
                self._fails += 1
                log.warning("Arm-Fehler %d/%d: %s", self._fails, MAX_FEHLER, e)
                if self._fails >= MAX_FEHLER:
                    with self.lock:
                        self._drop(str(e))
            time.sleep(max(0.0, 1 / config.LOOP_HZ - (time.monotonic() - t0)))

    def _tick(self) -> None:
        self._tick_n += 1
        if self._tick_n % config.READ_EVERY == 0 or self.state != "aktiv":
            obs = self.robot.get_observation()
            self.present = {k: float(obs[k]) for k in config.KEYS}
        if self.state != "aktiv":
            return
        if self._aufrichten is not None and self.mode in ("halten", "folgen"):
            # Erst ruhig aufrichten, dann folgen (Hand/Gesicht zählen erst danach)
            pose, fertig = self._aufrichten.pose()
            self.command = pose
            self._send(self.command)
            if fertig:
                self._aufrichten = None
                self.follow.reset()
            return
        if self.mode == "folgen":
            hand = self.vision.hand
            if hand.seq != self._last_seq:      # nur pro neuem Kamerabild
                self._last_seq = hand.seq
                self.follow.update(self.target, hand.landmarks, hand.gesture, self._argos_ziel(),
                                   selbst=self.selbst)
            self.vision.argos.show_found = self.target_label if (self.selbst and self.follow.gefunden) else None
        if self.mode == "parken" and self._ramp is not None:
            pose, fertig = self._ramp.pose()
            self.command = pose
            self._send(self.command)
            angekommen = all(abs(self.present[k] - self.rest[k]) < 4.0 for k in self.rest)
            if fertig and angekommen:
                self._torque_off()
                self.state, self.mode, self._ramp = "bereit", "-", None
            elif fertig and time.monotonic() - self._ramp.t0 > 16.0:
                # Ruheposition nicht erreicht: NICHT loslassen (sonst fällt der Arm), weiter halten
                self.target, self.mode, self._ramp = dict(self.rest), "halten", None
                weg = max(self.rest, key=lambda k: abs(self.present[k] - self.rest[k]))
                self.error = f"Rest pose not reached ({weg}) – arm is holding. Lay it down by hand, then E-Stop."
                log.warning(self.error)
            return
        smooth_step(self.command, self.target)
        self._send(self.command)

    # ===== Hilfsfunktionen (Lock wird gehalten) ===============================
    def _try_connect(self) -> None:
        from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

        port = find_port()
        with self.lock:
            self.port = port
            if port is None:
                self.state, self.error = "kein_usb", "Arm not plugged in"
                return
        robot = SO101Follower(SO101FollowerConfig(
            port=port, id=config.ROBOT_ID, position_p_coefficient=config.P_COEFF))
        try:
            robot.bus.connect()
            torque = robot.bus.sync_read("Torque_Enable", normalize=False, num_retry=2)
            haelt = any(int(v) == 1 for v in torque.values())
            if haelt:
                # Arm steht noch unter Drehmoment (z. B. nach einem Neustart des Dienstes):
                # NICHT neu konfigurieren – das würde das Drehmoment kurz abschalten und der
                # Arm fiele herunter. Einfach die aktuelle Position weiterhalten.
                pos = robot.bus.sync_read("Present_Position", num_retry=2)
                robot.bus.sync_write("Goal_Position", pos)
            else:
                robot.bus.disconnect(disable_torque=False)
                robot.connect(calibrate=False)              # Arm liegt locker: normal konfigurieren
                robot.bus.disable_torque(num_retry=2)       # schlaff bis zur Aktivierung
                pos = robot.bus.sync_read("Present_Position", num_retry=2)
        except Exception as e:
            try:
                robot.bus.disconnect(disable_torque=False)
            except Exception:
                pass
            with self.lock:
                self.state = "kein_strom"
                self.error = f"Motors not responding (12 V on? port busy?) – {str(e)[:120]}"
            return
        with self.lock:
            self.robot, self._fails = robot, 0
            self.present = {f"{k}.pos": float(v) for k, v in pos.items()}
            self.mode, self.error = "-", ""
            if haelt:
                self.command = dict(self.present)
                self.target = dict(self.present)
                self.rest = _load_rest() or dict(self.present)
                self.state, self.mode = "aktiv", "halten"
                log.info("Arm hielt noch – Position übernommen (Modus Halten)")
            else:
                self.state = "notstopp" if self._estop else "bereit"
        log.info("Arm verbunden an %s", port)

    def _activate(self) -> None:
        """Drehmoment einschalten, ohne dass der Arm springt."""
        pos = self.robot.bus.sync_read("Present_Position", num_retry=2)
        self.robot.bus.sync_write("Goal_Position", pos)
        self.robot.bus.enable_torque(num_retry=2)
        self.present = {f"{k}.pos": float(v) for k, v in pos.items()}
        self.command = dict(self.present)
        # Parken fährt in die gespeicherte Ruheposition (Arm zusammengefaltet).
        # Ohne gespeicherte Position: dorthin, wo der Arm beim Aktivieren lag.
        self.rest = _load_rest() or dict(self.present)
        self.state = "aktiv"

    def _torque_off(self) -> None:
        if self.robot is None:
            return
        try:
            self.robot.bus.disable_torque(num_retry=3)
        except Exception as e:
            log.error("Drehmoment aus fehlgeschlagen: %s", e)
        if self.state == "aktiv":
            self.state = "bereit"

    def _drop(self, reason: str) -> None:
        if self.robot is not None:
            try:
                self.robot.bus.disconnect(disable_torque=True)
            except Exception:
                try:
                    self.robot.bus.disconnect(disable_torque=False)
                except Exception:
                    pass
        self.robot, self.mode, self._ramp = None, "-", None
        self.state = "kein_usb" if find_port() is None else "kein_strom"
        self.error = reason[:200]
        log.warning("Arm getrennt: %s", reason)
