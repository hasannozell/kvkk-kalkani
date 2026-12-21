"""Belge okuma, format koruyarak DOCX maskeleme, metadata temizlemeli PDF redaksiyon ve OCR."""

from __future__ import annotations

import io
import re
from functools import lru_cache
from typing import Any, Callable

import pymupdf as fitz
import numpy as np
from docx import Document
from PIL import Image, ImageDraw
from pypdf import PdfReader

from core.config import tr_lower
from core.masker import mask_text


@lru_cache(maxsize=1)
def load_ocr_reader():
    """EasyOCR okuyucusunu önbellekli yükler (GPU varsa otomatik kullanır)."""
    import easyocr

    try:
        import torch

        use_gpu = torch.cuda.is_available()
    except Exception:
        use_gpu = False
    return easyocr.Reader(["tr", "en"], gpu=use_gpu)


def _iter_docx_paragraphs(doc: Document):
    """DOCX içindeki tüm paragrafları (gövde, tablolar, üstbilgi ve altbilgi) tekil olarak gezer."""
    seen_p = set()

    def yield_container(container):
        for p in container.paragraphs:
            if p._p not in seen_p:
                seen_p.add(p._p)
                yield p
        for table in container.tables:
            seen_cells = set()
            for row in table.rows:
                for cell in row.cells:
                    # Birleştirilmiş (merged) hücrelerin aynı XML elemanını tekrar etmesini önle
                    if cell._tc in seen_cells:
                        continue
                    seen_cells.add(cell._tc)
                    yield from yield_container(cell)

    yield from yield_container(doc)
    for section in doc.sections:
        for hdr_ftr in (
            section.header,
            section.footer,
            section.first_page_header,
            section.first_page_footer,
            section.even_page_header,
            section.even_page_footer,
        ):
            if hdr_ftr is not None:
                yield from yield_container(hdr_ftr)


def extract_docx_text(file_bytes: bytes) -> str:
    """DOCX gövde paragrafları, tablolar ve üstbilgi/altbilgilerdeki tüm metni çıkarır."""
    doc = Document(io.BytesIO(file_bytes))
    lines = [p.text for p in _iter_docx_paragraphs(doc) if p.text.strip()]
    return "\n".join(lines)


def _replace_paragraph_preserving_runs(paragraph, entities: list[dict[str, Any]], replacements: list[str]):
    """Paragraf içindeki varlıkları run biçimlendirmesini (kalın/italik/font/renk) koruyarak değiştirir."""
    if not entities or not paragraph.runs:
        return

    # Her run'ın paragraf içindeki karakter aralığını çıkar
    run_spans = []
    pos = 0
    for r in paragraph.runs:
        r_len = len(r.text)
        run_spans.append([r, pos, pos + r_len])
        pos += r_len

    # Sondan başa doğru değiştirerek önceki indekslerin kaymasını engelle
    for ent, rep in sorted(zip(entities, replacements), key=lambda pair: pair[0]["start"], reverse=True):
        e_start, e_end = ent["start"], ent["end"]
        first_touched = True
        for item in run_spans:
            r, r_start, r_end = item
            if r_end <= e_start or r_start >= e_end:
                continue
            local_start = max(0, e_start - r_start)
            local_end = min(len(r.text), e_end - r_start)
            if first_touched:
                r.text = r.text[:local_start] + rep + r.text[local_end:]
                first_touched = False
            else:
                r.text = r.text[:local_start] + r.text[local_end:]


