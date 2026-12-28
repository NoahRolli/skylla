"""Verbindung zu Argos – dem eigenständigen Seh-Dienst (eigenes Projekt, eigener Prozess).

Skylla enthält selbst keine Bilderkennung. Argos (Gesichter, YOLO, eingelernte und frei
gesuchte Gegenstände, Bibliothek) läuft als HTTP-Dienst (Standard http://127.0.0.1:8020,
später auf Thoth) und bekommt von hier ~8 Kamerabilder pro Sekunde als JPEG.
Fällt Argos aus, läuft Skylla ohne Gesichter/Objekte weiter (Hand-Steuerung geht immer).

Einstellungen (.env):
  SKYLLA_ARGOS_URL    Adresse des Dienstes (Standard http://127.0.0.1:8020)
  SKYLLA_ARGOS_TOKEN  gleicher Token wie ARGOS_TOKEN bei Argos (nötig, sobald Argos nicht nur lokal läuft)
  SKYLLA_ARGOS_PERIOD Abstand der Bilder in Sekunden (Standard 0.12)
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit

import cv2

log = logging.getLogger("skylla.argos")

URL = os.getenv("SKYLLA_ARGOS_URL", "http://127.0.0.1:8020").rstrip("/")
TOKEN = os.getenv("SKYLLA_ARGOS_TOKEN", "")
ARGOS_PERIODE = float(os.getenv("SKYLLA_ARGOS_PERIOD", "0.12"))
MAX_BREITE = 960                 # grössere Bilder vor dem Senden verkleinern (Boxen werden zurückgerechnet)
JPEG_QUALITAET = 85
TIMEOUT = 5.0


@dataclass
class Seen:
    label: str                # Name (Gesicht) bzw. Klasse/gelernter Name (Objekt)
    conf: float
    cx: float                 # Mitte relativ zur Bildmitte, -0.5 .. +0.5
    cy: float
    size: float               # Höhe relativ zur Bildhöhe
    box: tuple[int, int, int, int]
    known: bool = True
    yolo: str = ""


@dataclass
class ArgosResult:
    seq: int = 0
    faces: list[Seen] = field(default_factory=list)
    objects: list[Seen] = field(default_factory=list)


class ArgosError(ValueError):
    """Argos hat abgelehnt oder ist nicht erreichbar (Text geht so ans Interface)."""


class _Http:
    """Kleiner HTTP-Client mit wiederverwendeter Verbindung (ein Objekt pro Thread)."""

    def __init__(self) -> None:
        u = urlsplit(URL)
        self._cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        self._host, self._port = u.hostname or "127.0.0.1", u.port
        self._basis = u.path
        self._conn = None
        self._lock = threading.Lock()

    def request(self, method: str, pfad: str, body: bytes | None = None,
                headers: dict | None = None, roh: bool = False):
        h = {"X-Argos-Token": TOKEN} if TOKEN else {}
        h.update(headers or {})
        with self._lock:
            for versuch in (1, 2):
                try:
                    if self._conn is None:
                        self._conn = self._cls(self._host, self._port, timeout=TIMEOUT)
                    self._conn.request(method, self._basis + pfad, body=body, headers=h)
                    r = self._conn.getresponse()
                    daten = r.read()
                    break
                except (OSError, http.client.HTTPException) as e:
                    self._conn = None
                    if versuch == 2:
                        raise ArgosError(f"Argos not reachable ({URL}): {e}") from e
        if r.status >= 400:
            try:
                detail = json.loads(daten).get("detail", "")
            except ValueError:
                detail = daten[:200].decode(errors="replace")
            raise ArgosError(str(detail) or f"Argos error {r.status}")
        return daten if roh else json.loads(daten or b"null")

    def get(self, pfad: str, roh: bool = False):
        return self.request("GET", pfad, roh=roh)

    def post(self, pfad: str, data: dict | None = None):
        return self.request("POST", pfad, json.dumps(data or {}).encode(),
                            {"Content-Type": "application/json"})


def _seen(d: dict, faktor: float) -> Seen:
    box = tuple(int(round(v * faktor)) for v in d["box"])
    return Seen(d["label"], d["conf"], d["cx"], d["cy"], d["size"], box, d.get("known", True), d.get("yolo", ""))


class Library:
    """Bibliothek in Argos (Fotos pro Gegenstand) – gleiche Methoden wie früher, nur übers Netz."""

    def __init__(self, http: _Http) -> None:
        self._h = http

    def items(self) -> list[dict]:
        return self._h.get("/library")["items"]

    def photos(self, sid: str) -> dict:
        return self._h.get(f"/library/{quote(sid, safe='')}")

    def photo(self, sid: str, art: str, datei: str) -> bytes:
        return self._h.get(f"/library/photo/{quote(sid, safe='')}/{quote(art, safe='')}/{quote(datei, safe='')}", roh=True)

    def save_item(self, category: str, name: str) -> str:
        return self._h.post("/library/item", {"category": category, "name": name})["id"]

    def add_photos(self, sid: str, kind: str, images: list[str]) -> int:
        return self._h.post("/library/upload", {"id": sid, "kind": kind, "images": images})["count"]

    def delete_photo(self, sid: str, kind: str, datei: str) -> None:
        self._h.post("/library/delete_photo", {"id": sid, "kind": kind, "file": datei})

    def delete_item(self, sid: str) -> None:
        self._h.post("/library/delete_item", {"id": sid})

    def category(self, gesagt: str) -> tuple[str, list[str]] | None:
        try:
            r = self._h.get("/library/category?q=" + quote(gesagt))
        except ArgosError:
            return None
        return (r["category"], r["members"]) if r.get("category") else None


class ArgosWorker:
    """Schickt die neuesten Kamerabilder an Argos und hält das letzte Ergebnis bereit.

    Gleiche Schnittstelle wie die frühere eingebaute Version: result, last_hit, show_found,
    search_label/search_members, feedback(), snapshot(), learn(), ...
    """

    def __init__(self) -> None:
        self.result = ArgosResult()
        self.face_ok = False
        self.obj_ok = False
        self.error = ""
        self.search_label: str | None = None     # was der Arm gerade sucht (geht mit jedem Bild mit)
        self.search_members: set[str] = set()     # bei Kategorien: alle Namen, die zählen
        self.last_hit: dict = {}                  # Suche -> (None, box, None, gefundener Name)
        self.show_found: str | None = None        # Arm hat gefunden: Treffer im Bild stehen lassen
        self._frame = None
        self._faktor = 1.0
        self._counts: dict = {}
        self._counts_t = 0.0
        self._labels: tuple[float, list[str], list[str]] = (0.0, [], [])
        self._http = _Http()                      # für das Interface (Lernen, Bibliothek)
        self._bild_http = _Http()                 # nur für den Bild-Thread
        self.library = Library(self._http)
        self._event = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="argos", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._event.set()

    def submit(self, frame) -> None:
        """Neuestes Bild übergeben (ältere werden einfach übersprungen)."""
        self._frame = frame
        self._event.set()

    # --- Bild-Thread -------------------------------------------------------
    def _senden(self, frame) -> None:
        h, w = frame.shape[:2]
        faktor = 1.0
        if w > MAX_BREITE:
            faktor = w / MAX_BREITE
            frame = cv2.resize(frame, (MAX_BREITE, int(h / faktor)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITAET])
        if not ok:
            return
        lbl = self.search_label
        suche = json.dumps({"label": lbl, "members": sorted(self.search_members or ({lbl} if lbl else set()))}
                           if lbl else {"label": None, "members": []})
        r = self._bild_http.request("POST", "/analyze", buf.tobytes(),
                                    {"Content-Type": "image/jpeg", "X-Argos-Search": suche})
        self._faktor = faktor
        self.face_ok, self.obj_ok, self.error = r["face_ok"], r["obj_ok"], r["error"]
        hit = r.get("hit")
        if lbl and hit:
            box = tuple(int(round(v * faktor)) for v in hit["box"])
            self.last_hit[lbl] = (None, box, None, hit["name"])
        elif not lbl:
            self.last_hit.clear()
        self.result = ArgosResult(self.result.seq + 1,
                                  [_seen(d, faktor) for d in r["faces"]],
                                  [_seen(d, faktor) for d in r["objects"]])

    def _run(self) -> None:
        fehler_seit = 0.0
        while not self._stop.is_set():
            if not self._event.wait(1.0):
                continue
            self._event.clear()
            frame = self._frame
            if frame is None:
                continue
            t0 = time.monotonic()
            try:
                self._senden(frame)
                fehler_seit = 0.0
            except ArgosError as e:
                if not fehler_seit:
                    log.warning("%s", e)
                    fehler_seit = t0
                self.face_ok = self.obj_ok = False
                self.error = "Argos offline – start it (Argos/scripts/install_service.sh)"
                if self.result.faces or self.result.objects:
                    self.result = ArgosResult(self.result.seq + 1)
                time.sleep(2.0)
                continue
            time.sleep(max(0.0, ARGOS_PERIODE - (time.monotonic() - t0)))

    # --- Suche / Lernen (vom Interface und vom Arm) ------------------------
    def feedback(self, label: str, richtig: bool) -> str:
        msg = self._http.post("/feedback", {"label": label, "ok": richtig})["message"]
        self.last_hit.pop(label, None)
        self._counts_t = 0.0
        return msg

    def snapshot(self) -> dict:
        return self._http.post("/snapshot")

    def _merken(self, r: dict) -> str:
        self._counts = {k: v for k, v in r.items() if k != "message"}
        self._counts_t = time.monotonic()
        self._labels = (0.0, [], [])          # Namen neu holen
        return r["message"]

    def learn(self, nr: int, label: str) -> str:
        return self._merken(self._http.post("/learn", {"nr": nr, "label": label}))

    def learn_box(self, box: tuple[float, float, float, float], label: str) -> str:
        return self._merken(self._http.post("/learn_box", {"box": list(box), "label": label}))

    def undo(self) -> str:
        return self._merken(self._http.post("/undo"))

    def _namen(self) -> tuple[list[str], list[str]]:
        t, known, free = self._labels
        if time.monotonic() - t > 10.0:
            try:
                r = self._http.get("/labels")
                known, free = r["known"], r["free"]
                self._labels = (time.monotonic(), known, free)
            except ArgosError:
                pass
        return known, free

    def known_labels(self) -> list[str]:
        return self._namen()[0]

    def free_labels(self) -> list[str]:
        return self._namen()[1]

    def counts(self) -> dict:
        """Zähler fürs Interface (aus der letzten Antwort; selten neu abgefragt)."""
        if time.monotonic() - self._counts_t > 5.0:
            self._counts_t = time.monotonic()
            try:
                h = self._http.get("/health")
                self._counts = {k: v for k, v in h.items()
                                if k not in ("face_ok", "obj_ok", "error", "free_labels")}
            except ArgosError:
                pass
        return dict(self._counts)
