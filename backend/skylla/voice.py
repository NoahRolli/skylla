"""Sprachsteuerung: Audio -> Text (Whisper, lokal) -> Befehl.

Zwei Wege, beide lokal (nichts geht ins Internet):
  1. SKYLLA_WYOMING=host:port gesetzt -> Whisper-Server von Metis (Wyoming-Protokoll, z. B. auf
     Thoth). Grösseres Modell, entlastet den Mac. Ist er nicht erreichbar, nimmt Skylla Weg 2.
  2. faster-whisper direkt hier (CPU, int8). Modell mit SKYLLA_WHISPER (tiny.en | base.en |
     small.en), Standard small.en (~480 MB, einmaliger Download beim ersten Befehl).

Kurze Wörter verwechselt Whisper gern ("park" -> "walk"). Darum: Befehlswörter als
Hotwords vorgeben, und was ankommt, wird dem ähnlichsten bekannten Befehl zugeordnet.

Befehle (Englisch), "Skylla," oder "hey Skylla" davor ist erlaubt:
  follow me | follow my hand | follow my face     -> folgen (Hand hat Vorrang, sonst Gesicht)
  search for / find / look for / where is <thing> -> selbst arbeiten: Gegenstand suchen und anpeilen
  follow the <thing>                              -> wie search
  stop | hold | freeze | wait                     -> anhalten, Arm hält die Stellung
  park | go to sleep | rest                       -> sanft hinlegen
  open / close (the) gripper                      -> Greifer
  emergency stop                                  -> NOT-STOPP (Drehmoment aus – Arm fällt!)
  yes / good job  bzw.  no / wrong                -> Rückmeldung nach "find": lernt dazu
  higher / lower                                  -> Unterarm höher/tiefer (beim Suchen: Suchhöhe merken)

Später kann Metis dieselben Befehle als Text an POST /api/voice/text schicken.
"""
from __future__ import annotations

import difflib
import logging
import os
import json
import re
import socket
import threading
import unicodedata
from dataclasses import dataclass

import numpy as np

log = logging.getLogger("skylla.voice")

RATE = 16000
MAX_SEKUNDEN = 12
MODELL = os.getenv("SKYLLA_WHISPER", "small.en")
WYOMING = os.getenv("SKYLLA_WYOMING", "").strip()          # z. B. 192.168.1.20:10300 (Wyoming-Whisper im Heimnetz)
BEFEHLSWOERTER = "Skylla park stop hold follow me find search gripper open close emergency yes no good wrong higher lower"

# Typische Hörfehler bei kurzen Befehlen -> gemeintes Wort (nur ganze Wörter)
VERHOERER = {
    "walk": "park", "work": "park", "bark": "park", "pack": "park", "perk": "park", "part": "park",
    "parked": "park", "parking": "park", "pork": "park", "mark": "park", "dark": "park", "pak": "park",
    "stopp": "stop", "stuff": "stop", "stab": "stop", "top": "stop", "shop": "stop", "step": "stop",
    "fellow": "follow", "hollow": "follow", "followed": "follow", "swallow": "follow", "fall": "follow",
    "old": "hold", "holt": "hold", "hole": "hold", "halt": "hold",
    "fine": "find", "fined": "find", "fight": "find", "font": "find",
    "griper": "gripper", "grabber": "gripper", "grip": "gripper",
    "silla": "skylla", "scylla": "skylla", "skyla": "skylla", "scilla": "skylla",
}
# Ganze kurze Sätze, falls die Regeln nichts finden: ähnlichster bekannter Befehl gewinnt
BEFEHLE = {
    "park": "park", "go to sleep": "park", "stop": "hold", "hold": "hold", "freeze": "hold",
    "follow me": "follow", "follow my hand": "follow", "follow my face": "follow",
    "open gripper": "grip_open", "open the gripper": "grip_open",
    "close gripper": "grip_close", "close the gripper": "grip_close",
}

# Wie man Dinge sagt -> YOLO-Klasse
ALIASE = {
    "phone": "cell phone", "mobile": "cell phone", "smartphone": "cell phone", "iphone": "cell phone",
    "mug": "cup", "glass": "wine glass", "computer": "laptop", "macbook": "laptop",
    "screen": "tv", "monitor": "tv", "television": "tv", "remote control": "remote",
    "plant": "potted plant", "flower": "potted plant", "ball": "sports ball",
    "human": "person", "somebody": "person", "someone": "person", "people": "person",
    "headphones": "headphones", "pen": "pen",
}
ICH = {"me", "myself", "my hand", "hand", "my face", "face", "the hand", "my hands",
       "you me", "my head", "head", "my end", "my and"}


