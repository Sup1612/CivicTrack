"""OWNER: M1. Photo privacy pipeline.

1. POST /v1/media/uploads -> media_objects(status=pending) + presigned PUT to MinIO (original key)
2. POST /v1/media/{id}/complete -> `process_media_job` (Celery; inline when CT_ENV=test):
   - type sniffing by decoding (JPEG/PNG/WEBP only, max 40 MP) -> otherwise rejected
   - EXIF/GPS strip: pixels are re-encoded into a fresh JPEG without any metadata
   - face blur: OpenCV YuNet if the ONNX model is present (infra/models/face_detection_yunet_2023mar.onnx),
     else OpenCV's bundled Haar cascade; each face box is Gaussian-blurred with a margin
   - thumbnail 320 px
   - derivative stored, sha256 recorded, blurred=true, ORIGINAL DELETED."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

MAX_PIXELS = 40_000_000
ALLOWED = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class MediaRejected(ValueError):
    pass


@dataclass
class Derivative:
    image: bytes
    thumb: bytes
    sha256: str
    faces: int
    detector: str


def sniff(data: bytes) -> str:
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format or ""
            im.verify()
    except Exception as e:
        raise MediaRejected("not a decodable image") from e
    if fmt not in ALLOWED:
        raise MediaRejected(f"unsupported image type {fmt or 'unknown'}")
    return ALLOWED[fmt]


@lru_cache(maxsize=1)
def _detector() -> tuple[str, Any]:
    import cv2

    for p in Path(__file__).resolve().parents:
        model = p / "infra" / "models" / "face_detection_yunet_2023mar.onnx"
        if model.is_file() and hasattr(cv2, "FaceDetectorYN"):
            return "yunet", cv2.FaceDetectorYN.create(str(model), "", (320, 320), 0.8, 0.3, 5000)
    if hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "data"):
        return "haar", cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")  # type: ignore[attr-defined]
    return "none", None


def detect_faces(bgr: np.ndarray) -> tuple[list[tuple[int, int, int, int]], str]:
    import cv2

    kind, det = _detector()
    if det is None:  # fail closed: never publish a photo we could not check for faces
        raise MediaRejected("no face detector available (install opencv<5 or the YuNet model)")
    h, w = bgr.shape[:2]
    if kind == "yunet":
        det.setInputSize((w, h))
        _, faces = det.detect(bgr)
        boxes = [] if faces is None else [tuple(int(v) for v in f[:4]) for f in faces]
        return boxes, kind  # type: ignore[return-value]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    found = det.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(24, 24))
    return [tuple(int(v) for v in f) for f in found], kind  # type: ignore[misc]


def blur_boxes(bgr: np.ndarray, boxes: list[tuple[int, int, int, int]]) -> np.ndarray:
    import cv2

    h, w = bgr.shape[:2]
    out = bgr.copy()
    for x, y, bw, bh in boxes:
        mx, my = int(bw * 0.25), int(bh * 0.25)
        x0, y0, x1, y1 = max(x - mx, 0), max(y - my, 0), min(x + bw + mx, w), min(y + bh + my, h)
        if x1 <= x0 or y1 <= y0:
            continue
        roi = out[y0:y1, x0:x1]
        k = max(31, (max(x1 - x0, y1 - y0) // 3) | 1)
        out[y0:y1, x0:x1] = cv2.GaussianBlur(roi, (k, k), 0)
    return out


def process(data: bytes) -> Derivative:
    sniff(data)
    with Image.open(io.BytesIO(data)) as src:
        im = ImageOps.exif_transpose(src)  # honour orientation, then drop all metadata
        rgb = im.convert("RGB")
    arr = np.asarray(rgb)[:, :, ::-1].copy()  # RGB -> BGR
    boxes, kind = detect_faces(arr)
    arr = blur_boxes(arr, boxes)
    clean = Image.fromarray(arr[:, :, ::-1])  # a brand-new image object carries no EXIF/ICC/XMP
    buf = io.BytesIO()
    clean.save(buf, format="JPEG", quality=85, optimize=True)
    thumb = clean.copy()
    thumb.thumbnail((320, 320))
    tb = io.BytesIO()
    thumb.save(tb, format="JPEG", quality=75)
    img = buf.getvalue()
    return Derivative(image=img, thumb=tb.getvalue(), sha256=hashlib.sha256(img).hexdigest(), faces=len(boxes),
                      detector=kind)


async def process_media(media_id: Any) -> dict[str, Any]:
    """Worker body (also called inline in tests)."""
    from app.core.db import sessionmaker
    from app.core.storage import get_storage
    from app.domains.registry.models import MediaObject

    st = get_storage()
    async with sessionmaker()() as s:
        m = await s.get(MediaObject, media_id)
        if m is None or m.status != "pending" or not m.original_key:
            return {"status": "skipped"}
        try:
            d = process(st.get(m.original_key))
        except (MediaRejected, KeyError) as e:
            m.status, m.reject_reason = "rejected", str(e)
            if st.exists(m.original_key):
                st.delete(m.original_key)
            m.original_key = None
            await s.commit()
            return {"status": "rejected", "reason": str(e)}
        base = f"media/{m.id}"
        st.put(f"{base}/image.jpg", d.image, "image/jpeg")
        st.put(f"{base}/thumb.jpg", d.thumb, "image/jpeg")
        st.delete(m.original_key)
        m.object_key, m.thumb_key, m.original_key = f"{base}/image.jpg", f"{base}/thumb.jpg", None
        m.sha256, m.blurred, m.exif_stripped, m.faces_blurred = d.sha256, True, True, d.faces
        m.content_type, m.status = "image/jpeg", "ready"
        await s.commit()
        return {"status": "ready", "faces": d.faces, "detector": d.detector, "sha256": d.sha256}