def mask_docx_preserving_format(
    docx_bytes: bytes,
    detect_fn: Callable[[str], list[dict[str, Any]]],
    style: str = "Geri Çözülebilir ([PERSON_1])",
    scrub_metadata: bool = True,
    allowed_values: set[str] | None = None,
    shared_state: dict[str, Any] | None = None,
) -> tuple[bytes, dict[str, str]]:
    """Orijinal DOCX dosyasını tablo, üstbilgi/altbilgi ve yazı tipi biçimini koruyarak maskeler.

    ``allowed_values`` verilirse yalnızca onaylı değerler maskelenir.
    ``shared_state`` verilirse birden fazla DOCX belgesi arasında aynı ``[PERSON_1]`` tutarlılığı korunur.
    """
    doc = Document(io.BytesIO(docx_bytes))
    state: dict[str, Any] = shared_state if shared_state is not None else {}

    for p in _iter_docx_paragraphs(doc):
        if not p.text.strip():
            continue
        ents = detect_fn(p.text)
        if allowed_values is not None:
            ents = [e for e in ents if tr_lower(e["value"].strip()) in allowed_values]
        if not ents:
            continue

        sorted_ents = sorted(ents, key=lambda x: x["start"])
        masked_p, _ = mask_text(p.text, sorted_ents, style=style, shared_state=state)

        reps = []
        val_to_token = state.get("val_to_token", {})
        pseudo_cache = state.get("pseudo_cache", {})
        from core.masker import partial_mask

        for ent in sorted_ents:
            if style == "Geri Çözülebilir ([PERSON_1])":
                reps.append(val_to_token[(ent["label"], ent["value"])])
            elif style == "Etiketli ([PERSON])":
                reps.append(f"[{ent['label']}]")
            elif style == "Sansürlü (***)":
                reps.append("***")
            elif style == "Kısmi Maskeleme (A**** Y*****)":
                reps.append(partial_mask(ent["value"], ent["label"]))
            else:
                reps.append(pseudo_cache.get((ent["label"], ent["value"]), f"[{ent['label']}]"))

        if p.runs:
            _replace_paragraph_preserving_runs(p, sorted_ents, reps)
        else:
            p.text = masked_p

    if scrub_metadata:
        props = doc.core_properties
        props.author = ""
        props.last_modified_by = ""
        props.comments = ""
        props.keywords = ""
        props.subject = ""
        props.title = ""

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue(), dict(state.get("key_map", {}))


def extract_digital_text(file_bytes: bytes, ext: str) -> str:
    """TXT, dijital PDF ve DOCX (tablolar + başlıklar dahil) dosyalarından metin çıkarır."""
    if ext == "txt":
        return file_bytes.decode("utf-8", errors="ignore")
    elif ext == "pdf":
        reader = PdfReader(io.BytesIO(file_bytes))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    elif ext == "docx":
        return extract_docx_text(file_bytes)
    return ""


def run_ocr_on_pil_image(
    pil_img: Image.Image,
    page_idx: int = 0,
    char_offset: int = 0,
    ocr_reader=None,
) -> tuple[str, list[dict[str, Any]], int]:
    """PIL görseli üzerinde EasyOCR çalıştırıp metin ve kelime kutularını döndürür."""
    reader = ocr_reader if ocr_reader is not None else load_ocr_reader()
    rgb_img = pil_img.convert("RGB")
    img_w, img_h = rgb_img.size
    results = reader.readtext(np.array(rgb_img), detail=1, paragraph=False)

    parts = []
    boxes = []
    cursor = char_offset
    prev_y_mid = None
    prev_h = None

    for bbox, txt, _conf in results:
        txt = txt.strip()
        if not txt:
            continue
        xs = [pt[0] for pt in bbox]
        ys = [pt[1] for pt in bbox]
        x_min, x_max = float(min(xs)), float(max(xs))
        y_min, y_max = float(min(ys)), float(max(ys))
        y_mid = (y_min + y_max) / 2.0
        box_h = max(1.0, y_max - y_min)

        if parts:
            sep = (
                " "
                if (prev_y_mid is not None and abs(y_mid - prev_y_mid) < max(prev_h, box_h) * 0.6)
                else "\n"
            )
            parts.append(sep)
            cursor += len(sep)

        start = cursor
        parts.append(txt)
        cursor += len(txt)
        end = cursor

        boxes.append(
            {
                "page": page_idx,
                "start": start,
                "end": end,
                "x_min": x_min,
                "y_min": y_min,
                "x_max": x_max,
                "y_max": y_max,
                "img_w": img_w,
                "img_h": img_h,
                "text": txt,
            }
        )
        prev_y_mid = y_mid
        prev_h = box_h

    return "".join(parts), boxes, cursor


