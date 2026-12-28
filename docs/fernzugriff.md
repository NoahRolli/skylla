# Fernzugriff auf Skylla (über Caddy, nur via WireGuard)

Gleiche Sicherheitsstufen wie Pallas, Nous und Daedalus:

- keine Portfreigabe ins Internet; erreichbar nur im Heimnetz oder über WireGuard
- HTTPS mit Let's Encrypt über Caddy auf Olymp (DuckDNS DNS-01)
- eigenes Login: bcrypt-Hash + JWT im httponly-Cookie, Sperre nach 5 Fehlversuchen
- Skylla nimmt Verbindungen nur vom Mac selbst und von Caddy (<CADDY-IP>) an; alle
  anderen Geräte im Heimnetz bekommen 403
- Not-Stopp (`POST /api/estop`) funktioniert auch ohne Login: er führt nur in den sicheren Zustand

## 1. Passwort setzen (einmal)

```bash
source ~/vsCode/lerobot/.venv/bin/activate
cd ~/vsCode/skylla/backend
pip install -r requirements.txt
python -m skylla.auth set           # mind. 12 Zeichen; liegt danach in skylla/data/auth.json (chmod 600)
launchctl kickstart -k gui/$(id -u)/ch.noahrolli.skylla
```

Ab jetzt fragt auch http://127.0.0.1:8010 nach dem Passwort.

## 2. Skylla im Heimnetz öffnen

1. In UniFi (Aigis) dem MacBook bzw. später dem Pi eine **feste IP** geben.
2. In `skylla/.env`:
   ```
   SKYLLA_HOST=0.0.0.0
   ```
3. Dienst neu starten. Ohne Passwort verweigert Skylla jetzt den Start (gewollt).
4. macOS fragt evtl., ob Python eingehende Verbindungen annehmen darf → erlauben.

## 3. Caddy auf Olymp (`~/caddy/Caddyfile`)

Block nach dem Muster von `daedalus.` ergänzen, TLS/DNS-Teil genau so wie bei den anderen Blöcken:

```
skylla.DEIN-NAME.duckdns.org {
    # tls { ... }   <- wie bei daedalus/nous übernehmen (DuckDNS DNS-01)
    reverse_proxy <FESTE-IP-DES-MAC>:8010
}
```

WebSocket und Kamerastream laufen über `reverse_proxy` ohne Zusatz. Dann Caddy neu laden.
Läuft Caddy in Docker, muss der Container die Mac-IP im Hauptnetz erreichen dürfen (UFW auf Olymp: ausgehend ist normalerweise offen).

## 4. Testen

- Im Heimnetz: `https://skylla.DEIN-NAME.duckdns.org` → Login → Steuerpult
- Mobil ohne WireGuard: darf **nicht** erreichbar sein (Timeout), wie bei den anderen Diensten
- Direkt `http://<mac-ip>:8010` von einem anderen Gerät: muss 403 liefern

## Auf dem Pi (Skylla, 192.168.0.13)

In `~/skylla/.env` auf dem Pi:

```
SKYLLA_HOST=0.0.0.0
SKYLLA_TRUSTED_PROXIES=<CADDY-IP>
SKYLLA_ALLOWED_IPS=127.0.0.1,::1,<CADDY-IP>
```

Dann `sudo systemctl restart skylla`. In Caddy: `reverse_proxy 192.168.0.13:8010`.
Argos muss für den Pi erreichbar sein: entweder per SSH-Tunnel vom Mac (`-R 8020:127.0.0.1:8020`)
oder als Dienst auf Thoth mit `ARGOS_HOST=0.0.0.0` und Token (dann `SKYLLA_ARGOS_URL` und
`SKYLLA_ARGOS_TOKEN` in der Pi-`.env`).
