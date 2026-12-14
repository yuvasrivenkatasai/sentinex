"""SENTINEX configuration - edit values here or override with environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
SNAP_DIR = BASE_DIR / "static" / "snapshots"
DB_PATH = BASE_DIR / "instance" / "sentinex.db"

HOST = os.getenv("SENTINEX_HOST", "0.0.0.0")      # 0.0.0.0 so the ESP32-CAM can reach it over Wi-Fi
PORT = int(os.getenv("SENTINEX_PORT", "5000"))

# --- Detection -------------------------------------------------------------
CONF_THRESHOLD = float(os.getenv("SENTINEX_CONF", "0.40"))   # minimum confidence to raise an alert
IMG_SIZE = int(os.getenv("SENTINEX_IMGSZ", "640"))
TARGET_SPECIES = ("dog", "monkey")

# Names (lower-case, substring match) that a model's classes are mapped onto our two species
SPECIES_ALIASES = {
    "dog": ("dog", "puppy", "canine"),
    "monkey": ("monkey", "macaque", "langur", "primate", "baboon", "ape"),
}

# --- Alert behaviour -------------------------------------------------------
LOG_COOLDOWN_SEC = 8        # don't write a new history row for the same species more often than this
DEVICE_ONLINE_SEC = 15      # device counts as "online" if a frame arrived within this many seconds

# --- Telegram alerts -------------------------------------------------------
# Create a bot with @BotFather and paste the token here, or set the TELEGRAM_BOT_TOKEN env variable.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