def run_ocr_on_pdf_bytes(
    pdf_bytes: bytes,
    dpi: int = 180,
    ocr_reader=None,
) -> tuple[str, list[dict[str, Any]]]:
    """Taranmış PDF sayfalarını görsele çevirip OCR uygular."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    all_parts = []
    all_boxes = []
    cursor = 0

    for page_idx, page in enumerate(doc):
        if page_idx > 0:
            all_parts.append("\n\n")
            cursor += 2
        pix = page.get_pixmap(dpi=dpi)
        pil_img = Image.open(io.BytesIO(pix.tobytes("png")))
        page_text, page_boxes, cursor = run_ocr_on_pil_image(
            pil_img, page_idx=page_idx, char_offset=cursor, ocr_reader=ocr_reader
        )
        all_parts.append(page_text)
        all_boxes.extend(page_boxes)

    doc.close()
    return "".join(all_parts), all_boxes


def extract_document_content(
    file_name: str,
    file_bytes: bytes,
    force_pdf_ocr: bool = False,
    ocr_reader=None,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Belge türüne göre metin, dosya modu ve varsa OCR kutularını döndürür."""
    ext = file_name.lower().split(".")[-1]
    if ext in ("png", "jpg", "jpeg"):
        pil_img = Image.open(io.BytesIO(file_bytes))
        text, boxes, _ = run_ocr_on_pil_image(pil_img, ocr_reader=ocr_reader)
        return text, "image", boxes
    elif ext == "pdf":
        digital_txt = extract_digital_text(file_bytes, "pdf")
        if force_pdf_ocr or len(digital_txt.strip()) < 20:
            text, boxes = run_ocr_on_pdf_bytes(file_bytes, ocr_reader=ocr_reader)
            return text, "pdf_scanned", boxes
        return digital_txt, "pdf_digital", []
    else:
        return extract_digital_text(file_bytes, ext), ext, []


def create_docx_bytes(text: str) -> bytes:
    """Düz metinden yeni bir DOCX dosyası üretir."""
    doc = Document()
    for line in text.split("\n"):
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


def compute_sub_rect(box: dict[str, Any], ent: dict[str, Any], pad: float = 2.0):
    """OCR kutusu içinde yalnızca ilgili varlığın karakter aralığına denk gelen alt dikdörtgeni hesaplar."""
    ov_start = max(ent["start"], box["start"])
    ov_end = min(ent["end"], box["end"])
    box_len = max(1, box["end"] - box["start"])
    r0 = (ov_start - box["start"]) / box_len
    r1 = (ov_end - box["start"]) / box_len

    bw = box["x_max"] - box["x_min"]
    rx0 = max(0.0, box["x_min"] + bw * r0 - pad)
    rx1 = min(float(box["img_w"]), box["x_min"] + bw * r1 + pad)
    ry0 = max(0.0, box["y_min"] - pad)
    ry1 = min(float(box["img_h"]), box["y_max"] + pad)
    return rx0, ry0, rx1, ry1


def redact_image_bytes(
    img_bytes: bytes,
    ocr_boxes: list[dict[str, Any]],
    entities: list[dict[str, Any]],
) -> bytes:
    """Görsel üzerindeki kişisel verileri siyah dikdörtgenle kalıcı olarak karartır."""
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    draw = ImageDraw.Draw(img)

    for ent in entities:
        for box in ocr_boxes:
            if max(ent["start"], box["start"]) < min(ent["end"], box["end"]):
                rx0, ry0, rx1, ry1 = compute_sub_rect(box, ent, pad=2.0)
                draw.rectangle([rx0, ry0, rx1, ry1], fill=(0, 0, 0))

    out = io.BytesIO()
    img.save(out, format="PNG")
    out.seek(0)
    return out.getvalue()


