"""Reviewed ONNX passive presentation assessment. No identity matching."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import ApplicationError
from app.modules.liveness.model_manifest import DEST, valid

MAX_BYTES = 2 * 1024 * 1024
MEAN = np.array([151.2405, 119.5950, 107.8395], dtype=np.float32)
SCALE = np.array([63.0105, 56.4570, 55.0035], dtype=np.float32)


@dataclass(frozen=True)
class Assessment:
    status: str
    reason: str


class OnnxLivenessProvider:
    def __init__(self, path: Path = DEST) -> None:
        if not valid(path):
            raise ApplicationError(
                "liveness_unavailable", "Liveness assessment is unavailable.", 503
            )
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.input_name = self.session.get_inputs()[0].name
        self.detector = cv2.CascadeClassifier(
            str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
        )
        if self.detector.empty():
            raise ApplicationError(
                "liveness_unavailable", "Liveness assessment is unavailable.", 503
            )

    def assess(self, capture: bytes) -> Assessment:
        image = decode_capture(capture)
        if isinstance(image, Assessment):
            return image

        rgb = np.asarray(image)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        faces = self.detector.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(100, 100)
        )
        if len(faces) != 1:
            return Assessment("INCONCLUSIVE", "one_visible_face_required")
        x, y, width, height = (int(value) for value in faces[0])
        margin = int(max(width, height) * 0.15)
        crop = rgb[
            max(0, y - margin) : min(rgb.shape[0], y + height + margin),
            max(0, x - margin) : min(rgb.shape[1], x + width + margin),
        ]
        resized = cv2.resize(crop, (128, 128), interpolation=cv2.INTER_AREA)
        tensor = ((resized.astype(np.float32) - MEAN) / SCALE).transpose(2, 0, 1)[np.newaxis, ...]
        result = self.session.run(None, {self.input_name: tensor})[0]
        scores = np.asarray(result).reshape(-1)
        if len(scores) != 2 or not np.all(np.isfinite(scores)):
            return Assessment("INCONCLUSIVE", "assessment_unavailable")
        # Demo threshold only; no field validation or accuracy claim.
        if float(scores[0]) >= 0.7:
            return Assessment("LIVE_LIKELY", "passive_check")
        if float(scores[1]) >= 0.7:
            return Assessment("SPOOF_LIKELY", "passive_check")
        return Assessment("INCONCLUSIVE", "low_confidence")


def decode_capture(capture: bytes) -> Image.Image | Assessment:
    if not capture.startswith(b"\xff\xd8\xff") or len(capture) > MAX_BYTES:
        return Assessment("INCONCLUSIVE", "invalid_capture")
    try:
        with Image.open(BytesIO(capture)) as opened:
            if opened.format != "JPEG":
                return Assessment("INCONCLUSIVE", "invalid_capture")
            width, height = opened.size
            if not (320 <= width <= 2048 and 320 <= height <= 2048):
                return Assessment("INCONCLUSIVE", "invalid_dimensions")
            return ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return Assessment("INCONCLUSIVE", "invalid_capture")
