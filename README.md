# Skylla

Ein SO-101-Roboterarm mit Handgelenk-Kamera, gesteuert über ein Web-Steuerpult im HUD-Stil.
Skylla läuft lokal, ohne Cloud. Der Arm wird erkannt, sobald er eingesteckt und eingeschaltet ist.

> **Sicherheit zuerst:** Der Not-Stopp im Interface (oder die Leertaste) schaltet sofort das Drehmoment aller Motoren ab.
> Der Arm fällt dann in sich zusammen. Der eigentliche Not-Aus bleibt der 12-V-Stecker.

---

## Hardware

| Teil | Details |
|---|---|
| Arm | SO-101 Follower (LeRobot / Hugging Face), gedruckt in PLA, orange |
| Servos | 6× Feetech STS3215, 12 V (≈ 30 kg·cm), Bus-Servos mit IDs 1–6 |
| Steuerplatine | Waveshare Bus Servo Adapter (USB-C, CH343), Jumper auf **B** |
| Netzteil | 12 V DC (C5-Kabel mit CH-Stecker) |
| Kamera | USB-Kamera am Handgelenk |
| Greifer (geplant) | ParaFlex-Greifer: weiche Finger aus TPU, Rest aus PETG |
| Rechner | MacBook Air M3. Später ein eigener Raspberry Pi 5 am Arm, gerechnet wird auf Thoth |

Gelenke: `shoulder_pan` (Basis), `shoulder_lift` (Schulter), `elbow_flex` (Ellbogen),
`wrist_flex` (Handgelenk), `wrist_roll` (Drehung), `gripper` (Greifer).
Die Winkel sind in Grad angegeben, 0° ist jeweils die Mitte des kalibrierten Bereichs. Der Greifer geht von 0 bis 100 %.
Die Traglast beträgt realistisch etwa 150 g, kurzzeitig mehr.

## Architektur

```
skylla/
├── backend/skylla/      FastAPI-Dienst, das einzige Programm, das mit dem Arm spricht
│   ├── arm.py           Verbindung, Auto-Erkennung, Zustände, Not-Stopp, Modi (30 Hz)
│   ├── modes.py         Bewegungslogik: L-Stellung, Hand folgen, sanftes Parken
│   ├── vision.py        Kamera und Hand-Tracking (MediaPipe), wechselt später nach Argos
│   ├── argos_bridge.py  Verbindung zum Argos-Dienst (Gesichter, Objekte, Bibliothek) über HTTP
│   ├── auth.py          Login (bcrypt + JWT-Cookie), Passwort setzen: python -m skylla.auth set
│   ├── cameras.py       Kameras mit Namen finden, Armkamera automatisch wählen
│   ├── config.py        Einstellungen aus .env
│   └── main.py          REST, WebSocket und Kamerastream, liefert auch das Frontend aus
├── frontend/            React, TypeScript, Vite und Tailwind (Pallas-HUD-Theme)
├── service/             Hintergrunddienst für macOS (launchd)
├── docs/                Fernzugriff über Caddy/WireGuard
├── scripts/             frühe Testskripte (Kalibrier- und Bewegungstests)
└── models/              Modelldateien (gitignored)
```

**Zustände des Arms:**

| Zustand | Bedeutung |
|---|---|
| `kein_usb` | Der Arm ist nicht eingesteckt |
| `kein_strom` | USB ist da, aber die Motoren antworten nicht (12 V aus oder Port belegt) |
| `bereit` | Verbunden, das Drehmoment ist aus und der Arm ist locker |
| `aktiv` | Der Arm hält oder bewegt sich |
| `notstopp` | Not-Stopp ausgelöst. Bleibt bestehen, bis jemand quittiert, auch nach dem Aus- und Einstecken |

Der Dienst prüft jede Sekunde, ob der Arm da ist, und verbindet sich danach automatisch.

**Modi:**

