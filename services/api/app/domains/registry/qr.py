"""OWNER: M1. QR tokens, short codes and sticker PDFs.

token      = "ct1." + base62(asset_uuid) + "." + base62(HMAC_SHA256(CT_QR_HMAC_SECRET, asset_uuid.bytes)[:8])
QR URL     = {CT_PUBLIC_BASE_URL}/r/<token>   (served by M4's PWA, which calls GET /v1/qr/resolve/<token>)
short code = 6 chars, Crockford base32 without 0/O/1/I  ->  alphabet 23456789ABCDEFGHJKMNPQRSTVWXYZ (30 symbols)
ivr digits = short code typed on a phone keypad (A,B,C->2 ...), used for IVR code entry."""
from __future__ import annotations

import hashlib
import hmac
import io
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.config import settings

B62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
SHORT_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
_KEYPAD = {**{c: "2" for c in "ABC"}, **{c: "3" for c in "DEF"}, **{c: "4" for c in "GHI"},
           **{c: "5" for c in "JKL"}, **{c: "6" for c in "MNO"}, **{c: "7" for c in "PQRS"},
           **{c: "8" for c in "TUV"}, **{c: "9" for c in "WXYZ"}}


def b62encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    out = ""
    while n:
        n, r = divmod(n, 62)
        out = B62[r] + out
    return out or "0"


def b62decode(s: str, length: int) -> bytes:
    n = 0
    for ch in s:
        n = n * 62 + B62.index(ch)
    return n.to_bytes(length, "big")


def _mac(asset_id: uuid.UUID) -> bytes:
    return hmac.new(settings.qr_hmac_secret.encode(), asset_id.bytes, hashlib.sha256).digest()[:8]


def make_token(asset_id: uuid.UUID) -> str:
    return f"ct1.{b62encode(asset_id.bytes)}.{b62encode(_mac(asset_id))}"


class BadToken(ValueError):
    pass


def parse_token(token: str) -> uuid.UUID:
    try:
        ver, a, m = token.split(".")
        if ver != "ct1":
            raise BadToken("unknown token version")
        aid = uuid.UUID(bytes=b62decode(a, 16))
        if not hmac.compare_digest(b62decode(m, 8), _mac(aid)):
            raise BadToken("bad signature")
        return aid
    except BadToken:
        raise
    except Exception as e:
        raise BadToken("malformed token") from e


def short_code_for(asset_id: uuid.UUID, attempt: int = 0) -> str:
    h = hashlib.sha256(asset_id.bytes + attempt.to_bytes(2, "big")).digest()
    n = int.from_bytes(h[:8], "big")
    out = ""
    for _ in range(6):
        n, r = divmod(n, len(SHORT_ALPHABET))
        out += SHORT_ALPHABET[r]
    return out


def normalise_short_code(code: str) -> str:
    c = code.strip().upper().replace("O", "0")
    return c.replace("I", "1").replace("L", "1")  # never valid -> lookup simply fails


def keypad_digits(code: str) -> str:
    return "".join(_KEYPAD.get(c, c) for c in code.upper())


def qr_url(asset_id: uuid.UUID) -> str:
    return f"{settings.public_base_url.rstrip('/')}/r/{make_token(asset_id)}"


# ----------------------------------------------------------------------------------------------- sticker PDF
@dataclass
class StickerData:
    asset_id: uuid.UUID
    name: str
    asset_class: str
    short_code: str
    panchayat_name: str
    low_reachability: bool = False
    spot_distance_m: float | None = None
    spot_lon: float | None = None
    spot_lat: float | None = None


KN = {
    "title": "ನೀರಿನ ಎಟಿಎಂ – ದೂರು ನೀಡಿ",
    "how": "QR ಸ್ಕ್ಯಾನ್ ಮಾಡಿ, ಮಿಸ್ಡ್ ಕಾಲ್ ನೀಡಿ ಅಥವಾ SMS ಕಳುಹಿಸಿ",
    "spot": "ಇಲ್ಲಿ ಸಿಗ್ನಲ್ ದುರ್ಬಲ. ಹತ್ತಿರದ ಸಿಗ್ನಲ್ ಸ್ಥಳ",
}


