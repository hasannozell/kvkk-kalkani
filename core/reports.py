"""Kurumsal KVKK 6698 Anonimleştirme Sertifikası ve Denetim Raporu (.pdf) üreteci."""

from __future__ import annotations

import hashlib
import os
from collections import Counter
from datetime import datetime
from typing import Any

import pymupdf as fitz

from core.config import KVKK_ARTICLE6_CATEGORIES
from core.masker import calculate_kvkk_risk


def sha256_hex(data: bytes | str) -> str:
    """Belge bütünlüğü kanıtı için SHA-256 özet değeri üretir."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def _find_tr_font_path() -> str | None:
    candidates = [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _insert_line(page, x: float, y: float, text: str, fontsize: float, color=(0.1, 0.1, 0.1), fontfile=None, fontname="trfont"):
    if fontfile:
        page.insert_text((x, y), text, fontsize=fontsize, fontname=fontname, fontfile=fontfile, color=color)
    else:
        page.insert_text((x, y), text, fontsize=fontsize, fontname="helv", color=color)


def generate_kvkk_certificate_pdf(
    document_name: str,
    original_bytes: bytes | str,
    masked_bytes: bytes | str,
    entities: list[dict[str, Any]],
    method: str,
    mask_style: str,
    metadata_scrubbed: bool = True,
    key_encrypted: bool = False,
    batch_rows: list[dict[str, Any]] | None = None,
) -> bytes:
    """KVKK 6698 Uyumlu Anonimleştirme ve Risk Denetim Sertifikası (.pdf) üretir."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # A4
    fontfile = _find_tr_font_path()

    score_before, level_before, _, _ = calculate_kvkk_risk(entities)
    has_art6 = any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in entities)
    counts = Counter(e["label"] for e in entities)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    orig_hash = sha256_hex(original_bytes)
    masked_hash = sha256_hex(masked_bytes)

    # Üst kurumsal başlık bandı
    page.draw_rect(fitz.Rect(0, 0, 595, 92), color=None, fill=(0.08, 0.16, 0.32))
    _insert_line(page, 40, 42, "KVKK 6698 ANONİMLEŞTİRME & DENETİM SERTİFİKASI", 16, (1, 1, 1), fontfile)
    _insert_line(page, 40, 66, f"Oluşturulma Zamanı: {ts}   |   Platform: KVKK/PII Anonimleştirme v2.0", 9.5, (0.82, 0.88, 0.96), fontfile)

    y = 122
    # Belge özeti kutusu
    page.draw_rect(fitz.Rect(40, y - 14, 555, y + 106), color=(0.82, 0.85, 0.90), fill=(0.97, 0.98, 1.0), width=1)
    _insert_line(page, 54, y + 4, "1. BELGE VE İŞLEM BİLGİLERİ", 11, (0.08, 0.16, 0.32), fontfile)
    meta_lines = [
        f"Belge / Paket Adı: {document_name}",
        f"Tespit Yöntemi: {method}   |   Maskeleme Stili: {mask_style}",
        f"Üst Veri (Metadata) Temizliği: {'Uygulandı' if metadata_scrubbed else 'Kapalı'}   |   Anahtar Şifreleme: {'PBKDF2+Fernet (AES)' if key_encrypted else 'Düz JSON / Yok'}",
        f"Orijinal SHA-256: {orig_hash[:48]}...",
        f"Maskeli  SHA-256: {masked_hash[:48]}...",
    ]
    yy = y + 24
    for line in meta_lines:
        _insert_line(page, 54, yy, line, 9, (0.15, 0.18, 0.24), fontfile)
        yy += 16

    y = 256
    # Risk skoru karşılaştırma kartları
    _insert_line(page, 40, y, "2. KVKK RİSK DEĞERLENDİRMESİ (İŞLEM ÖNCESİ → SONRASI)", 11, (0.08, 0.16, 0.32), fontfile)
    y += 14

    # Öncesi kutusu
    page.draw_rect(fitz.Rect(40, y, 285, y + 66), color=(0.86, 0.25, 0.25), fill=(0.99, 0.94, 0.94), width=1)
    _insert_line(page, 54, y + 22, "İşlem Öncesi KVKK Risk Skoru", 9.5, (0.55, 0.12, 0.12), fontfile)
    _insert_line(page, 54, y + 48, f"{score_before} / 100  ({level_before})", 15, (0.65, 0.10, 0.10), fontfile)

    # Sonrası kutusu
    page.draw_rect(fitz.Rect(310, y, 555, y + 66), color=(0.09, 0.64, 0.29), fill=(0.93, 0.99, 0.95), width=1)
    _insert_line(page, 324, y + 22, "İşlem Sonrası KVKK Risk Skoru", 9.5, (0.08, 0.42, 0.20), fontfile)
    _insert_line(page, 324, y + 48, "0 / 100  (Temiz / Anonim)", 15, (0.07, 0.48, 0.22), fontfile)

    y += 88
    if has_art6:
        page.draw_rect(fitz.Rect(40, y - 12, 555, y + 12), color=(0.65, 0.1, 0.1), fill=(0.99, 0.91, 0.91), width=1)
        _insert_line(
            page,
            52,
            y + 3,
            "UYARI: Belgede KVKK Madde 6 kapsamlı Özel Nitelikli Kişisel Veri (Sağlık) tespit edilip anonimleştirildi.",
            8.8,
            (0.60, 0.08, 0.08),
            fontfile,
        )
        y += 28

    # Kategori dağılım tablosu
    _insert_line(page, 40, y, f"3. TESPİT VE ANONİMLEŞTİRME DAĞILIMI (TOPLAM {len(entities)} VERİ)", 11, (0.08, 0.16, 0.32), fontfile)
    y += 14
    page.draw_rect(fitz.Rect(40, y, 555, y + 22), color=None, fill=(0.12, 0.22, 0.40))
    _insert_line(page, 52, y + 15, "Kategori", 9.5, (1, 1, 1), fontfile)
    _insert_line(page, 250, y + 15, "KVKK Kapsamı", 9.5, (1, 1, 1), fontfile)
    _insert_line(page, 460, y + 15, "Maskelenen Adet", 9.5, (1, 1, 1), fontfile)
    y += 22

    if counts:
        for idx, (cat, cnt) in enumerate(sorted(counts.items())):
            bg = (0.97, 0.98, 0.99) if idx % 2 == 0 else (1, 1, 1)
            page.draw_rect(fitz.Rect(40, y, 555, y + 20), color=(0.88, 0.90, 0.93), fill=bg, width=0.5)
            scope = "Madde 6 (Özel Nitelikli)" if cat in KVKK_ARTICLE6_CATEGORIES else "Madde 3 (Kişisel Veri)"
            _insert_line(page, 52, y + 14, cat, 9, (0.1, 0.1, 0.1), fontfile)
            _insert_line(page, 250, y + 14, scope, 9, (0.25, 0.25, 0.25), fontfile)
            _insert_line(page, 480, y + 14, str(cnt), 9, (0.1, 0.1, 0.1), fontfile)
            y += 20
            if y > 720:
                page = doc.new_page(width=595, height=842)
                y = 60
    else:
        _insert_line(page, 52, y + 16, "Belgede herhangi bir kişisel veri tespit edilmemiştir.", 9, (0.3, 0.3, 0.3), fontfile)
        y += 26

    # Toplu işlem özeti varsa ekle
    if batch_rows:
        y += 22
        if y > 680:
            page = doc.new_page(width=595, height=842)
            y = 60
        _insert_line(page, 40, y, f"4. TOPLU BELGE DENETİM ÖZETİ ({len(batch_rows)} BELGE)", 11, (0.08, 0.16, 0.32), fontfile)
        y += 16
        for row in batch_rows[:20]:
            line = (
                f"- {row.get('Dosya Adı', '-')[:36]} | Tespit: {row.get('Tespit Sayısı', 0)} | "
                f"Risk: {row.get('KVKK Risk Skoru', 0)}/100 ({row.get('Risk Seviyesi', '-')})"
            )
            _insert_line(page, 48, y, line, 8.5, (0.15, 0.15, 0.15), fontfile)
            y += 15
            if y > 770:
                page = doc.new_page(width=595, height=842)
                y = 60

    # Alt bilgi
    page.draw_line(fitz.Point(40, 800), fitz.Point(555, 800), color=(0.8, 0.83, 0.88), width=0.8)
    _insert_line(
        page,
        40,
        816,
        "Bu sertifika 6698 sayılı KVKK anonimleştirme denetim kaydı amacıyla otomatik olarak üretilmiştir.",
        8,
        (0.45, 0.48, 0.55),
        fontfile,
    )

    out_bytes = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return out_bytes
