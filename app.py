"""SENTINEX - AI-driven intelligent system for proactive human-animal safety.

ESP32-CAM  --(JPEG over Wi-Fi POST)-->  Flask  --> YOLOv8 (dog / monkey)
          <--("BUZZ dog" / "BUZZ monkey" / "OK")--   +  SQLite history  +  live dashboard
"""
import csv
import io
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from functools import wraps

import cv2
import numpy as np
from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import config
import db
import telegram_alerts as tg
from detector import detector

config.SNAP_DIR.mkdir(parents=True, exist_ok=True)
config.MODELS_DIR.mkdir(exist_ok=True)

app = Flask(__name__)
key_file = config.BASE_DIR / "instance" / "secret.key"
key_file.parent.mkdir(exist_ok=True)
if not key_file.exists():
    key_file.write_text(secrets.token_hex(32))
app.secret_key = key_file.read_text().strip()
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024      # ESP32-CAM frames are ~20-60 KB

db.init_db()

# --------------------------------------------------------------------------
# Live state kept in memory, one entry per device number
# --------------------------------------------------------------------------
STATE = {}
STATE_LOCK = threading.Lock()


def dev_state(device_no):
    with STATE_LOCK:
        return STATE.setdefault(device_no, {
            "jpeg": None, "last_seen": 0.0, "last_log": {}, "test_until": 0.0,
            "last_result": "OK", "fps": 0.0, "_t": 0.0, "detections": []})


def placeholder_jpeg(text="WAITING FOR DEVICE..."):
    img = np.full((480, 640, 3), (22, 20, 10), np.uint8)
    for i in range(0, 640, 40):
        cv2.line(img, (i, 0), (i, 480), (40, 44, 22), 1)
    for j in range(0, 480, 40):
        cv2.line(img, (0, j), (640, j), (40, 44, 22), 1)
    cv2.putText(img, text, (150, 245), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (157, 229, 46), 2)
    return cv2.imencode(".jpg", img)[1].tobytes()


PLACEHOLDER = placeholder_jpeg()

# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if "uid" not in session:
            flash("Please log in to continue.", "warn")
            return redirect(url_for("login", next=request.path))
        return fn(*a, **kw)
    return wrapper


def current_user():
    if "uid" in session:
        return db.query("SELECT * FROM users WHERE id=?", (session["uid"],), one=True)


def my_devices():
    return db.query("SELECT * FROM devices WHERE user_id=? ORDER BY id", (session["uid"],))


def owns(device_no):
    return db.query("SELECT 1 FROM devices WHERE device_no=? AND user_id=?",
                    (device_no, session.get("uid")), one=True) is not None


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


@app.before_request
def csrf_protect():
    # Device API and JSON endpoints used by the ESP32 are exempt (no cookies there)
    if request.method == "POST" and not request.path.startswith("/api/frame"):
        if request.form.get("csrf") != session.get("csrf") and request.headers.get("X-CSRF") != session.get("csrf"):
            abort(400, "Invalid CSRF token - reload the page and try again.")


@app.context_processor
def inject():
    return {"csrf_token": csrf_token, "user": current_user(), "model_mode": detector.mode,
            "model_warning": detector.warning, "year": datetime.now().year}


def valid_device_no(v):
    return re.fullmatch(r"[A-Za-z0-9_-]{3,32}", v or "") is not None


def parse_coords(lat, lng):
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng

# --------------------------------------------------------------------------
# Public pages
# --------------------------------------------------------------------------


