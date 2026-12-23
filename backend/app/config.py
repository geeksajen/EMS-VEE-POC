"""Central configuration for the EMS VEE POC.

All tunables of the VEE engine live here so they can be reasoned about (and
later moved to a per-meter rule table) in one place.
"""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.getenv("EMS_DATABASE_URL", f"sqlite:///{(DATA_DIR / 'ems_vee.db').as_posix()}")

# ---- Login ------------------------------------------------------------------
# Password of the first account ("admin"); generated and logged once if unset.
INITIAL_ADMIN_PASSWORD = os.getenv("EMS_ADMIN_PASSWORD") or None
# Set to 1 when HTTPS ends at a proxy in front of the API, so the session
# cookie is never sent over plain HTTP. (Direct HTTPS is detected.)
COOKIE_SECURE = os.getenv("EMS_COOKIE_SECURE", "") == "1"

# ---- Automatic import and mail -----------------------------------------------
# New files in this folder are imported, then moved to its done/ or failed/. Set
# here and not in the application: it decides which files the server touches.
IMPORT_DIR = Path(os.getenv("EMS_IMPORT_DIR") or DATA_DIR / "inbox")
SMTP_HOST = os.getenv("EMS_SMTP_HOST", "").strip()
SMTP_SECURITY = os.getenv("EMS_SMTP_SECURITY", "").strip().lower() or "starttls"  # starttls, ssl or none
SMTP_PORT = int(os.getenv("EMS_SMTP_PORT") or {"ssl": 465, "none": 25}.get(SMTP_SECURITY, 587))
SMTP_USER = os.getenv("EMS_SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("EMS_SMTP_PASSWORD", "")
MAIL_FROM = os.getenv("EMS_MAIL_FROM", "").strip() or SMTP_USER

# ---- Time grid --------------------------------------------------------------
INTERVAL = timedelta(minutes=15)
INTERVALS_PER_DAY = 96
SEED_DAYS = 7
# The site runs on local time (Asia/Taipei, fixed +08:00) – load shapes and
# weekday/weekend classification use local time; storage is always UTC.
SITE_UTC_OFFSET = timedelta(hours=8)

# ---- Validation rules -------------------------------------------------------
FLATLINE_MIN_INTERVALS = 8          # >= 2h of bit-identical non-zero values => frozen
SPIKE_RATIO = 2.5                   # post-outage kW > ratio x median of last valid readings => spike
SPIKE_LOOKBACK_INTERVALS = 8        # how many valid readings before the gap form the reference
KWH_RANGE_TOLERANCE = 1.05          # interval kWh may not exceed rated_kW * 0.25h * tol
# Note: for cumulative registers the first delta after a gap always spans
# several intervals, so it is flagged SPIKE unconditionally.

# Main / sub-meter balance: share of the main meter that no sub-meter measures
BALANCE_BAND_PP = 3.0               # a day further from the usual share than this is flagged
BALANCE_DAY_COVERAGE = 0.85         # days with fewer comparable intervals are not judged

# ---- Estimation rules -------------------------------------------------------
MAX_LINEAR_INTERVALS = 4            # runs <= 1h => linear interpolation, longer => like-day
LIKE_DAY_MAX_DAYS = 5               # average at most N reference days

SYSTEM_ACTOR = "system:vee-engine"
