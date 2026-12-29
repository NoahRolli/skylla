# Nächste Schritte (Stand 28.12.2026)

## 0. Code auf den neuesten Stand

```bash
# Mac
cd ~/vsCode/skylla && git add -A && git commit -m "Pi: hand tracking scale, camera hotplug, docs" && git push
cd ~/vsCode/computer_vision/Argos && git add -A && git status   # kein data/!
git commit -m "Argos: IP allowlist, systemd service" && git push
# Pi
cd ~/skylla && git pull
```

## 1. Pi: Hände links/rechts und Tempo

In `~/skylla/.env` auf dem Pi ergänzen:

```
SKYLLA_SWAP_HANDS=1
SKYLLA_HAND_SCALE=0.5     # MediaPipe rechnet auf 320×240 statt 640×480
SKYLLA_HAND_MAX=1         # nur eine Hand suchen (Auswahl "beide" geht dann nicht)
```

`sudo systemctl restart skylla`, dann testen. Zu ungenau: `SKYLLA_HAND_SCALE=0.75`.

## 2. Argos auf Thoth (192.168.0.11)

```bash
# Thoth
git clone https://github.com/NoahRolli/argos.git ~/argos && cd ~/argos
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# Mac: Gesichter, Bibliothek und Gelerntes mitnehmen (persönliche Daten, nur im Heimnetz kopieren)
scp -r ~/vsCode/computer_vision/Argos/data ~/vsCode/computer_vision/Argos/yolo26n.pt <user>@192.168.0.11:argos/
```

`~/argos/.env` auf Thoth (Token einmal erzeugen: `openssl rand -hex 32`):

```
ARGOS_HOST=0.0.0.0
ARGOS_TOKEN=<token>
ARGOS_ALLOWED_IPS=127.0.0.1,::1,192.168.0.13
DEVICE=cuda
ARGOS_ALWAYS_SCAN=1        # eingelernte Gegenstände dauernd mitsuchen (GPU)
```

Dann `scripts/install_service_linux.sh`. Firewall auf Thoth, falls UFW läuft:
`sudo ufw allow from 192.168.0.13 to any port 8020 proto tcp`

In `~/skylla/.env` auf dem Pi:

```
SKYLLA_ARGOS_URL=http://192.168.0.11:8020
SKYLLA_ARGOS_TOKEN=<token>
```

Danach braucht es den SSH-Tunnel nicht mehr. Argos auf dem Mac kann aus:
`launchctl bootout gui/$(id -u)/ch.noahrolli.argos`

## 3. Caddy (Zugriff ohne Tunnel)

Siehe [fernzugriff.md](fernzugriff.md), Abschnitt „Auf dem Pi“.

## 4. Falls die Hände auf dem Pi zu langsam bleiben

Hand-Tracking ebenfalls nach Argos auf Thoth verschieben (Skylla schickt das Bild sowieso
schon hin). Dann rechnet der Pi nur noch Kamera und Servos. Noch nicht gebaut.
