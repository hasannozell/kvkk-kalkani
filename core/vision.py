"""Çoklu Ortam (Multi-Modal) Görsel Redaksiyon: Yüz ve QR Kod Tespiti & Bulanıklaştırma."""

from __future__ import annotations

import io
import os
from functools import lru_cache
from typing import Any

import cv2
import numpy as np
import pymupdf as fitz
from PIL import Image, ImageDraw

from core.documents import _scrub_pdf_metadata, compute_sub_rect


@lru_cache(maxsize=2)
def _load_haar_cascade(filename: str):
    path = os.path.join(cv2.data.haarcascades, filename)
    if not os.path.exists(path):
        return None
    clf = cv2.CascadeClassifier(path)
    return None if clf.empty() else clf


def _bytes_to_bgr(img_bytes: bytes) -> np.ndarray:
    arr = np.frombuffer(img_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        pil_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    return bgr


def _iou(a: dict[str, int], b: dict[str, int]) -> float:
    ix0 = max(a["x0"], b["x0"])
    iy0 = max(a["y0"], b["y0"])
    ix1 = min(a["x1"], b["x1"])
    iy1 = min(a["y1"], b["y1"])
    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
    if inter == 0:
        return 0.0
    area_a = max(1, (a["x1"] - a["x0"]) * (a["y1"] - a["y0"]))
    area_b = max(1, (b["x1"] - b["x0"]) * (b["y1"] - b["y0"]))
    return inter / float(area_a + area_b - inter)


def _nms_boxes(boxes: list[dict[str, Any]], iou_thresh: float = 0.35) -> list[dict[str, Any]]:
    sorted_boxes = sorted(
        boxes,
        key=lambda b: (b["x1"] - b["x0"]) * (b["y1"] - b["y0"]),
        reverse=True,
    )
    kept: list[dict[str, Any]] = []
    for box in sorted_boxes:
        if any(_iou(box, ex) > iou_thresh for ex in kept):
            continue
        kept.append(box)
    return kept


def detect_faces_in_image(
    img_bytes: bytes,
    scale_factor: float = 1.12,
    min_neighbors: int = 5,
    min_size: tuple[int, int] = (32, 32),
) -> list[dict[str, Any]]:
    """Kimlik fotokopisi, CV veya belge görsellerindeki yüzleri OpenCV Haar Cascade ile tespit eder."""
    bgr = _bytes_to_bgr(img_bytes)
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)

    raw_boxes: list[dict[str, Any]] = []
    for cascade_name in ("haarcascade_frontalface_default.xml", "haarcascade_frontalface_alt2.xml"):
        clf = _load_haar_cascade(cascade_name)
        if clf is None:
            continue
        faces = clf.detectMultiScale(
            gray,
            scaleFactor=scale_factor,
            minNeighbors=min_neighbors,
            minSize=min_size,
        )
        for (x, y, fw, fh) in faces:
            pad_x = int(fw * 0.08)
            pad_y = int(fh * 0.08)
            raw_boxes.append(
                {
                    "type": "FACE",
                    "label": "Yüz Fotoğrafı (Biyometrik)",
                    "x0": max(0, int(x) - pad_x),
                    "y0": max(0, int(y) - pad_y),
                    "x1": min(w, int(x + fw) + pad_x),
                    "y1": min(h, int(y + fh) + pad_y),
                    "decoded": "",
                }
            )
    return _nms_boxes(raw_boxes, iou_thresh=0.35)


def detect_qr_codes_in_image(img_bytes: bytes) -> list[dict[str, Any]]:
    """Belge görsellerindeki QR kodlarını OpenCV QRCodeDetector ile tespit ve deşifre eder."""
    bgr = _bytes_to_bgr(img_bytes)
    h, w = bgr.shape[:2]
    detector = cv2.QRCodeDetector()
    found: list[dict[str, Any]] = []

    try:
        retval, decoded_info, points, _ = detector.detectAndDecodeMulti(bgr)
        if retval and points is not None:
            for idx, pts in enumerate(points):
                xs = pts[:, 0]
                ys = pts[:, 1]
                pad = 6
                dec = decoded_info[idx] if (decoded_info and idx < len(decoded_info)) else ""
                found.append(
                    {
                        "type": "QR_CODE",
                        "label": "QR Kod",
                        "x0": max(0, int(np.min(xs)) - pad),
                        "y0": max(0, int(np.min(ys)) - pad),
                        "x1": min(w, int(np.max(xs)) + pad),
                        "y1": min(h, int(np.max(ys)) + pad),
                        "decoded": str(dec or ""),
                    }
                )
    except Exception:
        pass

    if not found:
        try:
            dec, pts, _ = detector.detectAndDecode(bgr)
            if pts is not None and len(pts) > 0:
                pts2 = pts.reshape(-1, 2)
                pad = 6
                found.append(
                    {
                        "type": "QR_CODE",
                        "label": "QR Kod",
                        "x0": max(0, int(np.min(pts2[:, 0])) - pad),
                        "y0": max(0, int(np.min(pts2[:, 1])) - pad),
                        "x1": min(w, int(np.max(pts2[:, 0])) + pad),
                        "y1": min(h, int(np.max(pts2[:, 1])) + pad),
                        "decoded": str(dec or ""),
                    }
                )
        except Exception:
            pass

    return _nms_boxes(found, iou_thresh=0.4)