- **Halten:** Der Arm richtet sich in die L-Stellung auf. Mit den Reglern stellst du die Gelenke einzeln.
- **Folgen:** Handsteuerung mit einer Hand. Zeigefinger ausgestreckt = der Arm folgt der Hand. Jede andere Haltung = Greifen: Der Abstand zwischen Daumen und den übrigen Fingern steuert den Greifer stufenlos (offene Hand = auf, Faust = zu), der Arm bleibt dabei stehen. Ist 1,5 s lang keine Hand im Bild, folgt Skylla deinem Gesicht (Argos erkennt dich) oder einem im Interface gewählten Objekt. Die Hand hat immer Vorrang. In der Argos-Karte öffnest du mit „Lernen“ einen Bereich, in dem du per Schnappschuss neue Gesichter oder eigene Gegenstände (z. B. „Schraubenzieher“) in Argos einlernst; gelernte Gegenstände kannst du danach als Ziel wählen. Welche Hand steuert (links, rechts oder beide), stellst du im Interface ein – praktisch, wenn du mit der anderen Hand filmst. Die Einstellung bleibt gespeichert.
- **Parken:** Der Arm fährt erst in die Mitte, legt sich dann sanft hin und schaltet danach das Drehmoment ab.

**Totmann:** Schliesst du den letzten Browser-Tab, hört der Arm auf zu folgen und bleibt stehen.

**Vision und Argos:** Die Bilderkennung ist **Argos**, ein eigenes Projekt, das als eigener Dienst läuft
(Gesichter, Objekte mit YOLO, eingelernte und frei gesuchte Gegenstände, Bibliothek mit Fotos).
Skylla enthält keine Erkennung, sondern schickt Argos ~8 Kamerabilder pro Sekunde über HTTP
(`SKYLLA_ARGOS_URL`, Standard `http://127.0.0.1:8020`) und bekommt Gesichter und Objekte zurück.
So können auch andere Roboter und Kameras denselben Dienst nutzen, und Argos kann später auf Thoth laufen.
Läuft Argos nicht, funktioniert die Handsteuerung trotzdem. Das Hand-Tracking liegt vorerst in `vision.py`.

## Installation (macOS, Apple Silicon)

Skylla nutzt die venv von LeRobot (Python 3.12).

```bash
# Backend-Abhängigkeiten
source ~/vsCode/lerobot/.venv/bin/activate
pip install -r ~/vsCode/skylla/backend/requirements.txt

# Konfiguration
cd ~/vsCode/skylla && cp .env.example .env

# Frontend bauen
cd frontend && npm install && npm run build
```

Kalibrierung (nur einmal, mit LeRobot): `lerobot-calibrate --robot.type=so101_follower --robot.port=<port> --robot.id=noah_follower`

## Raspberry Pi 5 (Linux)

Raspberry Pi OS Lite 64-bit, Benutzer `prometheus`, feste IP 192.168.0.13.

```bash
# auf dem Pi
git clone https://github.com/NoahRolli/skylla.git ~/skylla
~/skylla/scripts/setup-pi.sh            # venv (Python 3.12), LeRobot, Pakete, Gruppen dialout/video

# auf dem Mac: Kalibrierung und gebautes Frontend rüberkopieren
ssh prometheus@192.168.0.13 'mkdir -p ~/.cache/huggingface/lerobot'
scp -r ~/.cache/huggingface/lerobot/calibration prometheus@192.168.0.13:.cache/huggingface/lerobot/
scp -r ~/vsCode/skylla/frontend/dist prometheus@192.168.0.13:skylla/frontend/

# auf dem Pi
cd ~/skylla/backend && ../.venv/bin/python -m skylla.auth set   # Passwort
~/skylla/service/install-linux.sh       # systemd-Dienst, Logs: journalctl -u skylla -f
```

In `~/skylla/.env` auf dem Pi: `SKYLLA_WYOMING=192.168.0.11:10300` (Whisper auf Thoth).
Skylla lauscht nur auf 127.0.0.1. Zum Testen vom Mac aus beide Richtungen durch SSH tunneln:

```bash
ssh -L 8010:127.0.0.1:8010 -R 8020:127.0.0.1:8020 prometheus@192.168.0.13
```

Dann http://127.0.0.1:8010 auf dem Mac öffnen. `-R` gibt dem Pi Zugriff auf Argos auf dem Mac,
solange die Verbindung steht. Später laufen Argos auf Thoth und der Zugang über Caddy (docs/fernzugriff.md).

