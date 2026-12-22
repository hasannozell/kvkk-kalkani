"""Rapor için sistem mimarisi şeması (fig0) ve gerçek çalışma çıktılarından kanıt görselleri (fig6) üretir."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.abspath("."))

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
import pymupdf as fitz
from PIL import Image

from core.audio import (
    compute_waveform_envelope,
    generate_demo_call_wav,
    get_wav_duration_sec,
    map_entities_to_time_intervals,
    transcribe_audio_with_timestamps,
)
from core.detector import predict_regex
from core.reports import generate_kvkk_certificate_pdf
from core.vision import detect_qr_codes_in_image, redact_multimodal_image_bytes

OUT_DIR = "report_assets"
os.makedirs(OUT_DIR, exist_ok=True)


def make_architecture_diagram():
    fig, ax = plt.subplots(figsize=(11.8, 4.3))
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 4.5)
    ax.axis("off")

    def box(x, y, w, h, title, body, edge="#4F46E5", fill="#EEF2FF", title_color="#1E1B4B"):
        rect = patches.FancyBboxPatch(
            (x, y), w, h,
            boxstyle="round,pad=0.08,rounding_size=0.14",
            linewidth=1.5, edgecolor=edge, facecolor=fill
        )
        ax.add_patch(rect)
        ax.text(x + w / 2, y + h - 0.28, title, ha="center", va="top", fontsize=9.2, fontweight="bold", color=title_color)
        ax.text(x + w / 2, y + h / 2 - 0.14, body, ha="center", va="center", fontsize=7.6, color="#334155", linespacing=1.35)

    def arrow(x1, y1, x2, y2):
        ax.annotate(
            "", xy=(x2, y2), xytext=(x1, y1),
            arrowprops=dict(arrowstyle="-|>,head_length=0.6,head_width=0.35", lw=1.6, color="#475569")
        )

    ax.text(6.0, 4.25, "KVKK Kalkanı — Modüler Hibrit Kişisel Veri Tespit ve Anonimleştirme Mimarisi",
            ha="center", va="center", fontsize=11.5, fontweight="bold", color="#0F172A")

    # 1. Girdi Katmanı
    box(0.25, 0.75, 2.15, 2.95, "1. Çoklu Ortam Girdisi",
        "• Düz Metin (.txt)\n• Word (.docx: Paragraf,\n  Tablo, Üst/Altbilgi)\n• Dijital & Taranmış PDF\n• Görsel (PNG/JPG + OCR)\n• Excel / CSV Tablolar\n• Ses Kaydı (.wav)",
        edge="#0284C7", fill="#F0F9FF", title_color="#0C4A6E")

    # 2. Tespit Motoru
    box(2.90, 2.25, 2.75, 1.45, "2A. Kural & Doğrulama Motoru",
        "Regex + Matematiksel Doğrulama:\nT.C. Kimlik, VKN, IBAN MOD-97,\nLuhn Kredi Kartı, Plaka, IPv4/MAC,\nKVKK Md.6 Sağlık & Kan Grubu",
        edge="#4F46E5", fill="#EEF2FF", title_color="#312E81")

    box(2.90, 0.75, 2.75, 1.25, "2B. Yapay Zeka (NER) Motoru",
        "Örtüşmeli Parçalama (Chunking):\nGLiNER Zero-Shot / Fine-Tuned TR\nveya Türkçe BERT NER (PER/LOC)",
        edge="#7C3AED", fill="#F5F3FF", title_color="#4C1D95")

    # 3. Birleştirme & İnsan Onayı
    box(6.15, 0.75, 2.35, 2.95, "3. Hibrit Birleştirme &\nİnsan Onayı (HITL)",
        "• Regex öncelikli span\n  birleştirme (0 çakışma)\n• Kara & Beyaz Liste\n• FP Reddi + Manuel FN\n• Aktif Öğrenme Günlüğü\n  (feedback_log.jsonl)\n• KVKK Risk Skoru (0–100)",
        edge="#D97706", fill="#FFFBEB", title_color="#78350F")

    # 4. Çıktı & Güvenlik
    box(9.00, 0.75, 2.75, 2.95, "4. Güvenli Çıktı & Yönetişim",
        "• 5 Maskeleme Stili (Kısmi,\n  [PERSON_1], Sahte, ***)\n• Format Korumalı DOCX & PDF\n• Yüz/QR Blur & Ses Bip Sansürü\n• Tablo k-Anonimlik & Genelleştirme\n• PBKDF2+Fernet Şifreli Anahtar\n• KVKK PDF Sertifika & SQLite RBAC",
        edge="#059669", fill="#ECFDF5", title_color="#064E3B")

    arrow(2.48, 2.95, 2.82, 2.95)
    arrow(2.48, 1.38, 2.82, 1.38)
    arrow(5.73, 2.95, 6.07, 2.60)
    arrow(5.73, 1.38, 6.07, 1.75)
    arrow(8.58, 2.22, 8.92, 2.22)

    # Alt servis şeridi
    strip = patches.FancyBboxPatch(
        (0.25, 0.08), 11.50, 0.44,
        boxstyle="round,pad=0.04,rounding_size=0.08",
        linewidth=1.0, edgecolor="#94A3B8", facecolor="#F8FAFC"
    )
    ax.add_patch(strip)
    ax.text(6.0, 0.30,
            "Erişim Kanalları:   Streamlit Web Platformu (9 Sayfa)   |   FastAPI REST API (11 Uç Nokta)   |   Chrome Eklentisi (MV3)   |   CLI & Watchfolder   |   Docker Compose",
            ha="center", va="center", fontsize=8.0, fontweight="bold", color="#1E293B")

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "fig0_architecture.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def make_multimodal_evidence():
    # 1. Gerçek QR kod üret + core/vision.py ile bulanıklaştır
    encoder = cv2.QRCodeEncoder_create()
    qr_mat = encoder.encode("TC:10000000146|IBAN:TR330006100519786457841326")
    qr_big = cv2.resize(qr_mat, (220, 220), interpolation=cv2.INTER_NEAREST)
    canvas = np.full((300, 300, 3), 255, dtype=np.uint8)
    canvas[40:260, 40:260] = cv2.cvtColor(qr_big, cv2.COLOR_GRAY2BGR)
    _, enc = cv2.imencode(".png", canvas)
    orig_qr_bytes = enc.tobytes()

    qrs_before = detect_qr_codes_in_image(orig_qr_bytes)
    redacted_qr_bytes, _ = redact_multimodal_image_bytes(
        orig_qr_bytes, ocr_boxes=[], entities=[], redact_faces=False, redact_qr=True, visual_style="blur"
    )
    qrs_after = detect_qr_codes_in_image(redacted_qr_bytes)

    orig_qr_rgb = cv2.cvtColor(cv2.imdecode(np.frombuffer(orig_qr_bytes, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    red_qr_rgb = cv2.cvtColor(cv2.imdecode(np.frombuffer(redacted_qr_bytes, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)

    # 2. Gerçek Ses Kaydı PII dalga formu
    wav_bytes, transcript, _ = generate_demo_call_wav()
    dur = get_wav_duration_sec(wav_bytes)
    txt, segs, _ = transcribe_audio_with_timestamps(wav_bytes, fallback_transcript=transcript)
    ents_aud = predict_regex(txt)
    intervals = map_entities_to_time_intervals(ents_aud, segs, duration_sec=dur)
    env = compute_waveform_envelope(wav_bytes, intervals=intervals, bins=130)

    # 3. Gerçek KVKK 6698 PDF Sertifikası görseli
    sample_txt = (
        "Müşterimiz Ahmet Yılmaz (TC: 10000000146, VKN: 1234567890), 0532 555 44 33, "
        "ahmet.yilmaz@ornek.com, TR33 0006 1005 1978 6457 8413 26, Plaka: 34 ABC 1234, A Rh+, Tip 2 diyabet."
    )
    ents_cert = predict_regex(sample_txt)
    cert_bytes = generate_kvkk_certificate_pdf(
        document_name="ornek_musteri_sozlesmesi.docx",
        original_bytes=sample_txt,
        masked_bytes="A**** Y***** (TC: 1000*****46) ...",
        entities=ents_cert,
        method="Hibrit (Regex + GLiNER)",
        mask_style="Kısmi Maskeleme (A**** Y*****)",
        metadata_scrubbed=True,
        key_encrypted=True,
    )
    cert_doc = fitz.open(stream=cert_bytes, filetype="pdf")
    cert_pix = cert_doc[0].get_pixmap(dpi=150)
    cert_img = Image.frombytes("RGB", [cert_pix.width, cert_pix.height], cert_pix.samples)
    cert_doc.close()

    # Birleşik 3-panelli gerçek çalışma kanıtı figürü
    fig = plt.figure(figsize=(11.8, 4.6))
    gs = fig.add_gridspec(2, 3, width_ratios=[1.0, 1.45, 1.15], hspace=0.42, wspace=0.35)

    # Sol üst: Orijinal QR
    ax_q1 = fig.add_subplot(gs[0, 0])
    ax_q1.imshow(orig_qr_rgb)
    ax_q1.set_title(f"A1. Orijinal QR (Okundu: {len(qrs_before)})", fontsize=8.8, fontweight="bold", color="#0F172A")
    ax_q1.axis("off")

    # Sol alt: Bulanıklaştırılmış QR
    ax_q2 = fig.add_subplot(gs[1, 0])
    ax_q2.imshow(red_qr_rgb)
    ax_q2.set_title(f"A2. Sansürlü QR (Okunan: {len(qrs_after)})", fontsize=8.8, fontweight="bold", color="#059669")
    ax_q2.axis("off")

    # Orta (tüm yükseklik): Ses Dalga Formu (Audio PII)
    ax_w = fig.add_subplot(gs[:, 1])
    xs = [r["Saniye"] for r in env]
    ys = [r["Genlik"] for r in env]
    cs = ["#EF4444" if r["Durum"] == "Sansürlenen PII" else "#4F46E5" for r in env]
    ax_w.bar(xs, ys, width=0.08, color=cs)
    ax_w.set_title("B. Ses Kaydı — Bip Sansürlenen PII Saniyeleri", fontsize=8.8, fontweight="bold", color="#0F172A")
    ax_w.set_xlabel("Zaman (saniye)", fontsize=8.5)
    ax_w.set_ylabel("Genlik", fontsize=8.5)
    ax_w.grid(axis="y", ls="--", alpha=0.6)
    ax_w.spines["top"].set_visible(False)
    ax_w.spines["right"].set_visible(False)
    # Lejant
    p_norm = patches.Patch(color="#4F46E5", label="Normal Konuşma")
    p_pii = patches.Patch(color="#EF4444", label=f"Sansürlenen PII ({len(intervals)} aralık)")
    ax_w.legend(handles=[p_norm, p_pii], fontsize=8, frameon=True, facecolor="#FFF", loc="upper right")

    # Sağ (tüm yükseklik): Gerçek KVKK PDF Sertifikası
    ax_c = fig.add_subplot(gs[:, 2])
    ax_c.imshow(cert_img)
    ax_c.set_title("C. Otomatik KVKK 6698 PDF Sertifikası", fontsize=9.0, fontweight="bold", color="#0F172A")
    ax_c.axis("off")
    for sp in ax_c.spines.values():
        sp.set_visible(True)
        sp.set_edgecolor("#CBD5E1")

    plt.savefig(os.path.join(OUT_DIR, "fig6_multimodal_evidence.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    make_architecture_diagram()
    make_multimodal_evidence()
    print("Mimari şema ve çoklu ortam kanıt görselleri üretildi.")
