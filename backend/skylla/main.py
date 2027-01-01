"""Skylla-Webserver (FastAPI).

Start (LeRobot-venv aktiv, im Ordner skylla/backend):
    python -m skylla.main
Oder als Hintergrunddienst: siehe service/README.md

Endpunkte
  GET  /api/status          Zustand, Modus, Gelenke, Kamera
  WS   /ws                  Status live (10 Hz); offene Verbindung = jemand schaut zu
  GET  /api/stream.mjpg     Kamerabild mit Hand-Overlay
  GET  /api/overhead.mjpg   Kamera von oben (ohne Erkennung)
  POST /api/estop           NOT-STOPP: sofort Drehmoment aus
  POST /api/estop/reset     Not-Stopp quittieren
  POST /api/mode            {"mode": "halten" | "folgen" | "parken"}
  POST /api/rest/save      aktuelle Lage als Ruheposition speichern (nur im Zustand bereit)
  POST /api/joint           {"key": "wrist_flex.pos", "value": 10}
  POST /api/hand           {"hand": "links" | "rechts" | "beide"} – welche Hand steuert
  POST /api/argos/snapshot Bild einfrieren, nummerierte Gesichter/Objekte zum Einlernen
  POST /api/argos/learn    {"nr": 1, "label": "Noah"} – in Argos einlernen
  POST /api/argos/learn_box {"box": [x1, y1, x2, y2], "label": "Iron Man"} – Rahmen (0..1) frei einlernen
  GET  /api/library        Bibliothek: Gegenstände mit Kategorie und Anzahl Fotos
  GET  /api/library/{id}   Fotos eines Gegenstands; Bild: /api/library/photo/{id}/{pos|neg}/{datei}
  POST /api/library/item   {"category", "name"} anlegen/ändern · /upload {"id","kind","images"}
  POST /api/library/delete_photo {"id","kind","file"} · /delete_item {"id"}
  POST /api/search/feedback {"ok": true|false} – Suche: richtig gefunden / falsch (lernt dazu)
  POST /api/argos/undo     letztes Einlernen rückgängig
  POST /api/target         {"label": "cup"} = diesem Objekt folgen, {"label": null} = Gesicht
  POST /api/camera          {"index": 0}
  POST /api/voice           Sprachbefehl: Rohaudio 16 kHz Mono Float32 (aus dem Browser)
  POST /api/voice/text      {"text": "search for the cup"} – gleicher Befehl als Text (Tests, später Metis)
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config
from .arm import ArmError, ArmService, load_settings
from .auth import COOKIE, LOOPBACK, SESSION_HOURS, Auth, client_ip
import hashlib
import hmac

from .daedalus import DaedalusPush
from .kleis_grant import HEADER, valid_grant
from .overhead import OverheadCamera
from .vision import VisionService
from .voice import Whisper, decode_pcm, parse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("skylla")

auth = Auth()                 # bricht ab, wenn Skylla offen lauscht und kein Passwort gesetzt ist
vision = VisionService()
vision.hand_select = load_settings().get("hand", "beide")
arm = ArmService(vision)
daedalus = DaedalusPush(arm)   # Stellung ans 3D-Modell der Wohnung (nur Anzeige)
whisper = Whisper()
viewers = 0
letzter_zuschauer = 0.0
WACH_NACHLAUF = float(os.getenv("SKYLLA_WAKE_GRACE", "7"))   # s wach bleiben nach dem letzten Browser


def wach() -> bool:
    """Ruhemodus: Kamera und Bilderkennung laufen nur, wenn jemand die Seite offen hat
    oder der Arm folgt bzw. sucht (plus kurzer Nachlauf, damit Neuladen die Kamera nicht neu startet).
    Blosses Halten zählt nicht: dafür braucht der Arm kein Bild."""
    folgt = arm.state == "aktiv" and arm.mode == "folgen"
    return viewers > 0 or folgt or time.monotonic() - letzter_zuschauer < WACH_NACHLAUF


vision.wach = wach
overhead = OverheadCamera()     # Kamera von oben, gleiche Ruhe-Regel
overhead.wach = wach


@asynccontextmanager
async def lifespan(_app: FastAPI):
    vision.start()
    overhead.start()
    arm.start()
    daedalus.start()
    log.info("Skylla läuft auf http://%s:%d", config.HOST, config.HTTP_PORT)
    watcher = asyncio.create_task(restart_on_camera_change())
    yield
    watcher.cancel()
    await asyncio.to_thread(arm.stop)      # parkt sanft, falls aktiv
    daedalus.stop()
    await asyncio.to_thread(overhead.stop)
    await asyncio.to_thread(vision.stop)


async def restart_on_camera_change():
    """Als Dienst: Wurde eine Kamera ein-/ausgesteckt, sauber neu starten (launchd bzw.
    systemd startet Skylla sofort wieder), damit die Armkamera gefunden wird. Nie, solange der Arm aktiv ist."""
    if os.getenv("SKYLLA_SERVICE") != "1":
        return
    while True:
        await asyncio.sleep(5)
        if vision.devices_changed and arm.status()["can_restart"]:
            log.info("Kamera geändert – Dienst startet neu")
            os.kill(os.getpid(), signal.SIGTERM)
            return


app = FastAPI(title="Skylla", lifespan=lifespan)
app.add_middleware(  # nur für den Vite-Dev-Server (npm run dev)
    CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"], allow_headers=["*"])


# --- Zugriffsschutz ---------------------------------------------------------
OFFEN = {"/api/auth/login", "/api/auth/check", "/api/auth/logout",
         "/api/estop"}            # Not-Stopp geht immer (sicherer Zustand), auch ohne Login


def ip_allowed(host: str | None) -> bool:
    return config.HOST in LOOPBACK or (host or "") in config.ALLOWED_IPS


def _panel_signed_in(headers) -> bool:
    """Wandpanel: nach Face ID meldet Kleis es mit einem signierten Nachweis an."""
    return valid_grant(headers.get(HEADER), "skylla", config.KLEIS_KEY_FILE)


def _metis_signed_in(headers) -> bool:
    """Metis (HA) schickt Sprachbefehle mit einem eigenen Bearer-Token; hier liegt nur dessen Hash."""
    value = headers.get("authorization", "")
    if not value.startswith("Bearer "):
        return False
    try:
        want = config.METIS_TOKEN_HASH_FILE.read_text().strip()
    except OSError:
        return False
    if len(want) != 64:
        return False
    got = hashlib.sha256(value[7:].strip().encode()).hexdigest()
    return hmac.compare_digest(got, want)


def _authed(token: str | None, headers) -> bool:
    return auth.valid(token) or _panel_signed_in(headers) or _metis_signed_in(headers)


@app.middleware("http")
async def guard(request: Request, call_next):
    host = request.client.host if request.client else None
    if not ip_allowed(host):
        return JSONResponse({"detail": "Access denied"}, status_code=403)
    path = request.url.path
    geschuetzt = path.startswith("/api/") and path not in OFFEN
    if geschuetzt and not _authed(request.cookies.get(COOKIE), request.headers):
        return JSONResponse({"detail": "Not logged in"}, status_code=401)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class LoginIn(BaseModel):
    password: str


def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


@app.post("/api/auth/login")
async def login(body: LoginIn, request: Request, response: Response):
    if not auth.enabled:
        return {"ok": True, "auth": False}
    ip = client_ip(request.client.host if request.client else None, request.headers)
    warten = auth.locked_for(ip)
    if warten:
        raise HTTPException(status_code=429, detail=f"Too many attempts – wait {int(warten) + 1} s")
    ok = await asyncio.to_thread(auth.check_password, body.password)   # bcrypt ist absichtlich langsam
    if not ok:
        auth.failed(ip)
        log.warning("Falsches Passwort von %s", ip)
        raise HTTPException(status_code=401, detail="Wrong password")
    auth.succeeded(ip)
    log.info("Login von %s", ip)
    response.set_cookie(COOKIE, auth.make_token(), max_age=SESSION_HOURS * 3600, httponly=True,
                        secure=_secure(request), samesite="strict", path="/")
    return {"ok": True, "auth": True}


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/api/auth/check")
def check(request: Request):
    if not _authed(request.cookies.get(COOKIE), request.headers):
        raise HTTPException(status_code=401, detail="Not logged in")
    return {"ok": True, "auth": auth.enabled}


def full_status() -> dict:
    s = arm.status()
    h = vision.hand
    s["camera"] = {"ok": vision.ok, "index": vision.camera_index, "fps": round(vision.fps, 1),
                   "error": vision.error, "gesture": h.gesture, "hand": bool(h.landmarks),
                   "list": vision.camera_list(), "changed": vision.devices_changed,
                   "hand_side": h.side, "hand_select": vision.hand_select}
    s["viewers"] = viewers
    s["camera"]["sleeping"] = vision.sleeping
    s["overhead"] = overhead.status()
    r = vision.argos.result
    s["argos"] = {
        "faces": [{"name": f.label, "sim": round(f.conf, 2), "known": f.known} for f in r.faces],
        "objects": sorted({o.label for o in r.objects}),
        "face_ok": vision.argos.face_ok, "obj_ok": vision.argos.obj_ok, "error": vision.argos.error,
        **vision.argos.counts(),
    }
    return s


def _run(fn, *args):
    try:
        fn(*args)
    except ArmError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return full_status()


class ModeIn(BaseModel):
    mode: str


class JointIn(BaseModel):
    key: str
    value: float


class LimitIn(BaseModel):
    key: str
    side: str          # "min" | "max" (Ist-Position als Grenze) oder "reset" (Standard)


class CameraIn(BaseModel):
    index: int


class TargetIn(BaseModel):
    label: str | None = None


class HandIn(BaseModel):
    hand: str


class LearnIn(BaseModel):
    nr: int
    label: str


def _argos(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@app.post("/api/argos/snapshot")
def argos_snapshot():
    return _argos(vision.argos.snapshot)


@app.post("/api/argos/learn")
def argos_learn(body: LearnIn):
    msg = _argos(vision.argos.learn, body.nr, body.label)
    return {"message": msg, **vision.argos.counts()}


class LearnBoxIn(BaseModel):
    box: list[float]
    label: str


@app.post("/api/argos/learn_box")
def argos_learn_box(body: LearnBoxIn):
    if len(body.box) != 4:
        raise HTTPException(status_code=422, detail="box: [x1, y1, x2, y2]")
    msg = _argos(vision.argos.learn_box, tuple(body.box), body.label)
    return {"message": msg, **vision.argos.counts()}


# --- Bibliothek (Argos-Fotos pro Gegenstand) ----------------------------------
class ItemIn(BaseModel):
    category: str
    name: str


class UploadIn(BaseModel):
    id: str
    kind: str
    images: list[str]


class PhotoIn(BaseModel):
    id: str
    kind: str
    file: str


class IdIn(BaseModel):
    id: str


def _lib():
    return vision.argos.library


@app.get("/api/library")
def library_items():
    return {"items": _lib().items(), **vision.argos.counts()}


@app.get("/api/library/photo/{sid}/{art}/{datei}")
def library_photo(sid: str, art: str, datei: str):
    try:
        return Response(_lib().photo(sid, art, datei), media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=3600"})
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/api/library/{sid}")
def library_photos(sid: str):
    return _argos(_lib().photos, sid)


@app.post("/api/library/item")
def library_item(body: ItemIn):
    return {"id": _argos(_lib().save_item, body.category, body.name), "items": _lib().items()}


@app.post("/api/library/upload")
def library_upload(body: UploadIn):
    n = _argos(_lib().add_photos, body.id, body.kind, body.images)
    return {"message": f"{n} photo(s) added", "items": _lib().items()}


@app.post("/api/library/delete_photo")
def library_delete_photo(body: PhotoIn):
    _argos(_lib().delete_photo, body.id, body.kind, body.file)
    return {"message": "Photo deleted", "items": _lib().items()}


@app.post("/api/library/delete_item")
def library_delete_item(body: IdIn):
    _argos(_lib().delete_item, body.id)
    return {"message": "Object deleted", "items": _lib().items()}


class FeedbackIn(BaseModel):
    ok: bool


@app.post("/api/search/feedback")
def search_feedback(body: FeedbackIn):
    try:
        msg = arm.feedback(body.ok)
    except ArmError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return {"message": msg, "status": full_status()}


@app.post("/api/argos/undo")
def argos_undo():
    msg = _argos(vision.argos.undo)
    return {"message": msg, **vision.argos.counts()}


@app.get("/api/status")
def get_status():
    return full_status()


@app.post("/api/estop")
def post_estop():
    return _run(arm.estop)


@app.post("/api/estop/reset")
def post_estop_reset():
    return _run(arm.reset_estop)


@app.post("/api/mode")
def post_mode(body: ModeIn):
    return _run(arm.set_mode, body.mode)


@app.post("/api/rest/save")
def post_rest_save():
    return _run(arm.save_rest)


@app.post("/api/joint")
def post_joint(body: JointIn):
    return _run(arm.set_joint, body.key, body.value)


@app.post("/api/limit")
def post_limit(body: LimitIn):
    if body.side == "reset":
        return _run(arm.reset_limit, body.key)
    return _run(arm.set_limit, body.key, body.side)


@app.post("/api/hand")
def post_hand(body: HandIn):
    return _run(arm.set_hand, body.hand)


@app.post("/api/target")
def post_target(body: TargetIn):
    return _run(arm.set_target, body.label)


@app.post("/api/camera")
def post_camera(body: CameraIn):
    if not 0 <= body.index <= 9:
        raise HTTPException(status_code=422, detail="Camera number 0–9")
    try:
        vision.select_camera(body.index)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return full_status()


class VoiceTextIn(BaseModel):
    text: str


def _befehl(text: str) -> dict:
    """Erkannten Text ausführen. Antwortet immer mit 200 – Fehler stehen in message."""
    labels = vision.argos.known_labels()
    it = parse(text, labels)
    ok, msg = True, ""
    try:
        if it.action == "follow":
            arm.follow_me()
            msg = "Following your hand (no hand: your face)"
        elif it.action == "search" and (kat := vision.argos.library.category(it.said)):
            arm.search(kat[0], kat[1])          # Kategorie: irgendeiner der Gegenstände darin
            msg = f"Searching for any {kat[0]} ({', '.join(kat[1])})"
        elif it.action == "search":
            if it.label is None:
                ok, msg = False, f"I don't know “{it.said}” yet – teach it in Argos → Learn"
            else:
                arm.search(it.label)
                msg = f"Searching for {it.label}"
        elif it.action == "hold":
            arm.hold()
            msg = "Holding"
        elif it.action == "park":
            arm.set_mode("parken")
            msg = "Parking"
        elif it.action in ("grip_open", "grip_close"):
            arm.set_gripper(it.action == "grip_open")
            msg = "Gripper open" if it.action == "grip_open" else "Gripper closed"
        elif it.action in ("higher", "lower"):
            msg = arm.change_height(it.action == "higher")
        elif it.action in ("confirm", "reject"):
            msg = arm.feedback(it.action == "confirm")
        elif it.action == "estop":
            arm.estop()
            msg = "EMERGENCY STOP"
        else:
            ok, msg = False, "Command not understood" if text else "Didn't hear anything"
    except ArmError as e:
        ok, msg = False, str(e)
    log.info("Sprachbefehl %r -> %s %s (%s)", text, it.action, it.label or "", msg)
    return {"text": text, "action": it.action, "label": it.label, "ok": ok, "message": msg,
            "status": full_status()}


@app.post("/api/voice")
async def post_voice(request: Request):
    body = await request.body()
    try:
        audio = decode_pcm(body)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    try:
        text = await asyncio.to_thread(whisper.transcribe, audio, vision.argos.known_labels())
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    r = await asyncio.to_thread(_befehl, text)
    r["engine"] = whisper.engine            # metis | local
    return r


@app.post("/api/voice/text")
def post_voice_text(body: VoiceTextIn):
    if len(body.text) > 200:
        raise HTTPException(status_code=422, detail="Text too long")
    return _befehl(body.text.strip())


@app.get("/api/stream.mjpg")
async def stream():
    return _mjpeg(vision.latest_jpeg)


@app.get("/api/overhead.mjpg")
async def overhead_stream():
    if not overhead.available:
        raise HTTPException(status_code=404, detail="No top camera on this computer")
    return _mjpeg(overhead.latest_jpeg)


def _mjpeg(latest) -> StreamingResponse:
    async def frames():
        while True:
            jpg = await asyncio.to_thread(latest, 1.0)
            if jpg:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.websocket("/ws")
async def ws(socket: WebSocket):
    global viewers, letzter_zuschauer
    host = socket.client.host if socket.client else None
    origin = socket.headers.get("origin", "")
    same_origin = origin.split("://", 1)[-1] == socket.headers.get("host", "")
    by_grant = _panel_signed_in(socket.headers)
    if (not ip_allowed(host) or not (auth.valid(socket.cookies.get(COOKIE)) or by_grant)
            or (origin and not same_origin and config.HOST not in LOOPBACK)):
        await socket.close(code=4401)    # Frontend zeigt dann das Login
        return
    await socket.accept()
    viewers += 1
    token = socket.cookies.get(COOKIE)
    try:
        n = 0
        while True:
            n += 1
            if n % 50 == 0 and not by_grant and not auth.valid(token):   # Sitzung abgelaufen (Panel bleibt offen)
                await socket.close(code=4401)
                break
            await socket.send_json(full_status())
            await asyncio.sleep(0.1)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        viewers -= 1
        letzter_zuschauer = time.monotonic()
        if viewers <= 0:
            viewers = 0
            arm.no_viewer()


# --- gebautes Frontend ausliefern (npm run build) ------------------------------
if config.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = config.FRONTEND_DIST / path
        if path and f.is_file() and config.FRONTEND_DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(config.FRONTEND_DIST / "index.html")


def run() -> None:
    import uvicorn

    uvicorn.run(app, host=config.HOST, port=config.HTTP_PORT, log_level="info",
                timeout_graceful_shutdown=5)


if __name__ == "__main__":
    run()
