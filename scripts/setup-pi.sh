#!/bin/bash
# Einmalige Einrichtung auf dem Raspberry Pi 5 (Raspberry Pi OS Lite 64-bit).
# Legt eine eigene venv mit Python 3.12 an (LeRobot und MediaPipe brauchen 3.12),
# installiert LeRobot (Feetech-Servos) und Skyllas Pakete.
# Gleiche LeRobot-Version wie auf dem Mac: LEROBOT_VERSION=0.x.y scripts/setup-pi.sh
set -euo pipefail
SKYLLA="$(cd "$(dirname "$0")/.." && pwd)"

sudo apt-get update
sudo apt-get install -y git curl build-essential libgl1 libglib2.0-0 v4l-utils

# Zugriff auf Servo-Adapter (USB-Seriell) und Kamera ohne root
sudo usermod -aG dialout,video "$(id -un)"

# uv: holt Python 3.12, unabhängig von der Python-Version des Systems
if ! command -v uv >/dev/null && [ ! -x "$HOME/.local/bin/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

"$UV" venv --python 3.12 "$SKYLLA/.venv"
PY="$SKYLLA/.venv/bin/python"
"$UV" pip install --python "$PY" "lerobot[feetech]${LEROBOT_VERSION:+==$LEROBOT_VERSION}" mediapipe
"$UV" pip install --python "$PY" -r "$SKYLLA/backend/requirements.txt"

[ -f "$SKYLLA/.env" ] || cp "$SKYLLA/.env.example" "$SKYLLA/.env"
echo
echo "Fertig. Noch offen:"
echo "  1. Kalibrierung vom Mac kopieren (siehe README, Abschnitt Raspberry Pi)"
echo "  2. frontend/dist vom Mac kopieren"
echo "  3. Passwort setzen: cd $SKYLLA/backend && $PY -m skylla.auth set"
echo "  4. Dienst: $SKYLLA/service/install-linux.sh"
echo "Neu anmelden (oder Pi neu starten), damit die Gruppen dialout/video gelten."
