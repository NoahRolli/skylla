#!/bin/bash
# Installiert Skylla als Hintergrunddienst (launchd) für den aktuellen Benutzer.
# Startet beim Anmelden, startet bei Absturz neu. Logs: ~/Library/Logs/skylla.log
set -euo pipefail
# Auf Linux (Raspberry Pi): systemd statt launchd
[ "$(uname)" = "Linux" ] && exec "$(dirname "$0")/install-linux.sh"
LABEL="ch.noahrolli.skylla"
SKYLLA="$(cd "$(dirname "$0")/.." && pwd)"
PY="${SKYLLA_PYTHON:-$HOME/vsCode/lerobot/.venv/bin/python}"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

[ -x "$PY" ] || { echo "Python nicht gefunden: $PY (SKYLLA_PYTHON setzen)"; exit 1; }
[ -d "$SKYLLA/frontend/dist" ] || echo "Hinweis: frontend/dist fehlt – zuerst 'cd frontend && npm install && npm run build'"

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-m</string><string>skylla.main</string></array>
  <key>WorkingDirectory</key><string>$SKYLLA/backend</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>5</integer>
  <!-- Ohne das drosselt macOS Hintergrunddienste: Arm ruckelt, Kamera hat wenige Bilder -->
  <key>ProcessType</key><string>Interactive</string>
  <!-- Zeit fürs sanfte Parken beim Beenden -->
  <key>ExitTimeOut</key><integer>25</integer>
  <key>EnvironmentVariables</key>
  <dict><key>SKYLLA_SERVICE</key><string>1</string></dict>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/skylla.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/skylla.log</string>
</dict>
</plist>
PL

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
# bootout kehrt sofort zurück, der alte Dienst parkt aber evtl. noch (bis 25 s) – warten, bis er weg ist
for _ in $(seq 1 30); do
  launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break
  sleep 1
done
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Skylla läuft: http://127.0.0.1:8010   (Logs: tail -f ~/Library/Logs/skylla.log)"
