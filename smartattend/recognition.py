import base64
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .extensions import db
from .models import FaceSample, Student

MODEL_DIR = Path(__file__).resolve().parent / "models"
DETECTOR_PATH = MODEL_DIR / "face_detection_yunet_2023mar.onnx"
RECOGNIZER_PATH = MODEL_DIR / "face_recognition_sface_2021dec.onnx"

DETECTION_SCORE = 0.8
ALIGNED_SIZE = (112, 112)


@dataclass
class MatchResult:
    status: str  # ok | no_face | multiple_faces | unrecognized | ambiguous
    student_id: int | None = None
    confidence: float | None = None


class FaceRecognizer:
    """YuNet face detection + SFace embeddings from the OpenCV model zoo.

    Detection, alignment and embedding are isolated here so the attendance
    workflow stays independent of the model choice.
    """

    def __init__(self, app):
        self.app = app
        if not DETECTOR_PATH.exists() or not RECOGNIZER_PATH.exists():
            raise RuntimeError(
                "Face models are missing. Run `flask --app run.py download-models`."
            )
        self._lock = threading.RLock()
        self._cache = None  # list[tuple[student_id, np.ndarray]]
        self._detector = cv2.FaceDetectorYN.create(
            str(DETECTOR_PATH), "", (320, 320), DETECTION_SCORE, 0.3, 5000
        )
        self._embedder = cv2.FaceRecognizerSF.create(str(RECOGNIZER_PATH), "")

    # ---------- image handling ----------

    def _decode(self, data_url):
        if not isinstance(data_url, str) or not data_url:
            return None
        payload = data_url.split(",", 1)[1] if data_url.startswith("data:") else data_url
        try:
            raw = base64.b64decode(payload, validate=True)
        except (ValueError, TypeError):
            return None
        if len(raw) > self.app.config["MAX_SCAN_IMAGE_BYTES"]:
            return None
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)

    def _detect(self, image):
        """Return detected faces sorted by area, each row as YuNet provides it."""
        height, width = image.shape[:2]
        self._detector.setInputSize((width, height))
        _, faces = self._detector.detect(image)
        if faces is None:
            return []
        return sorted(faces, key=lambda face: face[2] * face[3], reverse=True)

    def _align(self, image, face):
        aligned = self._embedder.alignCrop(image, face)
        if aligned is None or aligned.size == 0:
            return None
        return aligned

    def _embed(self, aligned_face):
        if aligned_face.shape[:2] != (ALIGNED_SIZE[1], ALIGNED_SIZE[0]):
            aligned_face = cv2.resize(aligned_face, ALIGNED_SIZE)
        return self._embedder.feature(aligned_face)

    # ---------- enrollment ----------

    def prepare_enrollment_image(self, data_url):
        """Return (processed_face_bytes, None) or (None, error_code)."""
        image = self._decode(data_url)
        if image is None:
            return None, "bad_image"
        with self._lock:
            faces = self._detect(image)
        if not faces:
            return None, "no_face"
        if len(faces) > 1:
            return None, "multiple_faces"
        aligned = self._align(image, faces[0])
        if aligned is None:
            return None, "no_face"
        ok, buffer = cv2.imencode(".jpg", aligned, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            return None, "bad_image"
        return buffer.tobytes(), None

    # ---------- matching ----------

    def invalidate(self):
        with self._lock:
            self._cache = None

    def _samples(self):
        if self._cache is not None:
            return self._cache
        rows = (
            db.session.query(FaceSample.student_id, FaceSample.image)
            .join(Student)
            .filter(Student.active.is_(True))
            .all()
        )
        cache = []
        for student_id, blob in rows:
            aligned = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_COLOR)
            if aligned is None:
                continue
            cache.append((student_id, self._embed(aligned)))
        self._cache = cache
        return cache

    def rebuild(self):
        with self._lock:
            self._cache = None
            return len(self._samples())

    def match(self, data_url):
        image = self._decode(data_url)
        if image is None:
            return MatchResult("no_face")
        with self._lock:
            faces = self._detect(image)
            if not faces:
                return MatchResult("no_face")
            if len(faces) > 1:
                return MatchResult("multiple_faces")

            aligned = self._align(image, faces[0])
            if aligned is None:
                return MatchResult("no_face")
            query = self._embed(aligned)

            samples = self._samples()
            if not samples:
                return MatchResult("unrecognized")

            scores = {}
            for student_id, embedding in samples:
                score = float(
                    self._embedder.match(
                        query, embedding, cv2.FaceRecognizerSF_FR_COSINE
                    )
                )
                if score > scores.get(student_id, -1.0):
                    scores[student_id] = score

        threshold = self.app.config["FACE_MATCH_THRESHOLD"]
        margin = self.app.config["FACE_MATCH_MARGIN"]
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        best_id, best_score = ranked[0]

        if best_score < threshold:
            return MatchResult("unrecognized", confidence=round(best_score, 4))
        if len(ranked) > 1 and best_score - ranked[1][1] < margin:
            return MatchResult("ambiguous", confidence=round(best_score, 4))
        return MatchResult("ok", student_id=best_id, confidence=round(best_score, 4))
