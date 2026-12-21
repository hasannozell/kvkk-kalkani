"""DOCX tablo/üstbilgi/format koruma ve PDF metadata temizleme testleri."""

import io

import pymupdf as fitz
from docx import Document

from core.detector import predict_regex
from core.documents import (
    extract_docx_text,
    mask_docx_preserving_format,
    redact_digital_pdf_bytes,
)


def _build_sample_docx_bytes() -> bytes:
    doc = Document()
    doc.core_properties.author = "Gizli Yazar"
    doc.core_properties.title = "Gizli Sözleşme"

    # Üstbilgi
    doc.sections[0].header.paragraphs[0].text = "İletişim: header@sirket.com"

    # Kalın yazı tipi içeren gövde paragrafı
    p = doc.add_paragraph()
    r1 = p.add_run("Müşteri TC: ")
    r1.bold = True
    r2 = p.add_run("10000000146")
    r2.italic = True

    # Tablo içinde kişisel veri
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Alan"
    table.cell(0, 1).text = "Değer"
    table.cell(1, 0).text = "E-posta"
    table.cell(1, 1).text = "tablo.kisi@ornek.com"

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_docx_extracts_paragraphs_tables_and_headers():
    raw_bytes = _build_sample_docx_bytes()
    text = extract_docx_text(raw_bytes)
    assert "10000000146" in text
    assert "tablo.kisi@ornek.com" in text
    assert "header@sirket.com" in text


def test_docx_masking_preserves_tables_formatting_and_scrubs_metadata():
    raw_bytes = _build_sample_docx_bytes()
    masked_bytes, key_map = mask_docx_preserving_format(
        raw_bytes,
        detect_fn=lambda t: predict_regex(t, strict_tc=True, strict_iban=True),
        style="Geri Çözülebilir ([PERSON_1])",
        scrub_metadata=True,
    )

    masked_doc = Document(io.BytesIO(masked_bytes))
    assert masked_doc.core_properties.author == ""
    assert masked_doc.core_properties.title == ""

    # Tablo yapısı korunmalı ve içeriği maskelenmeli
    assert len(masked_doc.tables) == 1
    assert "tablo.kisi@ornek.com" not in masked_doc.tables[0].cell(1, 1).text
    assert "[EMAIL_" in masked_doc.tables[0].cell(1, 1).text

    # Üstbilgi maskelenmeli
    assert "header@sirket.com" not in masked_doc.sections[0].header.paragraphs[0].text

    # Gövde paragrafında run biçimi korunmalı
    body_p = masked_doc.paragraphs[0]
    assert body_p.runs[0].bold is True
    assert "10000000146" not in body_p.text
    assert "[ID_1]" in body_p.text
    assert "10000000146" in key_map.values()


def test_pdf_redaction_removes_text_and_scrubs_metadata():
    doc = fitz.open()
    doc.set_metadata({"author": "Ahmet Yılmaz", "title": "Gizli Müşteri Kaydı"})
    page = doc.new_page()
    page.insert_text((72, 72), "TC Kimlik: 10000000146 Mail: gizli@ornek.com")
    raw_pdf = doc.tobytes()
    doc.close()

    ents = predict_regex("TC Kimlik: 10000000146 Mail: gizli@ornek.com")
    redacted_pdf = redact_digital_pdf_bytes(raw_pdf, ents, scrub_metadata=True)

    check = fitz.open(stream=redacted_pdf, filetype="pdf")
    extracted = check[0].get_text()
    meta = check.metadata
    check.close()

    assert "10000000146" not in extracted
    assert "gizli@ornek.com" not in extracted
    assert (meta.get("author") or "") == ""
    assert (meta.get("title") or "") == ""