@dataclass
class Intent:
    action: str            # follow | search | hold | park | grip_open | grip_close | estop | unknown
    label: str | None = None
    said: str = ""         # was als Gegenstand gesagt wurde (für Rückmeldung)


def _norm(t: str, verhoerer: bool = False) -> str:
    t = t.lower().replace("’", "'")
    t = re.sub(r"[^\w\s'-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if verhoerer:
        t = " ".join(VERHOERER.get(w, w) for w in t.split())
    t = re.sub(r"^(ok |okay |hey |hi )?(skylla|scylla|skyla|sky la|silla|scilla)\b ?", "", t)
    t = re.sub(r"^(please |can you |could you |now )+", "", t)
    t = re.sub(r" please$", "", t)
    return t.strip()


def _fold(t: str) -> str:
    """Kleinschreibung, Umlaute vereinfacht (Whisper schreibt "Männchen" als "mannchen")."""
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c)).replace("ß", "ss").strip()


def match_label(said: str, labels: list[str]) -> str | None:
    """Gesagtes Ding einem bekannten Label (YOLO-Klasse oder eingelernter Name) zuordnen."""
    s = _fold(re.sub(r"^(the|a|an|my|that|this) ", "", said.strip()))
    if not s:
        return None
    lower = {_fold(l): l for l in labels}
    if s in lower:
        return lower[s]
    if s in ALIASE and ALIASE[s] in lower:
        return lower[ALIASE[s]]
    # Teilwort: "lego iron man figure" ~ "Lego Iron Man", "iron man" ~ "Lego Iron Man"
    teil = [l for l in lower if l in s or s in l]
    if teil:
        return lower[max(teil, key=len)]
    nahe = difflib.get_close_matches(s, list(lower), n=1, cutoff=0.6)
    if nahe:
        return lower[nahe[0]]
    # Mehrzahl / Einzahl
    if s.endswith("s") and s[:-1] in lower:
        return lower[s[:-1]]
    return None


def parse(text: str, labels: list[str]) -> Intent:
    """Erst den Text, wie er ist; versteht das nichts, mit korrigierten Hörfehlern nochmal."""
    it = _parse(_norm(text), labels)
    if it.action == "unknown":
        it = _parse(_norm(text, verhoerer=True), labels)
    return it


def _parse(t: str, labels: list[str]) -> Intent:
    # Rückmeldung zur Suche ("yes, good job" / "no, that's wrong")
    if re.fullmatch(r"(yes|yeah|yep|yup|good|good job|well done|correct|right|that's it|that is it|"
                    r"perfect|great|exactly|nice)( (good|good job|well done|that's it|thank you|thanks|correct))*", t):
        return Intent("confirm")
    if re.fullmatch(r"(no|nope|nah|wrong|not that|that's wrong|that is wrong|that's not it|that is not it|"
                    r"incorrect|not it)( (no|wrong|that's wrong|not that|that's not it|search on|keep searching))*", t):
        return Intent("reject")
    if not t:
        return Intent("unknown")
    if re.search(r"\bemergency\b", t):
        return Intent("estop")
    m = re.search(r"\b(open|close|shut)\b.*\b(gripper|grip|hand|claw|fingers)\b", t) or \
        re.fullmatch(r"(open|close|shut)( it| up)?", t)
    if m:
        return Intent("grip_open" if m.group(1) == "open" else "grip_close")
    if re.fullmatch(r"(go |move |a (little|bit) )*(higher|up|upwards)( a bit| a little)?", t):
        return Intent("higher")
    if re.fullmatch(r"(go |move |a (little|bit) )*(lower|down|downwards)( a bit| a little)?", t):
        return Intent("lower")
    if re.search(r"\b(park|sleep|go to bed|rest|lie down|go home)\b", t):
        return Intent("park")
    m = re.search(r"\b(search for|search|find|look for|looking for|where is|where's|where are|"
                  r"point at|point to|show me|follow|track|watch)\b ?(.*)", t)
    if m:
        ding = m.group(2).strip()
        if m.group(1) in ("follow", "track", "watch") and (not ding or ding in ICH):
            return Intent("follow")
        if ding in ICH:
            return Intent("follow")
        if not ding:
            return Intent("unknown")
        ding = re.sub(r"^(the|a|an|my|that|this) ", "", ding)
        return Intent("search", match_label(ding, labels), said=ding)
    if re.search(r"\b(stop|hold|freeze|wait|halt|stay|don't move)\b", t):
        return Intent("hold")
    if re.search(r"\b(come back|come here|look at me)\b", t):
        return Intent("follow")
    nahe = difflib.get_close_matches(t, list(BEFEHLE), n=1, cutoff=0.75)
    if nahe:
        return Intent(BEFEHLE[nahe[0]])
    return Intent("unknown")