@lru_cache(maxsize=1)
def _kannada_font() -> str | None:
    """Register a Kannada-capable TTF if available. NOTE: reportlab does not shape Indic conjuncts; the Docker image
    ships Noto Sans Kannada and simple words render acceptably [VERIFY with native readers before pilot print]."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        Path(__file__).resolve().parents[5] / "infra" / "fonts" / "NotoSansKannada-Regular.ttf",
        Path("/usr/share/fonts/truetype/noto/NotoSansKannada-Regular.ttf"),
        Path("C:/Windows/Fonts/Nirmala.ttf"),
    ]
    for p in candidates:
        if p.is_file():
            try:
                pdfmetrics.registerFont(TTFont("CTKannada", str(p)))
                return "CTKannada"
            except Exception:
                continue
    return None


STICKER_W_MM, STICKER_H_MM = 70.0, 74.0


def _draw_sticker(c: object, x: float, y: float, d: StickerData) -> None:
    import segno
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader

    cv = c  # reportlab canvas
    w, h = STICKER_W_MM * mm, STICKER_H_MM * mm
    cv.setLineWidth(0.6)  # type: ignore[attr-defined]
    cv.roundRect(x + 1 * mm, y + 1 * mm, w - 2 * mm, h - 2 * mm, 3 * mm)  # type: ignore[attr-defined]
    buf = io.BytesIO()
    segno.make(qr_url(d.asset_id), error="m").save(buf, kind="png", scale=6, border=1)
    buf.seek(0)
    q = 30 * mm
    cv.drawImage(ImageReader(buf), x + 3 * mm, y + h - q - 9 * mm, q, q)  # type: ignore[attr-defined]
    kn = _kannada_font()
    cv.setFont("Helvetica-Bold", 8)  # type: ignore[attr-defined]
    cv.drawString(x + 4 * mm, y + h - 6 * mm, f"{d.asset_class.replace('_', ' ').upper()} · Report a fault")  # type: ignore[attr-defined]
    if kn:
        cv.setFont(kn, 7)  # type: ignore[attr-defined]
        cv.drawString(x + 4 * mm, y + h - 9 * mm + 1, KN["title"])  # type: ignore[attr-defined]
    tx = x + 35 * mm
    cv.setFont("Helvetica", 6.5)  # type: ignore[attr-defined]
    cv.drawString(tx, y + h - 14 * mm, "CODE")  # type: ignore[attr-defined]
    cv.setFont("Helvetica-Bold", 15)  # type: ignore[attr-defined]
    cv.drawString(tx, y + h - 20 * mm, d.short_code)  # type: ignore[attr-defined]
    cv.setFont("Helvetica", 6.5)  # type: ignore[attr-defined]
    cv.drawString(tx, y + h - 25 * mm, f"Missed call: {settings.ivr_number}")  # type: ignore[attr-defined]
    cv.drawString(tx, y + h - 29 * mm, f"SMS to {settings.sms_shortcode}:")  # type: ignore[attr-defined]
    cv.setFont("Helvetica-Bold", 7)  # type: ignore[attr-defined]
    cv.drawString(tx, y + h - 33 * mm, f"ATM {d.short_code} FAULT")  # type: ignore[attr-defined]
    cv.setFont("Helvetica", 6.5)  # type: ignore[attr-defined]
    yy = y + h - 44 * mm
    cv.drawString(x + 4 * mm, yy, d.name[:48])  # type: ignore[attr-defined]
    cv.drawString(x + 4 * mm, yy - 3.5 * mm, d.panchayat_name[:48])  # type: ignore[attr-defined]
    cv.drawString(x + 4 * mm, yy - 7 * mm, "Scan QR, give a missed call, or send the SMS.")  # type: ignore[attr-defined]
    if kn:
        cv.setFont(kn, 6.5)  # type: ignore[attr-defined]
        cv.drawString(x + 4 * mm, yy - 10.5 * mm, KN["how"])  # type: ignore[attr-defined]
    if d.low_reachability and d.spot_distance_m is not None:
        cv.setFont("Helvetica-Bold", 6.5)  # type: ignore[attr-defined]
        loc = f" ({d.spot_lat:.5f}, {d.spot_lon:.5f})" if d.spot_lat is not None and d.spot_lon is not None else ""
        cv.drawString(x + 4 * mm, yy - 15 * mm,  # type: ignore[attr-defined]
                      f"Weak signal here. Nearest signal spot: {d.spot_distance_m:.0f} m{loc}")
        if kn:
            cv.setFont(kn, 6.5)  # type: ignore[attr-defined]
            cv.drawString(x + 4 * mm, yy - 18.5 * mm, f"{KN['spot']}: {d.spot_distance_m:.0f} m")  # type: ignore[attr-defined]


def sticker_pdf(d: StickerData) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(STICKER_W_MM * mm, STICKER_H_MM * mm))
    c.setTitle(f"CivicTrack sticker {d.short_code}")
    _draw_sticker(c, 0, 0, d)
    c.showPage()
    c.save()
    return buf.getvalue()


def sheet_pdf(items: list[StickerData], title: str = "CivicTrack stickers") -> bytes:
    """A4 sheets, 12 stickers each (3 columns x 4 rows)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(title)
    pw, ph = A4
    mx = (pw - 3 * STICKER_W_MM * mm) / 2
    my = (ph - 4 * STICKER_H_MM * mm) / 2
    for i, d in enumerate(items):
        slot = i % 12
        if i and slot == 0:
            c.showPage()
        col, row = slot % 3, slot // 3
        _draw_sticker(c, mx + col * STICKER_W_MM * mm, ph - my - (row + 1) * STICKER_H_MM * mm, d)
    c.showPage()
    c.save()
    return buf.getvalue()
