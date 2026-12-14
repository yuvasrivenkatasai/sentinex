# SENTINEX — AI-Driven Intelligent System for Proactive Human–Animal Safety

ESP32-CAM → Wi-Fi → **Flask + YOLOv8** (dog / monkey) → buzzer rings on the ESP32 → live dashboard, map & history.

## 1. Run the server
```bash
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python download_model.py        # downloads the YOLOv8 weights into ./models
python app.py                   # http://localhost:5000
```
Find your PC's LAN IP (`ipconfig` / `ip a`) and allow port 5000 through the firewall.

## 2. Register
Open the site → **Register** → enter name, email, password, **device number** (e.g. `SNTX-001`), **latitude** and **longitude** (or press "Use my current location").

## 3. Flash the ESP32-CAM
Open `firmware/esp32cam_sentinex/esp32cam_sentinex.ino`, set `WIFI_SSID`, `WIFI_PASS`, `SERVER_IP` (your PC IP) and `DEVICE_NO` (same as registered). Board: *AI Thinker ESP32-CAM*. Buzzer + → GPIO 13, − → GND.

Protocol: the ESP32 POSTs a JPEG to `/api/frame/<DEVICE_NO>`; the server replies `OK`, `BUZZ dog` or `BUZZ monkey`. Dog = one long tone, monkey = four rapid beeps.

## Telegram alerts
1. In Telegram open **@BotFather** → `/newbot` → copy the token.
2. Start the server with the token: `TELEGRAM_BOT_TOKEN=123:ABC python app.py` (Windows PowerShell: `$env:TELEGRAM_BOT_TOKEN="123:ABC"; python app.py`). Keep the token out of source control.
3. Dashboard → **Telegram alerts** → *Open bot in Telegram* → press Start → back on the dashboard click **Verify**. Use *Send test* to check.

Every logged dog/monkey detection then sends your snapshot with species, confidence, device, time and a Google Maps link (rate-limited by `LOG_COOLDOWN_SEC`). The server needs internet access to reach api.telegram.org.

## About the model (important)
The standard COCO YOLOv8 knows **dog but not monkey**. `app.py` therefore picks, in order:
1. `models/sentinex.pt` — your own trained dog+monkey model (**best accuracy**, see `train_model.py`)
2. **YOLO-World** (`yolov8s-worldv2.pt`) — downloaded automatically, detects "dog" and "monkey" with no training (needs the `clip` package; ultralytics installs it on first use)
3. `yolov8n.pt` — dog only (the dashboard shows a warning)

For a real deployment, train on ~500+ labelled images per class from your own site's camera angle.

## Configuration
`config.py` — confidence threshold (default 0.40), history cooldown, port. Tune `SENTINEX_CONF` if you see false alarms.

## Structure
```
app.py  detector.py  db.py  config.py  download_model.py  train_model.py
templates/ (base, index, login, register, dashboard, history, about, contact, error)
static/css/style.css  static/js/{main,dashboard}.js  static/snapshots/
firmware/esp32cam_sentinex/esp32cam_sentinex.ino
```
Notes: the frame endpoint identifies devices by device number only (fine for a LAN demo); add a per-device key before exposing it to the internet. Run behind a production WSGI server (e.g. waitress) for long-term use.