class Whisper:
    """faster-whisper, erst beim ersten Befehl geladen (spart Speicher, wenn nie gesprochen wird)."""

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()
        self.error = ""
        self.engine = "-"

    def _load(self):
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:
                raise RuntimeError("Speech recognition missing: pip install faster-whisper") from e
            log.info("Lade Whisper-Modell %s …", MODELL)
            self._model = WhisperModel(MODELL, device="cpu", compute_type="int8")
            log.info("Whisper bereit")
        return self._model

    def transcribe(self, audio: np.ndarray, labels: list[str]) -> str:
        if audio.size < RATE * 0.3:
            return ""
        if float(np.max(np.abs(audio))) < 0.01:      # Stille: Whisper würde sonst "Thank you." erfinden
            return ""
        audio = audio[: RATE * MAX_SEKUNDEN]
        if WYOMING:
            try:
                text = wyoming_transcribe(WYOMING, audio)
                self.engine = "metis"
                return text
            except OSError as e:
                log.warning("Wyoming-Server %s nicht erreichbar (%s) – nehme lokales Whisper", WYOMING, e)
        # Eingelernte Gegenstände zuerst (stehen vorne in labels), YOLO-Klassen nur ein paar
        hinweis = ("Voice commands for the robot arm Skylla: park. stop. follow me. find the "
                   + ", ".join(labels[:15]) + ". open the gripper. close the gripper.")
        with self._lock:
            model = self._load()
            segs, _ = model.transcribe(audio, language="en", beam_size=5, initial_prompt=hinweis,
                                       hotwords=BEFEHLSWOERTER, condition_on_previous_text=False,
                                       without_timestamps=True)
            self.engine = "local"
            return " ".join(s.text for s in segs).strip()


def decode_pcm(body: bytes) -> np.ndarray:
    """Browser schickt 16-kHz-Mono als Float32 (little endian)."""
    if len(body) % 4 or len(body) > RATE * MAX_SEKUNDEN * 4 + 4096:
        raise ValueError("Audio too long or malformed (max 12 s)")
    a = np.frombuffer(body, dtype="<f4").astype(np.float32)
    if not np.all(np.isfinite(a)):
        raise ValueError("Audio malformed")
    return np.clip(a, -1.0, 1.0)


def _wy_send(sock: socket.socket, typ: str, data: dict | None = None, payload: bytes = b"") -> None:
    """Ein Wyoming-Ereignis: JSON-Kopfzeile, dann Daten-JSON, dann Nutzdaten (Audio)."""
    daten = json.dumps(data or {}).encode()
    kopf = {"type": typ, "version": "1.5.0", "data_length": len(daten)}
    if payload:
        kopf["payload_length"] = len(payload)
    sock.sendall(json.dumps(kopf).encode() + b"\n" + daten + payload)


def _wy_read(f) -> tuple[str, dict]:
    zeile = f.readline()
    if not zeile:
        raise OSError("connection closed")
    kopf = json.loads(zeile)
    data = dict(kopf.get("data") or {})
    if kopf.get("data_length"):
        data.update(json.loads(f.read(kopf["data_length"])))
    if kopf.get("payload_length"):
        f.read(kopf["payload_length"])
    return kopf.get("type", ""), data


def wyoming_transcribe(adresse: str, audio: np.ndarray, timeout: float = 15.0) -> str:
    """Audio an einen Wyoming-Whisper-Server (Home Assistant / Metis) schicken, Text zurück."""
    host, _, port = adresse.rpartition(":")
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    fmt = {"rate": RATE, "width": 2, "channels": 1}
    with socket.create_connection((host, int(port)), timeout=timeout) as sock:
        _wy_send(sock, "transcribe", {"language": "en"})
        _wy_send(sock, "audio-start", fmt)
        for i in range(0, len(pcm), 4096):
            _wy_send(sock, "audio-chunk", fmt, pcm[i:i + 4096])
        _wy_send(sock, "audio-stop", {})
        f = sock.makefile("rb")
        for _ in range(50):
            typ, data = _wy_read(f)
            if typ == "transcript":
                return str(data.get("text", "")).strip()
    raise OSError("no transcript")