def _scrub_pdf_metadata(doc: fitz.Document):
    """PDF içindeki yazar/başlık/yazılım üst verilerini (KVKK sızıntısı riskine karşı) temizler."""
    doc.set_metadata(
        {
            "title": "",
            "author": "",
            "subject": "",
            "keywords": "",
            "creator": "",
            "producer": "",
            "creationDate": "",
            "modDate": "",
        }
    )
    try:
        doc.del_xml_metadata()
    except Exception:
        pass


def _find_word_sequence_rects(page: fitz.Page, value: str) -> list[fitz.Rect]:
    """Satır sonuna bölünmüş çok kelimeli ifadeleri kelime koordinatları üzerinden bulur."""
    tokens = [re.sub(r"^\W+|\W+$", "", tr_lower(t)) for t in value.split()]
    tokens = [t for t in tokens if t]
    if not tokens:
        return []

    words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, word_no)
    norm_words = [re.sub(r"^\W+|\W+$", "", tr_lower(w[4])) for w in words]

    rects: list[fitz.Rect] = []
    n_tok = len(tokens)
    for i in range(len(norm_words) - n_tok + 1):
        if all(
            norm_words[i + j] == tokens[j] or (len(tokens[j]) >= 3 and tokens[j] in norm_words[i + j])
            for j in range(n_tok)
        ):
            for j in range(n_tok):
                x0, y0, x1, y1 = words[i + j][:4]
                rects.append(fitz.Rect(x0, y0, x1, y1))
    return rects


def redact_digital_pdf_bytes(
    pdf_bytes: bytes,
    entities: list[dict[str, Any]],
    scrub_metadata: bool = True,
) -> bytes:
    """Dijital PDF'lerde metin katmanını kalıcı siler, satır sonu taşmalarını yakalar ve üst veriyi temizler."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    unique_values = sorted(
        {ent["value"].strip() for ent in entities if ent["value"].strip()},
        key=len,
        reverse=True,
    )

    search_flags = getattr(fitz, "TEXT_DEHYPHENATE", 0)
    for page in doc:
        for val in unique_values:
            areas = page.search_for(val, flags=search_flags)
            if not areas:
                areas = _find_word_sequence_rects(page, val)
            for rect in areas:
                page.add_redact_annot(rect, fill=(0, 0, 0))
        page.apply_redactions()

    if scrub_metadata:
        _scrub_pdf_metadata(doc)

    out_bytes = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return out_bytes


def redact_scanned_pdf_bytes(
    pdf_bytes: bytes,
    ocr_boxes: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    scrub_metadata: bool = True,
) -> bytes:
    """Taranmış PDF'leri OCR koordinatlarıyla kalıcı olarak karartır ve üst veriyi temizler."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")

    for ent in entities:
        for box in ocr_boxes:
            if max(ent["start"], box["start"]) < min(ent["end"], box["end"]):
                page = doc[box["page"]]
                sx = page.rect.width / box["img_w"]
                sy = page.rect.height / box["img_h"]
                rx0, ry0, rx1, ry1 = compute_sub_rect(box, ent, pad=2.0)
                rect = fitz.Rect(rx0 * sx, ry0 * sy, rx1 * sx, ry1 * sy)
                page.add_redact_annot(rect, fill=(0, 0, 0))

    for page in doc:
        page.apply_redactions()

    if scrub_metadata:
        _scrub_pdf_metadata(doc)

    out_bytes = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return out_bytes


def render_pdf_first_page_png(pdf_bytes: bytes, dpi: int = 140) -> bytes:
    """PDF'in ilk sayfasını önizleme için PNG baytlarına çevirir."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    png_bytes = doc[0].get_pixmap(dpi=dpi).tobytes("png")
    doc.close()
    return png_bytes
