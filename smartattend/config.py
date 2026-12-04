import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
DEFAULT_SECRET = "dev-only-change-me"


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
    TEACHER_REGISTRATION_CODE = os.environ.get(
        "TEACHER_REGISTRATION_CODE", "1hk24cs099"
    )
