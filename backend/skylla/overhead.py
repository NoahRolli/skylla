"""Kamera von oben auf den Arbeitsplatz (Raspberry Pi Camera Module 3 am CAM/DISP-Anschluss).

Solche Kameras laufen über libcamera, OpenCV sieht sie nicht. Darum liefert rpicam-vid
fertige JPEG-Bilder, die hier nur weitergereicht werden. Das Programm läuft nur, solange
Skylla wach ist (gleiche Regel wie bei der Armkamera), sonst ist die Kamera ganz aus.
Ohne rpicam-vid (z. B. auf dem Mac) gibt es diese Ansicht nicht.
"""
from __future__ import annotations

import logging
import os
import select
import shutil
import subprocess
import threading

from . import config

log = logging.getLogger("skylla.overhead")
KEIN_BILD = 6.0      # s ohne neues Bild: Programm neu starten
NOCHMAL = 20.0       # s bis zum nächsten Versuch nach einem Fehler
MAX_PUFFER = 8_000_000


def split_jpegs(buf: bytearray) -> list[bytes]:
    """Alle vollständigen JPEGs aus dem Puffer nehmen, angefangene bleiben stehen."""
    bilder = []
    while True:
        a = buf.find(b"\xff\xd8")
        if a < 0:
            del buf[:-1]
            return bilder
        b = buf.find(b"\xff\xd9", a + 2)
        if b < 0:
            del buf[:a]
            return bilder
        bilder.append(bytes(buf[a:b + 2]))
        del buf[:b + 2]


class OverheadCamera:
    def __init__(self) -> None:
        self.available = config.OVERHEAD and shutil.which("rpicam-vid") is not None
        self.ok = False
        self.error = ""
        self.wach = lambda: True            # setzt main.py (Ruhemodus)
        self._jpeg: bytes | None = None
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.available:
            self._thread = threading.Thread(target=self._run, name="overhead", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def status(self) -> dict:
        return {"available": self.available, "ok": self.ok, "error": self.error}

    def latest_jpeg(self, timeout: float = 1.0) -> bytes | None:
        with self._cond:
            neu = self._cond.wait(timeout)
            return self._jpeg if neu and self.ok else None

    # --- intern ----------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.is_set():
            if not self.wach():
                self.error = "Sleeping – wakes when the page is open"
                self._stop.wait(0.5)
                continue
            bilder = self._aufnehmen()
            self.ok = False
            if not bilder and not self._stop.is_set() and self.wach():
                self.error = "Top camera not found – check the ribbon cable"
                log.warning("Kamera von oben liefert kein Bild, neuer Versuch in %d s", NOCHMAL)
                self._stop.wait(NOCHMAL)

    def _aufnehmen(self) -> int:
        """rpicam-vid laufen lassen, bis Skylla schläft oder keine Bilder mehr kommen."""
        cmd = ["rpicam-vid", "-t", "0", "--codec", "mjpeg", "--nopreview", "--verbose", "0",
               "--width", str(config.OVERHEAD_WIDTH), "--height", str(config.OVERHEAD_HEIGHT),
               "--framerate", str(config.OVERHEAD_FPS), "--autofocus-mode", "continuous", "-o", "-"]
        if config.OVERHEAD_ROTATE == 180:
            cmd += ["--rotation", "180"]
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as e:
            log.warning("rpicam-vid startet nicht: %s", e)
            return 0
        fd, buf, n = p.stdout.fileno(), bytearray(), 0
        try:
            while not self._stop.is_set() and self.wach():
                if not select.select([fd], [], [], KEIN_BILD)[0]:
                    break
                teil = os.read(fd, 1 << 16)
                if not teil:
                    break
                buf += teil
                bilder = split_jpegs(buf)
                if len(buf) > MAX_PUFFER:
                    buf.clear()
                if not bilder:
                    continue
                if not n:
                    log.info("Kamera von oben läuft")
                n += len(bilder)
                with self._cond:
                    self._jpeg, self.ok, self.error = bilder[-1], True, ""
                    self._cond.notify_all()
        finally:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            p.stdout.close()
        if n:
            log.info("Kamera von oben aus")
        return n
