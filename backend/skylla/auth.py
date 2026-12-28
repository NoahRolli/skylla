"""Login für Skylla – gleicher Mechanismus wie Pallas/Daedalus.

bcrypt-Passworthash + JWT in einem httponly-Cookie, Ratenbegrenzung bei Fehlversuchen.
Die Auth-Datei enthält nur den Hash und das JWT-Geheimnis, nie das Passwort:

    /etc/olymp/skylla-auth.json   (Server/Pi, wie wohnung-auth.json)
    skylla/data/auth.json         (MacBook, gitignored)

Passwort setzen (fragt verdeckt nach, legt die Datei an):
    python -m skylla.auth set

Regeln:
- Gibt es eine Auth-Datei, ist das Login immer aktiv – auch lokal.
- Lauscht Skylla nicht nur auf 127.0.0.1, MUSS es eine Auth-Datei geben, sonst startet Skylla nicht.
- Ohne Datei und nur auf 127.0.0.1: Login aus (Entwicklung auf dem MacBook).
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import time
from pathlib import Path

from . import config

log = logging.getLogger("skylla.auth")

COOKIE = "skylla_session"
SESSION_HOURS = 12
MAX_FEHLER = 5                 # danach Sperre
SPERRE_S = 60                  # verdoppelt sich bei jeder weiteren Sperre (max. 1 h)
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def auth_file() -> Path:
    if os.getenv("SKYLLA_AUTH_FILE"):
        return Path(os.environ["SKYLLA_AUTH_FILE"])
    server = Path("/etc/olymp/skylla-auth.json")
    return server if server.exists() else config.ROOT / "data" / "auth.json"


def _load() -> dict | None:
    try:
        data = json.loads(auth_file().read_text())
        if data.get("password_hash") and data.get("jwt_secret"):
            return data
    except (OSError, ValueError):
        pass
    return None


class Auth:
    def __init__(self) -> None:
        self.data = _load()
        self.enabled = self.data is not None
        self._fehler: dict[str, list] = {}     # ip -> [anzahl, gesperrt_bis, stufe]
        if not self.enabled and config.HOST not in LOOPBACK:
            raise SystemExit(
                f"Skylla lauscht auf {config.HOST}, aber es gibt kein Passwort ({auth_file()}).\n"
                "Zuerst setzen:  python -m skylla.auth set")
        log.info("Login %s (%s)", "aktiv" if self.enabled else "AUS – nur lokal", auth_file())

    # --- Passwort ---------------------------------------------------------
    def check_password(self, password: str) -> bool:
        import bcrypt

        return bcrypt.checkpw(password.encode()[:72], self.data["password_hash"].encode())

    # --- Sperre bei Fehlversuchen ---------------------------------------------
    def locked_for(self, ip: str) -> float:
        e = self._fehler.get(ip)
        return max(0.0, e[1] - time.monotonic()) if e else 0.0

    def failed(self, ip: str) -> None:
        e = self._fehler.setdefault(ip, [0, 0.0, 0])
        e[0] += 1
        if e[0] >= MAX_FEHLER:
            e[2] += 1
            e[1] = time.monotonic() + min(3600, SPERRE_S * 2 ** (e[2] - 1))
            e[0] = 0
            log.warning("Login gesperrt für %s (%d s)", ip, int(self.locked_for(ip)))

    def succeeded(self, ip: str) -> None:
        self._fehler.pop(ip, None)

    # --- Sitzung (JWT) ------------------------------------------------------
    def make_token(self) -> str:
        import jwt

        now = int(time.time())
        return jwt.encode({"sub": "noah", "iat": now, "exp": now + SESSION_HOURS * 3600},
                          self.data["jwt_secret"], algorithm="HS256")

    def valid(self, token: str | None) -> bool:
        if not self.enabled:
            return True
        if not token:
            return False
        import jwt

        try:
            jwt.decode(token, self.data["jwt_secret"], algorithms=["HS256"])
            return True
        except jwt.PyJWTError:
            return False


def client_ip(host: str | None, headers) -> str:
    """Echte Client-IP; X-Forwarded-For nur vom vertrauten Proxy (Caddy auf Olymp)."""
    ip = host or "?"
    if ip in config.TRUSTED_PROXIES:
        fwd = headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return ip


def _set_password() -> None:
    import getpass

    import bcrypt

    pfad = auth_file()
    pw = getpass.getpass("Neues Skylla-Passwort: ")
    if len(pw) < 12:
        raise SystemExit("Bitte mindestens 12 Zeichen.")
    if pw != getpass.getpass("Wiederholen: "):
        raise SystemExit("Stimmt nicht überein.")
    daten = {
        "password_hash": bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt(rounds=12)).decode(),
        "jwt_secret": secrets.token_urlsafe(48),   # neues Geheimnis -> alte Sitzungen ungültig
    }
    pfad.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(daten, f)
    os.chmod(pfad, 0o600)
    print(f"Gespeichert: {pfad} (nur für dich lesbar). Skylla neu starten.")


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["set"]:
        _set_password()
    else:
        print("Verwendung: python -m skylla.auth set")
