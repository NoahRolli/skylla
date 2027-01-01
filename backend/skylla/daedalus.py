"""Schickt die Stellung des Arms an Daedalus, das 3D-Modell der Wohnung.

Nur die sechs Gelenkwerte, nur in diese Richtung: Daedalus kann den Arm nicht steuern.
Bei Bewegung bis zu zehnmal pro Sekunde, sonst alle paar Sekunden. Läuft in einem eigenen
Thread und stört den Arm nicht, wenn Daedalus nicht erreichbar ist. Ohne Adresse
(SKYLLA_DAEDALUS_URL) oder Token-Datei ist die Funktion aus.
"""
from __future__ import annotations

import http.client
import json
import logging
import threading
import time
from urllib.parse import urlsplit

from . import config

log = logging.getLogger("skylla.daedalus")
TAKT = 0.1           # s zwischen zwei Blicken auf die Stellung
LEBENSZEICHEN = 5.0  # s: auch ohne Bewegung senden, damit Daedalus weiss, dass der Wert stimmt
SCHWELLE = 0.4       # Grad: kleinere Änderungen sind Rauschen der Servos
PAUSE = 15.0         # s Wartezeit, wenn Daedalus nicht erreichbar ist


class DaedalusPush:
    def __init__(self, arm) -> None:
        self.arm = arm
        self._stop = threading.Event()
        self._conn: http.client.HTTPConnection | None = None
        self._ok: bool | None = None      # letzter Zustand, damit nur Wechsel im Log stehen
        self._token = ""
        self._url = urlsplit(config.DAEDALUS_URL)

    def start(self) -> None:
        if not config.DAEDALUS_URL:
            return
        # Der Token darf nie unverschlüsselt durchs Netz
        if self._url.scheme != "https" and self._url.hostname not in ("127.0.0.1", "localhost"):
            log.error("Daedalus: SKYLLA_DAEDALUS_URL muss mit https:// beginnen, bleibt aus")
            return
        try:
            self._token = config.DAEDALUS_TOKEN_FILE.read_text().strip()
        except OSError:
            pass
        if not self._token:
            log.warning("Daedalus: Token-Datei fehlt, bleibt aus")
            return
        threading.Thread(target=self._run, name="daedalus", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        letzte: dict[str, float] | None = None
        gesendet = 0.0
        while not self._stop.wait(TAKT):
            if self.arm.robot is None:     # kein USB oder kein Strom: keine echten Werte
                continue
            pose = {k.removesuffix(".pos"): round(float(v), 1) for k, v in self.arm.present.items()}
            bewegt = letzte is None or any(abs(pose[k] - letzte[k]) >= SCHWELLE for k in pose)
            if not bewegt and time.monotonic() - gesendet < LEBENSZEICHEN:
                continue
            # Zweiter Versuch sofort: eine alte, von der Gegenseite geschlossene Verbindung ist normal
            if self._send(pose) or self._send(pose):
                letzte, gesendet = pose, time.monotonic()
            else:
                self._stop.wait(PAUSE)

    def _send(self, pose: dict[str, float]) -> bool:
        try:
            if self._conn is None:
                art = http.client.HTTPSConnection if self._url.scheme == "https" else http.client.HTTPConnection
                self._conn = art(self._url.hostname, self._url.port, timeout=3)
            self._conn.request("POST", "/api/arm", json.dumps(pose), {
                "Authorization": f"Bearer {self._token}", "Content-Type": "application/json"})
            antwort = self._conn.getresponse()
            antwort.read()
            ok, grund = antwort.status == 200, f"HTTP {antwort.status}"
        except (OSError, http.client.HTTPException) as e:
            ok, grund = False, type(e).__name__
        if not ok and self._conn is not None:
            self._conn.close()
            self._conn = None
        if ok and self._ok is not True:
            log.info("Daedalus: Stellung wird übertragen")
        elif not ok and self._ok is not False:
            log.warning("Daedalus nicht erreichbar (%s)", grund)
        self._ok = ok
        return ok
