#!/bin/bash
# Skylla als systemd-Dienst (Raspberry Pi / Linux). Startet beim Booten, bei Absturz neu.
# Logs: journalctl -u skylla -f     Stoppen: sudo systemctl stop skylla
set -euo pipefail
SKYLLA="$(cd "$(dirname "$0")/.." && pwd)"
PY="${SKYLLA_PYTHON:-$SKYLLA/.venv/bin/python}"
USER_NAME="$(id -un)"

[ -x "$PY" ] || { echo "Python nicht gefunden: $PY – zuerst scripts/setup-pi.sh"; exit 1; }
[ -d "$SKYLLA/frontend/dist" ] || echo "Hinweis: frontend/dist fehlt – auf dem Mac bauen und rüberkopieren (siehe README)"

sudo tee /etc/systemd/system/skylla.service >/dev/null <<UNIT
[Unit]
Description=Skylla – Steuerpult für den SO-101-Arm
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
Group=$USER_NAME
SupplementaryGroups=dialout video
WorkingDirectory=$SKYLLA/backend
Environment=SKYLLA_SERVICE=1
Environment=MPLCONFIGDIR=$SKYLLA/data/matplotlib
ExecStart=$PY -m skylla.main
Restart=always
RestartSec=5
# Zeit fürs sanfte Parken beim Beenden
TimeoutStopSec=25
KillSignal=SIGTERM
# Härtung: nur das Projekt und der LeRobot-Cache (Kalibrierung) sind beschreibbar
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$SKYLLA/data $SKYLLA/models $HOME/.cache
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT

mkdir -p "$SKYLLA/data" "$SKYLLA/models" "$HOME/.cache"
sudo systemctl daemon-reload
sudo systemctl enable skylla >/dev/null
sudo systemctl restart skylla
echo "Skylla läuft auf Port 8010 (nur lokal). Logs: journalctl -u skylla -f"