## Starten

**Von Hand:** `cd ~/vsCode/skylla/backend && python -m skylla.main` und dann http://127.0.0.1:8010 öffnen.

**Als Hintergrunddienst** (startet beim Anmelden und nach einem Absturz neu):

```bash
~/vsCode/skylla/service/install.sh      # installieren und starten
tail -f ~/Library/Logs/skylla.log       # Logs
~/vsCode/skylla/service/uninstall.sh    # entfernen
```

**Frontend entwickeln:** Den Dienst laufen lassen und dann `cd frontend && npm run dev` starten (http://localhost:5173).

**Kamera unter macOS:** Ein Dienst ohne Fenster kann die Kamera-Freigabe nicht erfragen.
Zeigt das Interface „Kamera nicht verfügbar“, starte Skylla einmal von Hand im Terminal und erlaube den Zugriff.
Hilft das nicht, gib Python unter *Systemeinstellungen → Datenschutz & Sicherheit → Kamera* frei.
Die Kameranummer kann sich nach dem Ein- und Ausstecken ändern. Du kannst sie im Interface umstellen.

## API

| Methode | Pfad | Zweck |
|---|---|---|
| POST | `/api/auth/login` | `{"password": "…"}` → Sitzungs-Cookie |
| POST | `/api/auth/logout` | Abmelden |
| GET | `/api/auth/check` | eingeloggt? (401 wenn nicht) |
| GET | `/api/status` | Zustand, Modus, Gelenke und Kamera |
| WS | `/ws` | Status live (10 Hz) |
| GET | `/api/stream.mjpg` | Kamerabild mit Hand-Overlay |
| POST | `/api/estop` | Not-Stopp (geht auch ohne Login) |
| POST | `/api/estop/reset` | Not-Stopp quittieren |
| POST | `/api/mode` | `{"mode": "halten" \| "folgen" \| "parken"}` |
| POST | `/api/joint` | `{"key": "wrist_flex.pos", "value": 10}` (nur im Modus Halten) |
| POST | `/api/camera` | `{"index": 0}` |
| POST | `/api/argos/snapshot` | Bild einfrieren, Erkanntes nummerieren |
| POST | `/api/argos/learn` | `{"nr": 1, "label": "Noah"}` in Argos einlernen |
| POST | `/api/argos/undo` | letztes Einlernen rückgängig |
| POST | `/api/rest/save` | aktuelle Lage als Ruheposition speichern (nur im Zustand bereit) |

Alle Endpunkte ausser Login und Not-Stopp brauchen ein gültiges Sitzungs-Cookie, sobald ein Passwort gesetzt ist. Details zum Fernzugriff: [docs/fernzugriff.md](docs/fernzugriff.md).

## Fahrplan

- [x] Kalibrierung, Bewegungstests, Hand-Tracking, „Hand folgen“
- [x] Dienst mit Auto-Erkennung, Not-Stopp und Steuerpult im HUD-Stil
- [ ] ParaFlex-Greifer montieren, Greif-Tests (Pick & Place)
- [x] Gesicht erkennen und folgen, Objekterkennung (YOLO) über Argos
- [x] Argos als eigener Dienst (HTTP), Skylla ohne eigene Bilderkennung
- [ ] Argos auf Thoth, Hand-Tracking nach Argos verschieben
- [ ] Suchmodus: Beim Start schaut sich der Arm nach einer Person um
- [x] Login (bcrypt + JWT-Cookie, Sperre bei Fehlversuchen)
- [ ] Zugriff über Caddy/DuckDNS, nur via WireGuard – sobald der Pi da ist (Anleitung in docs/)
- [ ] Eigener Raspberry Pi 5 am Arm als Brücke, Argos läuft auf Thoth
- [ ] Leader-Arm für Imitation Learning mit LeRobot
- [ ] Langfristig: Plattenwender für die Vinyl-Sammlung

## Lizenz

MIT, siehe [LICENSE](LICENSE). Argos ist ein eigenes Projekt mit eigener Lizenz (AGPL-3.0, wegen Ultralytics YOLO); Skylla nutzt es nur über das Netz und enthält keinen Argos-Code.