@app.route("/")
def index():
    stats = {
        "devices": db.query("SELECT COUNT(*) c FROM devices", one=True)["c"],
        "total": db.query("SELECT COUNT(*) c FROM detections", one=True)["c"],
        "dogs": db.query("SELECT COUNT(*) c FROM detections WHERE species='dog'", one=True)["c"],
        "monkeys": db.query("SELECT COUNT(*) c FROM detections WHERE species='monkey'", one=True)["c"],
    }
    return render_template("index.html", stats=stats)


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        f = request.form
        name, email, msg = f.get("name", "").strip(), f.get("email", "").strip(), f.get("message", "").strip()
        if not (name and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) and msg):
            flash("Please fill in your name, a valid email and a message.", "error")
        else:
            db.execute("INSERT INTO messages(name,email,subject,message,created_at) VALUES(?,?,?,?,?)",
                       (name, email, f.get("subject", "").strip(), msg, db.now()))
            flash("Thanks! Your message has been received by Team Sentinex.", "success")
            return redirect(url_for("contact"))
    return render_template("contact.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        name, email = f.get("name", "").strip(), f.get("email", "").strip().lower()
        phone, pw = f.get("phone", "").strip(), f.get("password", "")
        device_no, label = f.get("device_no", "").strip(), f.get("label", "").strip()
        coords = parse_coords(f.get("latitude"), f.get("longitude"))
        err = None
        if not name:
            err = "Name is required."
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            err = "Enter a valid email address."
        elif len(pw) < 6:
            err = "Password must be at least 6 characters."
        elif pw != f.get("confirm"):
            err = "Passwords do not match."
        elif not valid_device_no(device_no):
            err = "Device number: 3-32 letters, digits, '-' or '_'."
        elif coords is None:
            err = "Latitude must be -90..90 and longitude -180..180."
        elif db.query("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            err = "That email is already registered."
        elif db.query("SELECT 1 FROM devices WHERE device_no=?", (device_no,), one=True):
            err = "That device number is already registered."
        if err:
            flash(err, "error")
            return render_template("register.html", form=f), 400
        uid = db.execute("INSERT INTO users(name,email,phone,password_hash,created_at) VALUES(?,?,?,?,?)",
                         (name, email, phone, generate_password_hash(pw), db.now()))
        db.execute("INSERT INTO devices(user_id,device_no,label,latitude,longitude,created_at) VALUES(?,?,?,?,?,?)",
                   (uid, device_no, label or device_no, coords[0], coords[1], db.now()))
        session.clear()
        session["uid"] = uid
        flash("Account created - your device is registered.", "success")
        return redirect(url_for("dashboard"))
    return render_template("register.html", form={})


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email, pw = request.form.get("email", "").strip().lower(), request.form.get("password", "")
        u = db.query("SELECT * FROM users WHERE email=?", (email,), one=True)
        if u and check_password_hash(u["password_hash"], pw):
            session.clear()
            session["uid"] = u["id"]
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
        flash("Incorrect email or password.", "error")
        return render_template("login.html"), 401
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))

# --------------------------------------------------------------------------
# Dashboard & history
# --------------------------------------------------------------------------


@app.route("/dashboard")
@login_required
def dashboard():
    devs = my_devices()
    u = current_user()
    if not u["telegram_code"]:
        db.execute("UPDATE users SET telegram_code=? WHERE id=?", (secrets.token_hex(4), u["id"]))
        u = current_user()
    bot = tg.bot_username() if tg.configured() else None
    link = f"https://t.me/{bot}?start={u['telegram_code']}" if bot else None
    return render_template("dashboard.html", devices=devs, tg_ready=tg.configured(), tg_link=link,
                           tg_connected=bool(u["telegram_chat_id"]), tg_bot=bot)


@app.route("/devices/add", methods=["POST"])
@login_required
def add_device():
    f = request.form
    device_no, coords = f.get("device_no", "").strip(), parse_coords(f.get("latitude"), f.get("longitude"))
    if not valid_device_no(device_no):
        flash("Device number: 3-32 letters, digits, '-' or '_'.", "error")
    elif coords is None:
        flash("Invalid latitude / longitude.", "error")
    elif db.query("SELECT 1 FROM devices WHERE device_no=?", (device_no,), one=True):
        flash("That device number is already registered.", "error")
    else:
        db.execute("INSERT INTO devices(user_id,device_no,label,latitude,longitude,created_at) VALUES(?,?,?,?,?,?)",
                   (session["uid"], device_no, f.get("label", "").strip() or device_no, coords[0], coords[1], db.now()))
        flash(f"Device {device_no} added.", "success")
    return redirect(url_for("dashboard"))


@app.route("/devices/<device_no>/location", methods=["POST"])
@login_required
def update_location(device_no):
    if not owns(device_no):
        abort(404)
    coords = parse_coords(request.form.get("latitude"), request.form.get("longitude"))
    if coords is None:
        flash("Invalid latitude / longitude.", "error")
    else:
        db.execute("UPDATE devices SET latitude=?, longitude=? WHERE device_no=?", (*coords, device_no))
        flash("Device location updated.", "success")
    return redirect(url_for("dashboard"))


def history_filters():
    nos = [d["device_no"] for d in my_devices()]
    species = request.args.get("species", "")
    device = request.args.get("device", "")
    where, args = [], []
    if device and device in nos:
        where.append("device_no=?"); args.append(device)
    else:
        where.append(f"device_no IN ({','.join('?' * len(nos)) or 'NULL'})"); args += nos
    if species in config.TARGET_SPECIES:
        where.append("species=?"); args.append(species)
    for k, op in (("from", ">="), ("to", "<=")):
        v = request.args.get(k, "")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            where.append(f"date(created_at){op}?"); args.append(v)
    return " AND ".join(where), args