def _apply_region_redaction(bgr: np.ndarray, x0: int, y0: int, x1: int, y1: int, style: str = "blur"):
    roi = bgr[y0:y1, x0:x1]
    if roi.size == 0:
        return
    rh, rw = roi.shape[:2]
    if style == "black":
        bgr[y0:y1, x0:x1] = (0, 0, 0)
    elif style == "pixelate":
        blocks = max(6, min(14, min(rw, rh) // 8))
        small = cv2.resize(roi, (blocks, blocks), interpolation=cv2.INTER_LINEAR)
        pix = cv2.resize(small, (rw, rh), interpolation=cv2.INTER_NEAREST)
        bgr[y0:y1, x0:x1] = pix
    else:
        # Güçlü Gaussian bulanıklaştırma
        k = max(21, (min(rw, rh) // 2) | 1)
        if k % 2 == 0:
            k += 1
        bgr[y0:y1, x0:x1] = cv2.GaussianBlur(roi, (k, k), 0)


def redact_visual_regions(
    img_bytes: bytes,
    regions: list[dict[str, Any]],
    style: str = "blur",
) -> bytes:
    """Belirtilen yüz / QR bölgelerini seçilen stille (blur | pixelate | black) anonimleştirir."""
    bgr = _bytes_to_bgr(img_bytes)
    h, w = bgr.shape[:2]
    for reg in regions:
        x0 = max(0, min(w, int(reg["x0"])))
        y0 = max(0, min(h, int(reg["y0"])))
        x1 = max(0, min(w, int(reg["x1"])))
        y1 = max(0, min(h, int(reg["y1"])))
        if x1 > x0 and y1 > y0:
            _apply_region_redaction(bgr, x0, y0, x1, y1, style=style)

    ok, enc = cv2.imencode(".png", bgr)
    if not ok:
        raise RuntimeError("Görsel PNG olarak kodlanamadı.")
    return enc.tobytes()


def redact_multimodal_image_bytes(
    img_bytes: bytes,
    ocr_boxes: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    redact_faces: bool = True,
    redact_qr: bool = True,
    visual_style: str = "blur",
) -> tuple[bytes, list[dict[str, Any]]]:
    """Tek geçişte metin PII karartması + yüz & QR kod bulanıklaştırması uygular."""
    bgr = _bytes_to_bgr(img_bytes)
    h, w = bgr.shape[:2]

    detected_visual: list[dict[str, Any]] = []
    if redact_faces:
        detected_visual.extend(detect_faces_in_image(img_bytes))
    if redact_qr:
        detected_visual.extend(detect_qr_codes_in_image(img_bytes))

    # 1. Yüz ve QR bölgelerini bulanıklaştır / pikselleştir
    for reg in detected_visual:
        _apply_region_redaction(bgr, reg["x0"], reg["y0"], reg["x1"], reg["y1"], style=visual_style)

    # 2. OCR metin PII alanlarını siyah karart
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb)
    draw = ImageDraw.Draw(pil_img)
    for ent in entities:
        for box in ocr_boxes:
            if max(ent["start"], box["start"]) < min(ent["end"], box["end"]):
                rx0, ry0, rx1, ry1 = compute_sub_rect(box, ent, pad=2.0)
                draw.rectangle([rx0, ry0, rx1, ry1], fill=(0, 0, 0))

    out = io.BytesIO()
    pil_img.save(out, format="PNG")
    out.seek(0)
    return out.getvalue(), detected_visual


def redact_pdf_visual_elements(
    pdf_bytes: bytes,
    redact_faces: bool = True,
    redact_qr: bool = True,
    dpi: int = 160,
    scrub_metadata: bool = True,
) -> tuple[bytes, int]:
    """PDF sayfalarındaki yüz ve QR kod alanlarını tespit edip kalıcı olarak karartır."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_visual = 0

    for page in doc:
        pix = page.get_pixmap(dpi=dpi)
        png_bytes = pix.tobytes("png")
        regions: list[dict[str, Any]] = []
        if redact_faces:
            regions.extend(detect_faces_in_image(png_bytes))
        if redact_qr:
            regions.extend(detect_qr_codes_in_image(png_bytes))

        if regions:
            sx = page.rect.width / pix.width
            sy = page.rect.height / pix.height
            for reg in regions:
                rect = fitz.Rect(reg["x0"] * sx, reg["y0"] * sy, reg["x1"] * sx, reg["y1"] * sy)
                page.add_redact_annot(rect, fill=(0, 0, 0))
            page.apply_redactions()
            total_visual += len(regions)

    if scrub_metadata:
        _scrub_pdf_metadata(doc)

    out_bytes = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return out_bytes, total_visual
