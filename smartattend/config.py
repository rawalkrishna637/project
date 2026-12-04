import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
DEFAULT_SECRET = "dev-only-change-me"
DEFAULT_REGISTRATION_CODES = ("1hk24cs099", "9763422296", "7795872955")


def registration_codes():
    codes = list(DEFAULT_REGISTRATION_CODES)
    extra = os.environ.get("TEACHER_REGISTRATION_CODES") or os.environ.get(
        "TEACHER_REGISTRATION_CODE", ""
    )
    for code in extra.split(","):
        code = code.strip()
        if code and code not in codes:
            codes.append(code)
    return codes


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or DEFAULT_SECRET
    # MySQL in .env / DATABASE_URL; SQLite is kept as a zero-setup fallback.
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///smartattend.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }

    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    MAX_SCAN_IMAGE_BYTES = 3 * 1024 * 1024

    FACE_MATCH_THRESHOLD = float(os.environ.get("FACE_MATCH_THRESHOLD", "0.45"))
    FACE_MATCH_MARGIN = float(os.environ.get("FACE_MATCH_MARGIN", "0.05"))
    FACE_SAMPLES_PER_STUDENT = int(os.environ.get("FACE_SAMPLES_PER_STUDENT", "5"))
    TEACHER_REGISTRATION_CODES = registration_codes()
    TEACHER_REGISTRATION_CODE = TEACHER_REGISTRATION_CODES[0]