@app.route("/history")
@login_required
def history():
    w, a = history_filters()
    page = max(int(request.args.get("page", 1) or 1), 1)
    per = 15
    total = db.query(f"SELECT COUNT(*) c FROM detections WHERE {w}", a, one=True)["c"]
    rows = db.query(f"SELECT * FROM detections WHERE {w} ORDER BY id DESC LIMIT ? OFFSET ?", a + [per, (page - 1) * per])
    # last 7 days chart data
    nos = [d["device_no"] for d in my_devices()]
    days = [(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(6, -1, -1)]
    chart = {"labels": days, "dog": [0] * 7, "monkey": [0] * 7}
    if nos:
        q = db.query(f"SELECT date(created_at) d, species, COUNT(*) c FROM detections "
                     f"WHERE device_no IN ({','.join('?' * len(nos))}) AND date(created_at)>=? GROUP BY d, species",
                     nos + [days[0]])
        for r in q:
            if r["d"] in days and r["species"] in chart:
                chart[r["species"]][days.index(r["d"])] = r["c"]
    return render_template("history.html", rows=rows, total=total, page=page, pages=max((total + per - 1) // per, 1),
                           devices=my_devices(), chart=chart, args=request.args)


@app.route("/history/export.csv")
@login_required
def history_csv():
    w, a = history_filters()
    rows = db.query(f"SELECT created_at, device_no, species, confidence FROM detections WHERE {w} ORDER BY id DESC", a)
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["time", "device", "species", "confidence"])
    for r in rows:
        wr.writerow([r["created_at"], r["device_no"], r["species"], f"{r['confidence']:.2f}"])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=sentinex_history.csv"})

def alert_text(dev, species, conf):
    icon = "\U0001F415" if species == "dog" else "\U0001F412"
    maps = f"https://www.google.com/maps?q={dev['latitude']},{dev['longitude']}"
    return (f"\U0001F6A8 <b>SENTINEX ALERT</b>\n{icon} <b>{species.upper()}</b> detected ({conf * 100:.0f}%)\n"
            f"\U0001F4DF Device: {dev['label']} ({dev['device_no']})\n"
            f"\U0001F552 {datetime.now():%d %b %Y, %H:%M:%S}\n"
            f"\U0001F4CD <a href=\"{maps}\">Open location in Maps</a>")


# --------------------------------------------------------------------------
# Telegram linking (dashboard)
# --------------------------------------------------------------------------


@app.route("/telegram/connect", methods=["POST"])
@login_required
def telegram_connect():
    u = current_user()
    if not tg.configured():
        flash("Telegram bot token is not set on the server (see README).", "error")
        return redirect(url_for("dashboard"))
    try:
        chat = tg.find_chat_for_code(u["telegram_code"]) if u["telegram_code"] else None
        if chat:
            db.execute("UPDATE users SET telegram_chat_id=? WHERE id=?", (chat, u["id"]))
            tg.send_message(chat, "\u2705 <b>SENTINEX connected.</b> You will receive dog / monkey alerts here.")
            flash("Telegram connected - a confirmation message was sent.", "success")
        else:
            flash("No /start message found yet. Open the bot link, press Start, then click Verify again.", "warn")
    except Exception as e:
        flash(f"Telegram error: {e}", "error")
    return redirect(url_for("dashboard"))


@app.route("/telegram/test", methods=["POST"])
@login_required
def telegram_test():
    u = current_user()
    try:
        if not (tg.configured() and u["telegram_chat_id"]):
            raise RuntimeError("Telegram is not connected.")
        tg.send_message(u["telegram_chat_id"], "\U0001F514 <b>SENTINEX test alert</b> - notifications are working.")
        flash("Test message sent to Telegram.", "success")
    except Exception as e:
        flash(f"Telegram error: {e}", "error")
    return redirect(url_for("dashboard"))


@app.route("/telegram/disconnect", methods=["POST"])
@login_required
def telegram_disconnect():
    db.execute("UPDATE users SET telegram_chat_id=NULL WHERE id=?", (session["uid"],))
    flash("Telegram alerts turned off.", "success")
    return redirect(url_for("dashboard"))


# --------------------------------------------------------------------------
# ESP32-CAM endpoint  (the heart of the system)
# --------------------------------------------------------------------------


@app.route("/api/frame/<device_no>", methods=["POST"])
def api_frame(device_no):
    """ESP32-CAM POSTs a raw JPEG. Reply (text/plain): 'OK' | 'BUZZ dog' | 'BUZZ monkey'."""
    dev = db.query("SELECT * FROM devices WHERE device_no=?", (device_no,), one=True)
    if dev is None:
        return Response("UNREGISTERED", status=404, mimetype="text/plain")
    frame = cv2.imdecode(np.frombuffer(request.get_data(), np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        return Response("BAD_IMAGE", status=400, mimetype="text/plain")

    st = dev_state(device_no)
    now_t = time.time()
    if st["_t"]:
        st["fps"] = 0.8 * st["fps"] + 0.2 * (1.0 / max(now_t - st["_t"], 1e-3))
    st["_t"], st["last_seen"] = now_t, now_t

    annotated, dets = detector.detect(frame, device_no)
    st["detections"] = [{"species": d["species"], "conf": round(d["conf"], 2)} for d in dets]
    cv2.putText(annotated, f"{device_no}  {datetime.now():%H:%M:%S}", (8, annotated.shape[0] - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (157, 229, 46), 1)
    jpeg = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
    st["jpeg"] = jpeg

    result = "OK"
    if dets:
        top = max(dets, key=lambda d: d["conf"])
        result = f"BUZZ {top['species']}"
        sp = top["species"]
        if now_t - st["last_log"].get(sp, 0) >= config.LOG_COOLDOWN_SEC:     # write to history (rate-limited)
            st["last_log"][sp] = now_t
            fname = f"{datetime.now():%Y%m%d_%H%M%S}_{device_no}_{sp}.jpg"
            (config.SNAP_DIR / fname).write_bytes(jpeg)
            db.execute("INSERT INTO detections(device_no,species,confidence,image,created_at) VALUES(?,?,?,?,?)",
                       (device_no, sp, top["conf"], fname, db.now()))
            owner = db.query("SELECT telegram_chat_id FROM users WHERE id=?", (dev["user_id"],), one=True)
            if tg.configured() and owner and owner["telegram_chat_id"]:
                tg.send_async(owner["telegram_chat_id"], alert_text(dev, sp, top["conf"]), jpeg)
    elif now_t < st["test_until"]:
        result = "BUZZ dog"                                                    # dashboard "Test buzzer"
    st["last_result"] = result
    db.execute("UPDATE devices SET last_seen=? WHERE device_no=?", (db.now(), device_no))
    return Response(result, mimetype="text/plain")

# --------------------------------------------------------------------------
# Dashboard JSON + MJPEG stream
# --------------------------------------------------------------------------


def mjpeg(device_no):
    st = dev_state(device_no)
    last = None
    while True:
        jpeg = st["jpeg"] if (st["jpeg"] and time.time() - st["last_seen"] < 10) else PLACEHOLDER
        if jpeg is not last:
            last = jpeg
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
        time.sleep(0.06)


@app.route("/video_feed/<device_no>")
@login_required
def video_feed(device_no):
    if not owns(device_no):
        abort(404)
    return Response(mjpeg(device_no), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/api/status")
@login_required
def api_status():
    out, today = [], datetime.now().strftime("%Y-%m-%d")
    for d in my_devices():
        st = dev_state(d["device_no"])
        online = time.time() - st["last_seen"] < config.DEVICE_ONLINE_SEC
        c = {r["species"]: r["c"] for r in db.query(
            "SELECT species, COUNT(*) c FROM detections WHERE device_no=? AND date(created_at)=? GROUP BY species",
            (d["device_no"], today))}
        out.append({"device_no": d["device_no"], "label": d["label"], "lat": d["latitude"], "lng": d["longitude"],
                    "online": online, "fps": round(st["fps"], 1) if online else 0, "live": st["detections"] if online else [],
                    "buzzer": st["last_result"] if online else "OK", "dogs": c.get("dog", 0), "monkeys": c.get("monkey", 0)})
    nos = [d["device_no"] for d in my_devices()]
    recent = []
    if nos:
        recent = [dict(r) for r in db.query(
            f"SELECT species, confidence, device_no, image, created_at FROM detections "
            f"WHERE device_no IN ({','.join('?' * len(nos))}) ORDER BY id DESC LIMIT 8", nos)]
    return jsonify(devices=out, recent=recent)


@app.route("/api/devices/<device_no>/test-buzzer", methods=["POST"])
@login_required
def test_buzzer(device_no):
    if not owns(device_no):
        abort(404)
    dev_state(device_no)["test_until"] = time.time() + 3
    return jsonify(ok=True)


@app.errorhandler(404)
def not_found(_):
    return render_template("error.html", code=404, msg="This area is outside our coverage."), 404


@app.errorhandler(400)
def bad(e):
    return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request")), 400


if __name__ == "__main__":
    detector.load()
    print(f"[SENTINEX] Dashboard: http://localhost:{config.PORT}   |   ESP32 endpoint: http://<this-PC-IP>:{config.PORT}/api/frame/<DEVICE_NO>")
    app.run(host=config.HOST, port=config.PORT, threaded=True, debug=False)
