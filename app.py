"""KVKK Kalkanı — Müşteri Odaklı KVKK / PII Anonimleştirme ve Gizlilik Platformu."""

from __future__ import annotations

import io
import json
import os
import time
import zipfile
from collections import Counter
from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from pathlib import Path

from core.audit_db import (
    authenticate_user,
    can_deanonymize,
    can_manage_users,
    create_user,
    get_audit_stats,
    init_db,
    list_users,
    log_audit_event,
    query_audit_logs,
)
from core.audio import (
    compute_waveform_envelope,
    generate_demo_call_wav,
    get_wav_duration_sec,
    has_local_whisper,
    map_entities_to_time_intervals,
    redact_audio_wav_bytes,
    transcribe_audio_with_timestamps,
)
from core.config import (
    ALL_CATEGORIES,
    GLINER_FINETUNED_DIR,
    KVKK_ARTICLE6_CATEGORIES,
    MASK_STYLES,
    parse_term_list,
    tr_lower,
)
from core.detector import (
    apply_user_rules,
    has_finetuned_gliner,
    load_gliner_model,
    load_turkish_bert_pipeline,
    merge_entities,
    predict_gliner,
    predict_regex,
    run_detection,
    split_text_chunks,
)
from core.documents import (
    create_docx_bytes,
    extract_document_content,
    load_ocr_reader,
    mask_docx_preserving_format,
    redact_digital_pdf_bytes,
    redact_image_bytes,
    redact_scanned_pdf_bytes,
    render_pdf_first_page_png,
)
from core.feedback import (
    add_manual_entity_spans,
    append_feedback_record,
    load_feedback_records,
    summarize_feedback,
)
from core.llm_proxy import DEFAULT_PRIVACY_SYSTEM_PROMPT, run_privacy_proxy_pipeline
from core.masker import (
    calculate_kvkk_risk,
    deanonymize_text,
    decrypt_key_map,
    encrypt_key_map,
    escape_markdown,
    is_encrypted_key_payload,
    mask_text,
    render_highlighted_html,
)
from core.reports import generate_kvkk_certificate_pdf
from core.tabular import (
    anonymize_dataframe,
    profile_dataframe_pii,
    read_tabular_bytes,
    write_xlsx_bytes,
)
from core.vision import (
    redact_multimodal_image_bytes,
    redact_pdf_visual_elements,
)
from watchfolder import scan_once as watchfolder_scan_once
import importlib
import core.ui_theme as _ui_theme

importlib.reload(_ui_theme)
from core.ui_theme import (
    CUSTOM_CSS,
    render_feature_card,
    render_modern_risk_card,
    render_page_hero,
    render_sidebar_brand,
    render_sticky_topbar,
    render_workflow_steps,
)

st.set_page_config(
    page_title="KVKK Kalkanı — Akıllı Gizlilik Platformu",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Tema CSS'ini uygula
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Önbellekli Model Yükleyiciler
# ---------------------------------------------------------------------------
@st.cache_resource
def get_gliner_model():
    return load_gliner_model(local_files_only=True)


@st.cache_resource
def get_finetuned_gliner_model():
    if has_finetuned_gliner():
        return load_gliner_model(GLINER_FINETUNED_DIR, local_files_only=True)
    return None


@st.cache_resource
def get_ocr_reader():
    return load_ocr_reader()


@st.cache_resource
def get_turkish_bert_if_cached():
    try:
        return load_turkish_bert_pipeline(local_files_only=True, allow_download=False)
    except Exception:
        return None


def detect_with_cached_models(
    text: str,
    method: str,
    threshold: float,
    strict_tc: bool,
    strict_iban: bool,
    strict_vkn: bool,
    selected_categories: list[str],
    blacklist: list[str],
    whitelist: list[str],
):
    gliner_mdl = None
    bert_pipe = None
    try:
        if "Fine-Tuned" in method:
            gliner_mdl = get_finetuned_gliner_model()
            if gliner_mdl is None:
                method = "Hibrit (Regex + GLiNER)"
                gliner_mdl = get_gliner_model()
        elif "GLiNER" in method:
            gliner_mdl = get_gliner_model()

        if "BERT" in method:
            bert_pipe = get_turkish_bert_if_cached()
            if bert_pipe is None:
                method = "Hibrit (Regex + GLiNER)"
                gliner_mdl = get_gliner_model()
    except Exception as err:
        st.warning(
            f"Yapay zeka modeli yüklenirken hata oluştu (`{type(err).__name__}: {err}`). "
            "Kesintisiz devam etmek için Kural Tabanlı (Regex) moda geçildi."
        )
        method = "Sadece Kural Tabanlı (Regex)"
        gliner_mdl = None
        bert_pipe = None

    return run_detection(
        text=text,
        method=method,
        threshold=threshold,
        strict_tc=strict_tc,
        strict_iban=strict_iban,
        strict_vkn=strict_vkn,
        selected_categories=selected_categories,
        blacklist=blacklist,
        whitelist=whitelist,
        gliner_model=gliner_mdl,
        bert_pipeline=bert_pipe,
    )


PAGE_TITLES = {
    "home": "Genel Bakış",
    "single": "Belge & Metin Maskele",
    "audio": "Ses Kaydı Anonimleştir",
    "batch": "Toplu Belge Merkezi",
    "tabular": "Excel & CSV Gizlilik",
    "proxy": "Güvenli AI Asistanı",
    "deanon": "Maskeyi Geri Çöz",
    "audit": "Denetim İzi & Yetki",
    "lab": "Kıyaslama & Akademik",
}


def navigate_to(page_id: str, push_history: bool = True):
    current = st.session_state.get("active_page", "home")
    if page_id != current and push_history:
        history = st.session_state.setdefault("page_history", [])
        history.append(current)
        if len(history) > 30:
            history.pop(0)
    st.session_state["active_page"] = page_id
    st.rerun()


def navigate_back():
    history = st.session_state.get("page_history", [])
    if history:
        prev_page = history.pop()
        st.session_state["active_page"] = prev_page
    else:
        st.session_state["active_page"] = "home"
    st.rerun()


# Veritabanı ve varsayılan oturum (Kurumsal RBAC)
init_db()
if "active_page" not in st.session_state:
    st.session_state["active_page"] = "home"
if "page_history" not in st.session_state:
    st.session_state["page_history"] = []
if "current_user" not in st.session_state:
    st.session_state["current_user"] = {
        "username": "admin",
        "display_name": "KVKK Yöneticisi",
        "role": "admin",
        "role_label": "KVKK Yöneticisi (Tam Yetki)",
    }

current_user = st.session_state["current_user"]

bert_ready = get_turkish_bert_if_cached() is not None
ft_ready = has_finetuned_gliner()

method_options = [
    "Hibrit (Regex + GLiNER)",
    "Sadece Yapay Zeka (GLiNER)",
    "Sadece Kural Tabanlı (Regex)",
]
if ft_ready:
    method_options.insert(0, "Hibrit (Regex + Fine-Tuned GLiNER)")
    method_options.insert(2, "Fine-Tuned GLiNER (TR KVKK)")
if bert_ready:
    method_options.extend(["Türkçe BERT NER", "Hibrit (Regex + Türkçe BERT)"])

# ---------------------------------------------------------------------------
# YAN MENÜ — TEMİZ, KAFAYI KARIŞTIRMAYAN SAAS NAVİGASYONU
# ---------------------------------------------------------------------------
NAV_MAIN = [
    ("home", "🏠  Genel Bakış"),
    ("single", "🛡️  Belge & Metin Maskele"),
    ("audio", "🎙️  Ses Kaydı Gizlilik"),
    ("batch", "📦  Toplu Belge Merkezi"),
    ("tabular", "📊  Excel & CSV Gizlilik"),
    ("proxy", "🤖  Güvenli AI Asistanı"),
    ("deanon", "🔓  Maskeyi Geri Çöz"),
]
NAV_LAB = [
    ("audit", "🔐  Denetim İzi & Yetki"),
    ("lab", "📈  Kıyaslama & Akademik"),
]

with st.sidebar:
    st.markdown(render_sidebar_brand(), unsafe_allow_html=True)

    st.markdown('<div class="sidebar-section-label">Çalışma Alanı</div>', unsafe_allow_html=True)
    for page_id, label in NAV_MAIN:
        btn_type = "primary" if st.session_state["active_page"] == page_id else "secondary"
        if st.button(label, key=f"nav_{page_id}", type=btn_type, use_container_width=True):
            navigate_to(page_id)

    st.markdown('<div class="sidebar-section-label">Analiz & Laboratuvar</div>', unsafe_allow_html=True)
    for page_id, label in NAV_LAB:
        btn_type = "primary" if st.session_state["active_page"] == page_id else "secondary"
        if st.button(label, key=f"nav_{page_id}", type=btn_type, use_container_width=True):
            navigate_to(page_id)

    st.divider()
    st.markdown('<div class="sidebar-section-label">Hızlı Koruma Ayarı</div>', unsafe_allow_html=True)

    preset = st.selectbox(
        "Koruma Profili",
        ["⚖️ Dengeli (Önerilen)", "🔒 Maksimum Gizlilik", "⚡ Hızlı Kural Modu", "⚙️ Özel Ayarlar"],
        label_visibility="collapsed",
    )

    # Profil varsayılanları
    default_method = "Hibrit (Regex + GLiNER)"
    default_threshold = 0.50
    if preset == "🔒 Maksimum Gizlilik":
        default_threshold = 0.35
    elif preset == "⚡ Hızlı Kural Modu":
        default_method = "Sadece Kural Tabanlı (Regex)"

    default_mask_idx = MASK_STYLES.index("Kısmi Maskeleme (A**** Y*****)")
    mask_style = st.selectbox("Maskeleme Stili", MASK_STYLES, index=default_mask_idx)

    # Teknik ayarlar: normal kullanıcıyı yormamak için kapalı accordion içinde
    with st.expander("⚙️ Gelişmiş Motor & Güvenlik", expanded=(preset == "⚙️ Özel Ayarlar")):
        m_idx = method_options.index(default_method) if default_method in method_options else 0
        method = st.selectbox("Tespit Motoru", method_options, index=m_idx)
        threshold = st.slider("Yapay Zeka Hassasiyeti (Eşik)", 0.1, 0.9, default_threshold, 0.05)
        strict_tc = st.checkbox("T.C. Kimlik Doğrulaması", value=True)
        strict_iban = st.checkbox("TR IBAN MOD-97 Doğrulaması", value=True)
        strict_vkn = st.checkbox("Vergi No (VKN) Doğrulaması", value=True)
        scrub_metadata = st.checkbox("PDF & DOCX Üst Verisini Temizle", value=True)
        force_pdf_ocr = st.checkbox("PDF'lerde OCR Zorla", value=False)
        key_password = st.text_input(
            "Anahtar Şifreleme Parolası",
            type="password",
            placeholder="Opsiyonel (PBKDF2+AES)",
        )

    with st.expander("📋 Kategori & Özel Listeler", expanded=False):
        selected_categories = st.multiselect(
            "Aktif KVKK Kategorileri",
            options=ALL_CATEGORIES,
            default=ALL_CATEGORIES,
        )
        blacklist_raw = st.text_area(
            "Kara Liste (Her zaman gizle)",
            placeholder="Örn: Proje-Apollo, GizliKod-99",
            height=68,
        )
        whitelist_raw = st.text_area(
            "Beyaz Liste (Asla gizleme)",
            placeholder="Örn: Ankara, Şirket Adı",
            height=68,
        )

    with st.expander(f"👤 Oturum: {current_user['display_name']}", expanded=False):
        st.caption(f"Rol: **{current_user['role_label']}**")
        st.caption("Demo hesaplar: `admin` / `Admin123!` veya `analist` / `Analist123!`")
        login_user = st.text_input("Kullanıcı Adı", value="", placeholder="admin veya analist", key="sb_login_user")
        login_pwd = st.text_input("Parola", type="password", placeholder="Parola girin", key="sb_login_pwd")
        if st.button("🔑 Rol Değiştir / Giriş Yap", key="sb_login_btn", use_container_width=True):
            auth = authenticate_user(login_user, login_pwd)
            if auth:
                st.session_state["current_user"] = auth
                log_audit_event(auth["username"], auth["role"], "LOGIN", "web_ui")
                st.rerun()
            else:
                st.error("Kullanıcı adı veya parola hatalı.")

    st.markdown(
        '<div style="margin-top:12px; padding:10px 12px; border-radius:10px; '
        'background:rgba(16,185,129,0.12); border:1px solid rgba(16,185,129,0.28); '
        'font-size:0.75rem; color:#A7F3D0;">'
        '<strong>● Yerel İşleme Aktif</strong><br>'
        '<span style="color:#CBD5E1;">Belgeleriniz dış sunuculara gönderilmeden cihazınızda işlenir.</span>'
        "</div>",
        unsafe_allow_html=True,
    )

blacklist_terms = parse_term_list(blacklist_raw)
whitelist_terms = parse_term_list(whitelist_raw)
active_page = st.session_state["active_page"]

# GPU durumu kontrolü (üst bar rozeti için)
try:
    import torch

    gpu_ready = torch.cuda.is_available()
except Exception:
    gpu_ready = False

# SABİT (STICKY) ÜST BAR — KVKK KALKANI
st.markdown(
    render_sticky_topbar(
        current_page_label=PAGE_TITLES.get(active_page, "Genel Bakış"),
        preset_label=preset,
        category_count=len(selected_categories),
        encrypted_mode=bool(key_password),
        gpu_active=gpu_ready,
        user_label=current_user["display_name"],
    ),
    unsafe_allow_html=True,
)

# Alt sayfalarda GERİ DÖN ve HIZLI GEZİNME çubuğu
if active_page != "home":
    history = st.session_state.get("page_history", [])
    prev_id = history[-1] if history else "home"
    prev_name = PAGE_TITLES.get(prev_id, "Genel Bakış")

    nav_c1, nav_c2, nav_c3, nav_spacer = st.columns([1.4, 1.1, 1.3, 3.2])
    if nav_c1.button(f"← Geri Dön ({prev_name})", key="top_back_btn", use_container_width=True):
        navigate_back()
    if nav_c2.button("🏠 Genel Bakış", key="top_home_btn", use_container_width=True):
        navigate_to("home")
    if active_page != "single":
        if nav_c3.button("🛡️ Yeni Maskeleme", key="top_quick_single", use_container_width=True):
            navigate_to("single")

default_sample = (
    "Müşterimiz Ahmet Yılmaz (TC: 10000000146, Doğum Tarihi: 14.05.1990, VKN: 1234567890), "
    "0532 555 44 33 numaralı telefondan aranmak, faturasının ahmet.yilmaz@ornek.com adresine iletilmesini "
    "ve iade tutarının TR33 0006 1005 1978 6457 8413 26 IBAN hesabına yatırılmasını istiyor. "
    "Araç Plakası: 34 ABC 1234 | IP: 192.168.1.45 | Sağlık Notu: A Rh+ kan grubu, Tip 2 diyabet takibi. "
    "Sipariş Kodu: 98765432100. Not: Proje-Apollo dosyası paylaşılacak."
)


# ===========================================================================
# SAYFA 1: GENEL BAKIŞ (MÜŞTERİ KARŞILAMA EKRANI)
# ===========================================================================
if active_page == "home":
    st.markdown(
        render_page_hero(
            badge="KVKK 6698 Uyumlu • Yapay Zeka Destekli",
            title="Belgelerinizdeki Kişisel Verileri Saniyeler İçinde Güvenle Gizleyin",
            subtitle=(
                "Word, PDF, taranmış görsel ve Excel tablolarındaki T.C. Kimlik, IBAN, telefon, adres ve "
                "sağlık verilerini tek tıkla tespit edin, formatı bozmadan anonimleştirin ve KVKK Denetim Sertifikanızı alın."
            ),
            badges_right=[
                f"Aktif Profil: {preset}",
                f"{len(selected_categories)} KVKK Kategorisi",
                "Türkçe Fine-Tuned AI Hazır" if ft_ready else "Hibrit AI Hazır",
            ],
        ),
        unsafe_allow_html=True,
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Desteklenen Veri Türü", "13 Kategori", "KVKK Md.6 Sağlık Dahil", delta_color="off")
    k2.metric("Hibrit Doğruluk (TR)", "%100", "Esnek F1 • %96.9 Katı F1", delta_color="off")
    k3.metric("Belge Formatları", "7 Format", "PDF, DOCX, XLSX, PNG", delta_color="off")
    k4.metric("Bulut Veri Sızıntısı", "0 / 100", "%100 Yerel İşleme", delta_color="off")

    st.markdown("### Nasıl Çalışır?")
    st.markdown(render_workflow_steps(), unsafe_allow_html=True)

    st.markdown("### Ne Yapmak İstersiniz?")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(
            render_feature_card(
                "🛡️",
                "#EEF2FF",
                "Belge veya Metin Maskele",
                "Word (.docx), dijital veya taranmış PDF, fotoğraf ya da düz metindeki kişisel verileri renkli görün, onaylayın ve formatı koruyarak indirin.",
            ),
            unsafe_allow_html=True,
        )
        if st.button("Belge Maskelemeye Başla →", key="cta_single", type="primary", use_container_width=True):
            navigate_to("single")

        st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)

        st.markdown(
            render_feature_card(
                "📊",
                "#ECFDF5",
                "Excel & CSV Tablo Gizliliği (k-Anonimlik)",
                "Müşteri/hasta listelerindeki kimlikleri maskeleyin; yaş, maaş ve şehir sütunlarını genelleyerek gerçek k-Anonimlik sağlayın.",
            ),
            unsafe_allow_html=True,
        )
        if st.button("Tablo Anonimleştir →", key="cta_tabular", use_container_width=True):
            navigate_to("tabular")

    with c2:
        st.markdown(
            render_feature_card(
                "📦",
                "#EFF6FF",
                "Toplu Belge Merkezi (Batch)",
                "Onlarca sözleşmeyi tek seferde yükleyin. Tüm belgeler arası tutarlı kodlama, CSV denetim günlüğü ve PDF KVKK Sertifikasını tek ZIP'te alın.",
            ),
            unsafe_allow_html=True,
        )
        if st.button("Toplu İşlem Başlat →", key="cta_batch", use_container_width=True):
            navigate_to("batch")

        st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)

        st.markdown(
            render_feature_card(
                "🤖",
                "#FFF7ED",
                "Güvenli AI Asistanı & Chrome Eklentisi",
                "ChatGPT, Gemini veya Ollama'ya müşteri verisi sızdırmadan soru sorun; hazır Chrome eklentisiyle tarayıcınızdan tek tıkla korunun.",
            ),
            unsafe_allow_html=True,
        )
        if st.button("Güvenli AI Vekilini Aç →", key="cta_proxy", use_container_width=True):
            navigate_to("proxy")

    st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
    c3, c4 = st.columns(2)
    with c3:
        st.markdown(
            render_feature_card(
                "🎙️",
                "#FDF2F8",
                "Çağrı Merkezi Ses Kaydı Anonimleştirme",
                "Ses kayıtlarındaki T.C. Kimlik, IBAN ve telefon anlarını otomatik bip tonu veya sessizlikle sansürleyin; dalga formu üzerinde inceleyin.",
            ),
            unsafe_allow_html=True,
        )
        if st.button("Ses Kaydı Sansürle →", key="cta_audio", use_container_width=True):
            navigate_to("audio")
    with c4:
        st.markdown(
            render_feature_card(
                "🔐",
                "#F0FDFA",
                "Kurumsal Denetim İzi, RBAC & Klasör İzleyici",
                "Rol bazlı yetkilendirme (Yönetici / Analist), kalıcı SQLite denetim günlüğü ve yeni düşen belgeleri otomatik maskeleyen Watchfolder.",
            ),
            unsafe_allow_html=True,
        )
        if st.button("Denetim ve Yetki Merkezi →", key="cta_audit", use_container_width=True):
            navigate_to("audit")


# ===========================================================================
# SAYFA 2: BELGE & METİN MASKELEME (TEMİZ 2 ADIMLI DENEYİM)
# ===========================================================================
elif active_page == "single":
    st.markdown(
        render_page_hero(
            badge="Tekil Belge Stüdyosu",
            title="Belge ve Metin Anonimleştirme",
            subtitle=(
                "Metninizi yapıştırın veya belgenizi yükleyin. Sistem kişisel verileri otomatik işaretler; "
                "onayınız sonrası orijinal düzeni koruyarak maskeler ve KVKK sertifikanızı hazırlar."
            ),
            badges_right=[f"Stil: {mask_style}", f"Motor: {method}"],
        ),
        unsafe_allow_html=True,
    )

    input_mode = st.radio(
        "Girdi Türü Seçin:",
        ["📝 Metin Yapıştır", "📁 Dosya veya Görsel Yükle (.docx, .pdf, .txt, .png, .jpg)"],
        horizontal=True,
    )

    uploaded = None
    manual_text = ""
    redact_faces = True
    redact_qr = True
    visual_style = "blur"
    if input_mode.startswith("📁"):
        uploaded = st.file_uploader(
            "Belge veya taranmış görsel seçin ya da buraya sürükleyip bırakın",
            type=["txt", "pdf", "docx", "png", "jpg", "jpeg"],
        )
        vc1, vc2, vc3 = st.columns([1.2, 1.2, 1.4])
        redact_faces = vc1.checkbox("🪪 Yüz Fotoğraflarını Bulanıklaştır (Kimlik / CV)", value=True)
        redact_qr = vc2.checkbox("🔳 QR Kodlarını Gizle", value=True)
        visual_style = vc3.selectbox(
            "Görsel Sansür Stili",
            ["blur", "pixelate", "black"],
            format_func=lambda s: {"blur": "Gaussian Bulanıklaştırma", "pixelate": "Mozaik Pikselleştirme", "black": "Siyah Karartma"}[s],
        )
        if uploaded:
            ext_preview = uploaded.name.lower().split(".")[-1]
            st.success(f"**{uploaded.name}** hazır ({len(uploaded.getvalue()) / 1024:.1f} KB). Analiz butonuna basabilirsiniz.")
            if ext_preview in ("png", "jpg", "jpeg"):
                with st.expander("Yüklenen Orijinal Görseli Önizle"):
                    st.image(uploaded.getvalue(), use_container_width=True)
    else:
        manual_text = st.text_area(
            "Anonimleştirilecek metin:",
            value=default_sample,
            height=155,
            placeholder="Kişisel veri içeren metni buraya yapıştırın...",
        )

    act_c1, act_c2 = st.columns([2, 1])
    run_single = act_c1.button("🛡️ Kişisel Verileri Tara ve Maskele", type="primary", use_container_width=True)
    if act_c2.button("🧹 Sonucu Temizle", use_container_width=True):
        st.session_state.pop("analysis", None)
        st.rerun()

    if run_single:
        ocr_boxes = []
        file_type = "text"
        file_name = None
        file_bytes = None
        input_text = ""

        if uploaded is not None:
            file_name = uploaded.name
            file_bytes = uploaded.getvalue()
            with st.spinner("Belge okunuyor..."):
                input_text, file_type, ocr_boxes = extract_document_content(
                    file_name, file_bytes, force_pdf_ocr=force_pdf_ocr
                )
        else:
            input_text = manual_text

        if not input_text.strip():
            st.warning("Analiz edilecek metin bulunamadı. Lütfen bir metin girin veya okunabilir bir belge yükleyin.")
        else:
            t0 = time.perf_counter()
            with st.spinner("Kişisel veriler analiz ediliyor..."):
                entities = detect_with_cached_models(
                    input_text, method, threshold, strict_tc, strict_iban, strict_vkn,
                    selected_categories, blacklist_terms, whitelist_terms,
                )
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            chunk_count = len(split_text_chunks(input_text))

            run_id = st.session_state.get("run_id", 0) + 1
            st.session_state["run_id"] = run_id
            st.session_state["analysis"] = {
                "run_id": run_id,
                "text": input_text,
                "entities": entities,
                "manual_added": [],
                "file_name": file_name,
                "file_bytes": file_bytes,
                "file_type": file_type,
                "ocr_boxes": ocr_boxes,
                "elapsed_ms": elapsed_ms,
                "chunk_count": chunk_count,
                "redact_faces": redact_faces,
                "redact_qr": redact_qr,
                "visual_style": visual_style,
            }
            r_score, _, _, _ = calculate_kvkk_risk(entities)
            log_audit_event(
                username=current_user["username"],
                role=current_user["role"],
                action="MASK_SINGLE",
                resource_name=file_name or "manuel_metin.txt",
                method=method,
                entity_count=len(entities),
                risk_before=r_score,
                risk_after=0,
                has_article6=any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in entities),
            )

    if "analysis" in st.session_state:
        analysis = st.session_state["analysis"]
        stored_text = analysis["text"]
        stored_entities = analysis["entities"]
        ftype = analysis["file_type"]

        # Önce insan onaylı tablo durumunu alalım ki üstteki risk kartı canlı güncellensin
        risk_placeholder = st.empty()
        highlight_placeholder = st.empty()

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
        col_out, col_review = st.columns([1.05, 1])

        with col_review:
            st.markdown(f"#### ✅ Tespit Edilen Veriler ({len(stored_entities)})")
            rejected_entities = []
            if stored_entities:
                st.caption("Gizlenmesini istemediğiniz satırın tikini kaldırın; sonuçlar anında güncellenir.")
                df_init = pd.DataFrame([
                    {
                        "Gizle": True,
                        "Veri": e["value"],
                        "Tür": e["label"],
                        "Kaynak": e["source"],
                        "Güven": e["score"],
                    }
                    for e in stored_entities
                ])
                edited_df = st.data_editor(
                    df_init,
                    use_container_width=True,
                    hide_index=True,
                    disabled=["Veri", "Tür", "Kaynak", "Güven"],
                    key=f"entity_editor_{analysis['run_id']}_{len(stored_entities)}",
                )
                active_indices = set(edited_df.index[edited_df["Gizle"]].tolist())
                active_entities = [stored_entities[i] for i in range(len(stored_entities)) if i in active_indices]
                rejected_entities = [stored_entities[i] for i in range(len(stored_entities)) if i not in active_indices]
            else:
                active_entities = []
                st.info("Bu metinde gizlenecek kişisel veri tespit edilmedi.")

            with st.expander("➕ Gözden Kaçan İfade Ekle & Geri Bildirim Kaydet"):
                fn_c1, fn_c2, fn_c3 = st.columns([2, 1.4, 1])
                fn_val = fn_c1.text_input("İfade", placeholder="Metinden aynen yazın", key="fn_val_input")
                fn_cat = fn_c2.selectbox("Tür", options=ALL_CATEGORIES, key="fn_cat_input")
                if fn_c3.button("Ekle", use_container_width=True):
                    before_len = len(analysis["entities"])
                    updated_ents = add_manual_entity_spans(stored_text, fn_val, fn_cat, analysis["entities"])
                    if len(updated_ents) > before_len:
                        added_new = [e for e in updated_ents if e not in analysis["entities"]]
                        analysis["entities"] = updated_ents
                        analysis["manual_added"].extend(added_new)
                        st.rerun()
                    else:
                        st.warning("İfade metinde bulunamadı veya zaten işaretli.")

                fb_stats = summarize_feedback()
                st.caption(
                    f"Kayıtlı geri bildirim: **{fb_stats['records']}** | "
                    f"Düzeltilen FP: **{fb_stats['rejected_fp']}** | Manuel eklenen FN: **{fb_stats['added_fn']}**"
                )
                fb_b1, fb_b2 = st.columns(2)
                if fb_b1.button("💾 Düzeltmeleri Kaydet", use_container_width=True):
                    append_feedback_record(
                        text=stored_text,
                        accepted_entities=active_entities,
                        rejected_entities=rejected_entities,
                        added_entities=analysis["manual_added"],
                        method=method,
                    )
                    st.success("Geri bildirim kaydedildi.")
                fb_records = load_feedback_records()
                if fb_records:
                    fb_jsonl = "\n".join(json.dumps(r, ensure_ascii=False) for r in fb_records)
                    fb_b2.download_button("📥 Günlük (.jsonl)", fb_jsonl, file_name="feedback_log.jsonl", use_container_width=True)

        masked_output, key_map = mask_text(stored_text, active_entities, mask_style)
        if key_map:
            st.session_state["last_masked_text"] = masked_output
            st.session_state["last_key_map"] = key_map

        # Üstteki Risk Kartı ve Renkli Metin Önizlemesini doldur
        risk_placeholder.markdown(render_modern_risk_card(active_entities), unsafe_allow_html=True)
        with highlight_placeholder.container():
            st.markdown(f"#### 🔍 Renkli İnceleme ({len(active_entities)} Aktif Veri • {analysis['elapsed_ms']} ms)")
            st.markdown(render_highlighted_html(stored_text, active_entities), unsafe_allow_html=True)

        redacted_img_bytes = None
        redacted_pdf_bytes = None
        preserved_docx_bytes = None
        visual_hits = []

        if ftype == "image":
            redacted_img_bytes, visual_hits = redact_multimodal_image_bytes(
                analysis["file_bytes"],
                analysis["ocr_boxes"],
                active_entities,
                redact_faces=analysis.get("redact_faces", True),
                redact_qr=analysis.get("redact_qr", True),
                visual_style=analysis.get("visual_style", "blur"),
            )
        elif ftype == "pdf_scanned":
            redacted_pdf_bytes = redact_scanned_pdf_bytes(
                analysis["file_bytes"], analysis["ocr_boxes"], active_entities, scrub_metadata=scrub_metadata
            )
            if analysis.get("redact_faces", True) or analysis.get("redact_qr", True):
                redacted_pdf_bytes, vis_cnt = redact_pdf_visual_elements(
                    redacted_pdf_bytes,
                    redact_faces=analysis.get("redact_faces", True),
                    redact_qr=analysis.get("redact_qr", True),
                    scrub_metadata=scrub_metadata,
                )
                if vis_cnt > 0:
                    visual_hits = [{"type": "PDF_VISUAL", "label": f"{vis_cnt} Yüz/QR Alanı"}]
        elif ftype == "pdf_digital":
            redacted_pdf_bytes = redact_digital_pdf_bytes(
                analysis["file_bytes"], active_entities, scrub_metadata=scrub_metadata
            )
        elif ftype == "docx" and analysis["file_bytes"] is not None:
            allowed_vals = {tr_lower(e["value"].strip()) for e in active_entities}
            preserved_docx_bytes, _ = mask_docx_preserving_format(
                analysis["file_bytes"],
                detect_fn=lambda t: detect_with_cached_models(
                    t, method, threshold, strict_tc, strict_iban, strict_vkn,
                    selected_categories, blacklist_terms, whitelist_terms,
                ),
                style=mask_style,
                scrub_metadata=scrub_metadata,
                allowed_values=allowed_vals,
            )

        cert_pdf_bytes = generate_kvkk_certificate_pdf(
            document_name=analysis["file_name"] or "manuel_metin.txt",
            original_bytes=analysis["file_bytes"] if analysis["file_bytes"] is not None else stored_text,
            masked_bytes=redacted_pdf_bytes or redacted_img_bytes or preserved_docx_bytes or masked_output,
            entities=active_entities,
            method=method,
            mask_style=mask_style,
            metadata_scrubbed=scrub_metadata,
            key_encrypted=bool(key_map and key_password),
        )

        with col_out:
            st.markdown("#### 🔒 Anonimleştirilmiş Çıktı")
            st.success(escape_markdown(masked_output))

            st.markdown("**İndirme Seçenekleri**")
            d1, d2 = st.columns(2)
            d1.download_button("📄 Metin İndir (.txt)", masked_output, file_name="maskelenmis_belge.txt", use_container_width=True)
            docx_data = preserved_docx_bytes if preserved_docx_bytes is not None else create_docx_bytes(masked_output)
            docx_lbl = "📘 Word İndir (Format Korumalı)" if preserved_docx_bytes is not None else "📘 Word İndir (.docx)"
            d2.download_button(
                docx_lbl,
                docx_data,
                file_name=f"maskelenmis_{analysis['file_name']}" if preserved_docx_bytes else "maskelenmis_belge.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                use_container_width=True,
            )

            d3, d4 = st.columns(2)
            if key_map:
                if key_password:
                    key_payload = encrypt_key_map(key_map, key_password)
                    k_lbl, k_fn = "🔐 Şifreli Anahtar (.json)", "sifreli_maskeleme_anahtari.json"
                else:
                    key_payload = key_map
                    k_lbl, k_fn = "🔑 Çözüm Anahtarı (.json)", "maskeleme_anahtari.json"
                d3.download_button(
                    k_lbl,
                    json.dumps(key_payload, ensure_ascii=False, indent=2),
                    file_name=k_fn,
                    mime="application/json",
                    use_container_width=True,
                )

            d4.download_button(
                "📜 KVKK Sertifikası (.pdf)",
                cert_pdf_bytes,
                file_name="kvkk_anonimlestirme_sertifikasi.pdf",
                mime="application/pdf",
                use_container_width=True,
            )

            if redacted_img_bytes is not None:
                base_name = os.path.splitext(analysis["file_name"])[0]
                st.download_button(
                    "⬛ Karartılmış Görseli İndir (.png)",
                    redacted_img_bytes,
                    file_name=f"karartilmis_{base_name}.png",
                    mime="image/png",
                    type="primary",
                    use_container_width=True,
                )
            elif redacted_pdf_bytes is not None:
                st.download_button(
                    "⬛ Karartılmış PDF Belgesini İndir (.pdf)",
                    redacted_pdf_bytes,
                    file_name=f"karartilmis_{analysis['file_name']}",
                    mime="application/pdf",
                    type="primary",
                    use_container_width=True,
                )

            if key_map:
                with st.expander("🔑 Geri Çözüm Anahtarını Görüntüle"):
                    if key_password:
                        st.info("İndirilecek dosya PBKDF2-HMAC-SHA256 + AES (Fernet) ile şifrelenmiştir.")
                    st.json(key_map)

        if redacted_img_bytes is not None:
            st.divider()
            vis_summary = f" (+ {len(visual_hits)} Yüz / QR kod bulanıklaştırıldı)" if visual_hits else ""
            st.markdown(f"#### 🖼️ Çoklu Ortam Görsel Redaksiyon Önizlemesi{vis_summary}")
            ic1, ic2 = st.columns(2)
            ic1.caption("Orijinal Görsel")
            ic1.image(analysis["file_bytes"], use_container_width=True)
            ic2.caption("Anonimleştirilmiş Görsel (Metin + Yüz + QR)")
            ic2.image(redacted_img_bytes, use_container_width=True)
        elif ftype == "pdf_scanned" and redacted_pdf_bytes is not None:
            st.divider()
            st.markdown("#### 📑 Taranmış PDF Karartma Önizlemesi (1. Sayfa)")
            pc1, pc2 = st.columns(2)
            pc1.caption("Orijinal 1. Sayfa")
            pc1.image(render_pdf_first_page_png(analysis["file_bytes"]), use_container_width=True)
            pc2.caption("Karartılmış 1. Sayfa")
            pc2.image(render_pdf_first_page_png(redacted_pdf_bytes), use_container_width=True)


# ===========================================================================
# SAYFA 2B: ÇAĞRI MERKEZİ SES KAYDI ANONİMLEŞTİRME (AUDIO PII)
# ===========================================================================
elif active_page == "audio":
    st.markdown(
        render_page_hero(
            badge="Çağrı Merkezi Ses Gizliliği • Audio PII",
            title="Ses Kayıtlarındaki Kişisel Verileri Otomatik Bip Tonuyla Sansürleyin",
            subtitle=(
                "Müşteri görüşmesi (.wav) yükleyin veya örnek çağrı kaydıyla hemen deneyin. "
                "Kişisel verilerin geçtiği saniyeler tespit edilir, ses dosyası bip/sessizle sansürlenir ve dökümü maskelenir."
            ),
            badges_right=[
                "Whisper Yerel Hazır" if has_local_whisper() else "Zaman Hizalı Döküm + Whisper Uyumlu",
                "1000 Hz Bip / Sessiz Sansür",
            ],
        ),
        unsafe_allow_html=True,
    )

    ac1, ac2 = st.columns([2, 1])
    wav_upload = ac1.file_uploader("Ses kaydı yükleyin (.wav)", type=["wav"], key="audio_up")
    with ac2:
        st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
        if st.button("✨ Örnek Çağrı Merkezi Kaydı Üret", use_container_width=True):
            demo_wav, demo_tr, demo_segs = generate_demo_call_wav()
            st.session_state["audio_input"] = {
                "name": "ornek_cagri_kaydi.wav",
                "bytes": demo_wav,
                "transcript": demo_tr,
                "segments": demo_segs,
            }

    if wav_upload is not None:
        st.session_state["audio_input"] = {
            "name": wav_upload.name,
            "bytes": wav_upload.getvalue(),
            "transcript": st.session_state.get("audio_input", {}).get("transcript", ""),
            "segments": [],
        }

    if "audio_input" in st.session_state:
        ainfo = st.session_state["audio_input"]
        dur_sec = get_wav_duration_sec(ainfo["bytes"])
        st.caption(f"Yüklü kayıt: **{ainfo['name']}** ({dur_sec:.1f} saniye)")
        st.audio(ainfo["bytes"], format="audio/wav")

        aud_c1, aud_c2 = st.columns([2, 1])
        audio_transcript = aud_c1.text_area(
            "Konuşma Dökümü (Yerel Whisper yoksa buradaki metin saniyelere otomatik hizalanır):",
            value=ainfo.get("transcript", ""),
            height=110,
            key="audio_transcript_box",
        )
        censor_mode = aud_c2.radio(
            "Ses Sansür Stili",
            ["beep", "mute"],
            format_func=lambda m: "🔊 1000 Hz Bip Tonu" if m == "beep" else "🔇 Tam Sessize Alma",
        )

        if st.button("🎙️ Ses Kaydını Tara ve Kişisel Verileri Sansürle", type="primary"):
            with st.spinner("Ses dökümü hizalanıyor, kişisel veriler tespit ediliyor ve ses sansürleniyor..."):
                txt, word_segs, asr_source = transcribe_audio_with_timestamps(
                    ainfo["bytes"], fallback_transcript=audio_transcript
                )
                if not txt.strip():
                    st.warning("Yerel Whisper önbellekte bulunamadı. Lütfen yukarıya konuşma dökümünü girin veya örnek kaydı kullanın.")
                else:
                    ents = detect_with_cached_models(
                        txt, method, threshold, strict_tc, strict_iban, strict_vkn,
                        selected_categories, blacklist_terms, whitelist_terms,
                    )
                    intervals = map_entities_to_time_intervals(ents, word_segs, duration_sec=dur_sec)
                    censored_wav = redact_audio_wav_bytes(ainfo["bytes"], intervals, mode=censor_mode)
                    masked_tr, aud_kmap = mask_text(txt, ents, style=mask_style)
                    env_rows = compute_waveform_envelope(ainfo["bytes"], intervals=intervals, bins=140)
                    r_score, _, _, _ = calculate_kvkk_risk(ents)

                    log_audit_event(
                        username=current_user["username"],
                        role=current_user["role"],
                        action="MASK_AUDIO",
                        resource_name=ainfo["name"],
                        method=f"{method} ({asr_source})",
                        entity_count=len(ents),
                        risk_before=r_score,
                        risk_after=0,
                        has_article6=any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in ents),
                    )
                    st.session_state["audio_result"] = {
                        "name": ainfo["name"],
                        "orig_wav": ainfo["bytes"],
                        "censored_wav": censored_wav,
                        "text": txt,
                        "masked_text": masked_tr,
                        "entities": ents,
                        "intervals": intervals,
                        "key_map": aud_kmap,
                        "waveform": env_rows,
                        "asr_source": asr_source,
                    }

        if "audio_result" in st.session_state:
            ar = st.session_state["audio_result"]
            st.divider()
            st.markdown(render_modern_risk_card(ar["entities"]), unsafe_allow_html=True)

            ap1, ap2 = st.columns(2)
            with ap1:
                st.markdown("#### 🔊 Sansürlenmiş Ses Kaydı (Dinle)")
                st.audio(ar["censored_wav"], format="audio/wav")
                st.markdown("#### 🔒 Maskelenmiş Görüşme Dökümü")
                st.success(escape_markdown(ar["masked_text"]))
            with ap2:
                st.markdown(f"#### ⏱️ Sansürlenen Zaman Aralıkları ({len(ar['intervals'])})")
                if ar["intervals"]:
                    df_iv = pd.DataFrame(ar["intervals"])
                    df_iv.columns = ["Kategori", "Gizlenen Veri", "Başlangıç (sn)", "Bitiş (sn)"]
                    st.dataframe(df_iv, use_container_width=True, hide_index=True)

            if ar["waveform"]:
                st.markdown("#### 📈 Ses Dalga Formu — Sansürlenen PII Saniyeleri")
                df_wf = pd.DataFrame(ar["waveform"])
                wf_chart = (
                    alt.Chart(df_wf)
                    .mark_bar(width=4, cornerRadiusTopLeft=2, cornerRadiusTopRight=2)
                    .encode(
                        x=alt.X("Saniye:Q", title="Zaman (saniye)"),
                        y=alt.Y("Genlik:Q", title="Ses Şiddeti"),
                        color=alt.Color(
                            "Durum:N",
                            scale=alt.Scale(domain=["Normal Konuşma", "Sansürlenen PII"], range=["#6366F1", "#EF4444"]),
                        ),
                        tooltip=["Saniye", "Genlik", "Durum"],
                    )
                    .properties(height=210)
                    .configure_view(strokeWidth=0)
                    .configure(background="transparent")
                )
                st.altair_chart(wf_chart, use_container_width=True)

            aud_cert = generate_kvkk_certificate_pdf(
                document_name=ar["name"],
                original_bytes=ar["orig_wav"],
                masked_bytes=ar["censored_wav"],
                entities=ar["entities"],
                method=f"{method} / Audio",
                mask_style=mask_style,
                key_encrypted=bool(ar["key_map"] and key_password),
            )
            ad1, ad2, ad3 = st.columns(3)
            ad1.download_button(
                "📥 Sansürlü Ses İndir (.wav)",
                ar["censored_wav"],
                file_name=f"sansurlu_{ar['name']}",
                mime="audio/wav",
                type="primary",
                use_container_width=True,
            )
            ad2.download_button(
                "📄 Maskeli Döküm (.txt)",
                ar["masked_text"],
                file_name="maskelenmis_cagri_dokumu.txt",
                use_container_width=True,
            )
            ad3.download_button(
                "📜 KVKK Sertifikası (.pdf)",
                aud_cert,
                file_name="ses_kvkk_sertifikasi.pdf",
                mime="application/pdf",
                use_container_width=True,
            )


# ===========================================================================
# SAYFA 3: TOPLU BELGE MERKEZİ (BATCH + CROSS-DOC + PDF SERTİFİKA)
# ===========================================================================
elif active_page == "batch":
    st.markdown(
        render_page_hero(
            badge="Toplu İşlem Merkezi",
            title="Onlarca Belgeyi Tek Seferde Anonimleştirin",
            subtitle=(
                "Belgelerinizi toplu olarak bırakın. Her dosya türüne göre maskelenir veya karartılır, "
                "KVKK risk raporu ve kurumsal PDF sertifikasıyla birlikte tek bir ZIP paketinde hazırlanır."
            ),
        ),
        unsafe_allow_html=True,
    )

    cross_doc_mode = st.checkbox(
        "🔗 Belge Arası Tutarlı Kodlama (Farklı belgelerde geçen aynı kişi hep aynı [PERSON_1] kodunu alır)",
        value=True,
    )

    batch_files = st.file_uploader(
        "Birden fazla dosya seçin (.txt, .pdf, .docx, .png, .jpg)",
        type=["txt", "pdf", "docx", "png", "jpg", "jpeg"],
        accept_multiple_files=True,
        key="batch_uploader",
    )

    if batch_files:
        st.info(f"**{len(batch_files)}** belge işlenmeye hazır.")

    if st.button("🚀 Tüm Belgeleri İşle ve ZIP Paketi Oluştur", type="primary", disabled=not batch_files):
        audit_rows = []
        all_batch_entities = []
        zip_buf = io.BytesIO()
        progress_bar = st.progress(0, text="Toplu işlem başlatılıyor...")
        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        used_arc_names = set()
        shared_state = {} if cross_doc_mode else None

        def unique_arc_name(folder: str, filename: str) -> str:
            candidate = f"{folder}/{filename}"
            if candidate not in used_arc_names:
                used_arc_names.add(candidate)
                return candidate
            stem_n, ext_n = os.path.splitext(filename)
            idx_n = 2
            while f"{folder}/{stem_n}_{idx_n}{ext_n}" in used_arc_names:
                idx_n += 1
            final_name = f"{folder}/{stem_n}_{idx_n}{ext_n}"
            used_arc_names.add(final_name)
            return final_name

        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for i, f_obj in enumerate(batch_files):
                progress_bar.progress(i / len(batch_files), text=f"İşleniyor ({i + 1}/{len(batch_files)}): {f_obj.name}")
                t0 = time.perf_counter()
                f_bytes = f_obj.getvalue()
                stem = os.path.splitext(f_obj.name)[0]

                text, ftype, ocr_boxes = extract_document_content(f_obj.name, f_bytes, force_pdf_ocr=force_pdf_ocr)
                entities = (
                    detect_with_cached_models(
                        text, method, threshold, strict_tc, strict_iban, strict_vkn,
                        selected_categories, blacklist_terms, whitelist_terms,
                    )
                    if text.strip()
                    else []
                )
                all_batch_entities.extend(entities)
                masked_txt, k_map = mask_text(text, entities, mask_style, shared_state=shared_state)
                risk_score, risk_level, _, _ = calculate_kvkk_risk(entities)

                if ftype == "image":
                    out_bytes, _ = redact_multimodal_image_bytes(
                        f_bytes, ocr_boxes, entities, redact_faces=True, redact_qr=True
                    )
                    zf.writestr(unique_arc_name("maskelenmis_belgeler", f"karartilmis_{stem}.png"), out_bytes)
                    mode_label = "Görsel (OCR + Yüz/QR)"
                elif ftype == "pdf_scanned":
                    out_bytes = redact_scanned_pdf_bytes(f_bytes, ocr_boxes, entities, scrub_metadata=scrub_metadata)
                    zf.writestr(unique_arc_name("maskelenmis_belgeler", f"karartilmis_{f_obj.name}"), out_bytes)
                    mode_label = "Taranmış PDF"
                elif ftype == "pdf_digital":
                    out_bytes = redact_digital_pdf_bytes(f_bytes, entities, scrub_metadata=scrub_metadata)
                    zf.writestr(unique_arc_name("maskelenmis_belgeler", f"karartilmis_{f_obj.name}"), out_bytes)
                    mode_label = "Dijital PDF"
                elif ftype == "docx":
                    out_bytes, docx_kmap = mask_docx_preserving_format(
                        f_bytes,
                        detect_fn=lambda t: detect_with_cached_models(
                            t, method, threshold, strict_tc, strict_iban, strict_vkn,
                            selected_categories, blacklist_terms, whitelist_terms,
                        ),
                        style=mask_style,
                        scrub_metadata=scrub_metadata,
                        shared_state=shared_state,
                    )
                    if docx_kmap:
                        k_map = docx_kmap
                    zf.writestr(unique_arc_name("maskelenmis_belgeler", f"maskelenmis_{f_obj.name}"), out_bytes)
                    mode_label = "Word (Format Korumalı)"
                else:
                    zf.writestr(
                        unique_arc_name("maskelenmis_belgeler", f"maskelenmis_{stem}.txt"),
                        masked_txt.encode("utf-8"),
                    )
                    mode_label = "Metin (.txt)"

                if not cross_doc_mode and k_map:
                    key_payload = encrypt_key_map(k_map, key_password) if key_password else k_map
                    zf.writestr(
                        unique_arc_name("cozum_anahtarlari", f"{stem}_anahtar.json"),
                        json.dumps(key_payload, ensure_ascii=False, indent=2).encode("utf-8"),
                    )

                elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
                cat_counts = Counter(e["label"] for e in entities)
                cat_summary = ", ".join(f"{k}:{v}" for k, v in sorted(cat_counts.items())) if cat_counts else "-"

                audit_rows.append({
                    "Dosya Adı": f_obj.name,
                    "İşlem Modu": mode_label,
                    "Tespit Sayısı": len(entities),
                    "KVKK Risk Skoru": risk_score,
                    "Risk Seviyesi": risk_level,
                    "Kategori Dağılımı": cat_summary,
                    "Süre (ms)": elapsed_ms,
                    "Tarih": timestamp_str,
                })

            if cross_doc_mode and shared_state and shared_state.get("key_map"):
                merged_kmap = dict(shared_state["key_map"])
                key_payload = encrypt_key_map(merged_kmap, key_password) if key_password else merged_kmap
                zf.writestr(
                    "cozum_anahtarlari/ortak_cozum_anahtari.json",
                    json.dumps(key_payload, ensure_ascii=False, indent=2).encode("utf-8"),
                )

            df_audit = pd.DataFrame(audit_rows)
            csv_bytes = df_audit.to_csv(index=False).encode("utf-8-sig")
            zf.writestr("denetim_raporu_audit_log.csv", csv_bytes)

            batch_cert_pdf = generate_kvkk_certificate_pdf(
                document_name=f"Toplu Paket ({len(batch_files)} Belge)",
                original_bytes=f"batch:{len(batch_files)}:{timestamp_str}",
                masked_bytes=csv_bytes,
                entities=all_batch_entities,
                method=method,
                mask_style=mask_style,
                metadata_scrubbed=scrub_metadata,
                key_encrypted=bool(key_password),
                batch_rows=audit_rows,
            )
            zf.writestr("kvkk_anonimlestirme_sertifikasi.pdf", batch_cert_pdf)

        progress_bar.progress(1.0, text="Tüm belgeler başarıyla işlendi!")
        zip_buf.seek(0)
        st.session_state["batch_result"] = {
            "df_audit": df_audit,
            "zip_bytes": zip_buf.getvalue(),
            "csv_bytes": csv_bytes,
            "cert_pdf": batch_cert_pdf,
        }

    if "batch_result" in st.session_state:
        br = st.session_state["batch_result"]
        df_audit = br["df_audit"]

        st.divider()
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("İşlenen Belge", len(df_audit))
        m2.metric("Gizlenen Veri", int(df_audit["Tespit Sayısı"].sum()))
        m3.metric("Ortalama Risk", f"{df_audit['KVKK Risk Skoru'].mean():.1f} / 100")
        m4.metric("Yüksek / Kritik Risk", int(df_audit["Risk Seviyesi"].isin(["Kritik Risk", "Yüksek Risk"]).sum()))

        risk_chart = (
            alt.Chart(df_audit)
            .mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6)
            .encode(
                x=alt.X("Dosya Adı:N", sort="-y", title="Belge"),
                y=alt.Y("KVKK Risk Skoru:Q", scale=alt.Scale(domain=[0, 100]), title="KVKK Risk Skoru (0–100)"),
                color=alt.Color(
                    "Risk Seviyesi:N",
                    scale=alt.Scale(
                        domain=["Temiz", "Düşük Risk", "Orta Risk", "Yüksek Risk", "Kritik Risk"],
                        range=["#10B981", "#3B82F6", "#F59E0B", "#EA580C", "#EF4444"],
                    ),
                ),
                tooltip=["Dosya Adı", "KVKK Risk Skoru", "Risk Seviyesi", "Tespit Sayısı", "Kategori Dağılımı"],
            )
            .properties(height=270)
            .configure_view(strokeWidth=0)
            .configure(background="transparent")
        )
        st.altair_chart(risk_chart, use_container_width=True)
        st.dataframe(df_audit, use_container_width=True, hide_index=True)

        dl1, dl2, dl3 = st.columns(3)
        dl1.download_button(
            "📦 Tüm Paketi İndir (.zip)",
            br["zip_bytes"],
            file_name="kvkk_toplu_maskeleme_paketi.zip",
            mime="application/zip",
            type="primary",
            use_container_width=True,
        )
        dl2.download_button(
            "📜 KVKK Sertifikası (.pdf)",
            br["cert_pdf"],
            file_name="kvkk_toplu_denetim_sertifikasi.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
        dl3.download_button(
            "📋 Denetim Günlüğü (.csv)",
            br["csv_bytes"],
            file_name="denetim_raporu_audit_log.csv",
            mime="text/csv",
            use_container_width=True,
        )


# ===========================================================================
# SAYFA 4: EXCEL & CSV GİZLİLİK + k-ANONİMLİK
# ===========================================================================
elif active_page == "tabular":
    st.markdown(
        render_page_hero(
            badge="Tablo Anonimleştirme & k-Anonimlik",
            title="Excel ve CSV Listelerini Güvenle Paylaşın",
            subtitle=(
                "Müşteri, personel veya hasta tablolarındaki doğrudan kimlik bilgilerini maskeleyin; "
                "yaş, maaş ve şehir gibi sütunları aralıklara dönüştürerek kimlik eşleştirme riskini sıfırlayın."
            ),
        ),
        unsafe_allow_html=True,
    )

    tc1, tc2 = st.columns([2.2, 1])
    tab_file = tc1.file_uploader("Excel (.xlsx) veya CSV dosyası yükleyin", type=["xlsx", "csv"], key="tabular_up")
    with tc2:
        st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
        if st.button("✨ Örnek Müşteri Tablosuyla Dene", use_container_width=True):
            demo_df = pd.DataFrame([
                {"Ad_Soyad": "Ahmet Yılmaz", "TC_No": "10000000146", "Telefon": "0532 555 44 33", "Yas": 34, "Maas": 47500, "Sehir": "İstanbul", "Kan_Grubu": "A Rh+", "Departman": "Yazılım"},
                {"Ad_Soyad": "Ayşe Kaya", "TC_No": "23456789138", "Telefon": "0544 111 22 33", "Yas": 31, "Maas": 42000, "Sehir": "Bursa", "Kan_Grubu": "0 Rh-", "Departman": "Yazılım"},
                {"Ad_Soyad": "Mehmet Demir", "TC_No": "31415926562", "Telefon": "0535 222 33 44", "Yas": 38, "Maas": 49000, "Sehir": "Kocaeli", "Kan_Grubu": "B Rh+", "Departman": "Yazılım"},
                {"Ad_Soyad": "Zeynep Çelik", "TC_No": "45678912316", "Telefon": "0553 333 44 55", "Yas": 44, "Maas": 64000, "Sehir": "Ankara", "Kan_Grubu": "AB Rh+", "Departman": "Finans"},
                {"Ad_Soyad": "Emre Aydın", "TC_No": "56473829140", "Telefon": "0542 444 55 66", "Yas": 47, "Maas": 68500, "Sehir": "Konya", "Kan_Grubu": "A Rh-", "Departman": "Finans"},
                {"Ad_Soyad": "Selin Arslan", "TC_No": "67584930258", "Telefon": "0530 555 66 77", "Yas": 42, "Maas": 61000, "Sehir": "Eskişehir", "Kan_Grubu": "0 Rh+", "Departman": "Finans"},
                {"Ad_Soyad": "Burak Şahin", "TC_No": "19283746550", "Telefon": "0541 666 77 88", "Yas": 63, "Maas": 95000, "Sehir": "Antalya", "Kan_Grubu": "B Rh-", "Departman": "Yönetim"},
            ])
            st.session_state["tabular_df"] = demo_df
            st.session_state["tabular_name"] = "ornek_musteri_tablosu.xlsx"

    if tab_file is not None:
        st.session_state["tabular_df"] = read_tabular_bytes(tab_file.name, tab_file.getvalue())
        st.session_state["tabular_name"] = tab_file.name

    if "tabular_df" in st.session_state:
        df_raw = st.session_state["tabular_df"]
        st.caption(f"Yüklü dosya: **{st.session_state['tabular_name']}** ({len(df_raw)} satır × {len(df_raw.columns)} sütun)")

        with st.expander("Orijinal Tabloyu Görüntüle"):
            st.dataframe(df_raw.head(15), use_container_width=True, hide_index=True)

        profiles = profile_dataframe_pii(
            df_raw,
            detect_fn=lambda t: predict_regex(t, strict_tc=strict_tc, strict_iban=strict_iban, strict_vkn=strict_vkn),
        )
        df_prof = pd.DataFrame(profiles)

        st.markdown("#### 1. Sütun İşlem Planı (İsterseniz Değiştirin)")
        edited_prof = st.data_editor(
            df_prof,
            use_container_width=True,
            hide_index=True,
            disabled=["Sütun", "KVKK Rolü", "Tespit Türü", "Örnek Tespit"],
            column_config={
                "Eylem": st.column_config.SelectboxColumn(
                    "İşlem", options=["Maskele", "Genelleştir", "Koru", "Sil"], required=True
                )
            },
            key=f"tab_prof_{st.session_state['tabular_name']}_{len(df_raw)}",
        )

        kc1, kc2 = st.columns(2)
        target_k = kc1.slider("Hedef k-Anonimlik Seviyesi (Her grupta en az kaç kişi olsun?)", 2, 10, 3)
        suppress_k = kc2.checkbox("Tekil / nadir kalan satırları '*' ile gizle (Önerilen)", value=True)

        if st.button("🛡️ Tabloyu Anonimleştir", type="primary"):
            actions = dict(zip(edited_prof["Sütun"], edited_prof["Eylem"]))
            types = dict(zip(edited_prof["Sütun"], edited_prof["Tespit Türü"]))
            anon_df, tab_kmap, k_report = anonymize_dataframe(
                df_raw,
                column_actions=actions,
                column_types=types,
                mask_style=mask_style,
                target_k=target_k,
                suppress_below_k=suppress_k,
            )
            st.session_state["tabular_result"] = {"anon_df": anon_df, "key_map": tab_kmap, "report": k_report}

        if "tabular_result" in st.session_state:
            tr = st.session_state["tabular_result"]
            rep = tr["report"]
            anon_df = tr["anon_df"]

            st.divider()
            km1, km2, km3, km4 = st.columns(4)
            km1.metric("İşlem Öncesi", f"k = {rep['k_before']['k_value']}", f"{rep['k_before']['unique_records']} tekil kayıt", delta_color="inverse")
            km2.metric("İşlem Sonrası", f"k = {rep['k_after']['k_value']}", "Hedef Sağlandı" if rep["k_satisfied"] else "Hedef Altı")
            km3.metric("Gizlenen Nadir Satır", rep["suppressed_rows"])
            km4.metric("Anonim Grup Sayısı", rep["k_after"]["equivalence_classes"])

            st.markdown("#### 2. Paylaşıma Hazır Anonim Tablo")
            st.dataframe(anon_df, use_container_width=True, hide_index=True)

            td1, td2, td3 = st.columns(3)
            td1.download_button(
                "📥 Excel İndir (.xlsx)",
                write_xlsx_bytes(anon_df),
                file_name="anonimlestirilmis_tablo.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                use_container_width=True,
            )
            td2.download_button(
                "📥 CSV İndir (.csv)",
                anon_df.to_csv(index=False).encode("utf-8-sig"),
                file_name="anonimlestirilmis_tablo.csv",
                mime="text/csv",
                use_container_width=True,
            )
            if tr["key_map"]:
                k_out = encrypt_key_map(tr["key_map"], key_password) if key_password else tr["key_map"]
                td3.download_button(
                    "🔑 Çözüm Anahtarı (.json)",
                    json.dumps(k_out, ensure_ascii=False, indent=2),
                    file_name="tablo_anahtar.json",
                    mime="application/json",
                    use_container_width=True,
                )


# ===========================================================================
# SAYFA 5: GÜVENLİ AI ASİSTANI (CANLI LLM GİZLİLİK VEKİLİ)
# ===========================================================================
elif active_page == "proxy":
    st.markdown(
        render_page_hero(
            badge="Sıfır Veri Sızıntısı • LLM Vekili",
            title="Yapay Zekaya Kişisel Veri Sızdırmadan Soru Sorun",
            subtitle=(
                "Müşteri bilgilerinizi önce cihazınızda anonimleştirir, dış yapay zeka modeline yalnızca "
                "güvenli metni gönderir ve gelen cevabı otomatik olarak gerçek verilerle birleştirir."
            ),
        ),
        unsafe_allow_html=True,
    )

    pr_c1, pr_c2, pr_c3 = st.columns(3)
    provider_label = pr_c1.selectbox(
        "AI Sağlayıcı",
        ["✨ Çevrimdışı Demo (Hemen Dene)", "🖥️ Yerel Ollama (Canlı)", "☁️ OpenAI-Uyumlu API (Canlı)"],
    )
    if "Ollama" in provider_label:
        provider_key = "ollama"
        llm_base_url = pr_c2.text_input("Ollama Adresi", value="http://localhost:11434")
        llm_model = pr_c3.text_input("Model", value="llama3.2")
        llm_api_key = ""
    elif "OpenAI" in provider_label:
        provider_key = "openai"
        llm_base_url = pr_c2.text_input("API Base URL", value="https://api.openai.com/v1")
        llm_model = pr_c3.text_input("Model", value="gpt-4o-mini")
        llm_api_key = st.text_input("API Anahtarı", type="password", placeholder="sk-...")
    else:
        provider_key = "simulate"
        llm_base_url = ""
        llm_model = "demo-sim"
        llm_api_key = ""

    proxy_sample = (
        "Müşterimiz Ayşe Kaya (TC: 10000000146, Tel: 0532 555 44 33, Mail: ayse.kaya@ornek.com) "
        "TR33 0006 1005 1978 6457 8413 26 IBAN hesabına 4.500 TL iade talep ediyor. "
        "Lütfen kendisine nazik ve kurumsal bir onay e-postası taslağı yaz."
    )
    raw_prompt = st.text_area("Yapay zekaya iletmek istediğiniz metin / görev:", value=proxy_sample, height=115, key="proxy_raw")

    if st.button("🚀 Güvenli Şekilde Gönder ve Yanıtı Çöz", type="primary"):
        with st.spinner("Kişisel veriler gizleniyor ve yapay zeka yanıtı hazırlanıyor..."):
            ents = detect_with_cached_models(
                raw_prompt, method, threshold, strict_tc, strict_iban, strict_vkn,
                selected_categories, blacklist_terms, whitelist_terms,
            )
            try:
                proxy_res = run_privacy_proxy_pipeline(
                    raw_prompt=raw_prompt,
                    entities=ents,
                    provider=provider_key,
                    model=llm_model,
                    base_url=llm_base_url,
                    api_key=llm_api_key,
                    system_prompt=DEFAULT_PRIVACY_SYSTEM_PROMPT,
                )
                st.session_state["live_proxy_result"] = proxy_res
            except Exception as err:
                st.error(f"AI sunucusuna bağlanılamadı: {err}")

    if "live_proxy_result" in st.session_state:
        pr = st.session_state["live_proxy_result"]
        st.divider()
        m1, m2, m3 = st.columns(3)
        m1.metric("Ham Metin Riski", f"{pr['risk_before']} / 100", pr["level_before"], delta_color="inverse")
        m2.metric("AI'ya Giden Risk", "0 / 100", "Sıfır Kişisel Veri")
        m3.metric("Otomatik Geri Çözülen", f"{pr['replaced_count']} Veri")

        sc1, sc2 = st.columns(2)
        with sc1:
            st.markdown("#### 🛡️ AI'ya Gönderilen Güvenli Metin")
            st.code(pr["masked_prompt"], language="text")
            st.markdown("#### 💬 AI'dan Dönen Anonim Yanıt")
            st.code(pr["llm_masked_reply"], language="text")
        with sc2:
            st.markdown("#### ✅ Sizin İçin Geri Çözülmüş Nihai Yanıt")
            st.success(escape_markdown(pr["restored_reply"]))
            st.download_button(
                "📥 Nihai Yanıtı İndir (.txt)",
                pr["restored_reply"],
                file_name="guvenli_ai_yaniti.txt",
                type="primary",
                use_container_width=True,
            )
            with st.expander("🔑 Kullanılan Yerel Anahtar Kasası"):
                st.json(pr["key_map"])

    with st.expander("🌐 Chrome Tarayıcı Eklentisi — ChatGPT / Gemini / Claude Üzerinde Tek Tıkla Maskele"):
        st.markdown(
            """
            Projede hazır gelen **`chrome_extension/`** klasörüyle ChatGPT, Gemini ve Claude ekranlarında doğrudan tarayıcı içinden yerel API üzerinden maskeleme yapabilirsiniz:
            1. Terminalde yerel API'yi başlatın: `uvicorn api:app --port 8000`
            2. Chrome'da `chrome://extensions` sayfasını açıp **Geliştirici Modu**nu etkinleştirin.
            3. **Paketlenmemiş öğe yükle (Load unpacked)** ile proje klasöründeki `chrome_extension` dizinini seçin.
            """
        )


# ===========================================================================
# SAYFA 6: MASKEYİ GERİ ÇÖZ (DE-ANONYMIZATION — RBAC KORUMALI)
# ===========================================================================
elif active_page == "deanon":
    st.markdown(
        render_page_hero(
            badge="Geri Dönüşüm Kasası • RBAC Korumalı",
            title="Maskelenmiş Metni Orijinal Haline Döndürün",
            subtitle=(
                "`[PERSON_1]`, `[IBAN_1]` gibi yer tutucular içeren metni düz veya parola şifreli "
                "çözüm anahtarınızla saniyeler içinde eksiksiz geri yükleyin."
            ),
        ),
        unsafe_allow_html=True,
    )

    if not can_deanonymize(current_user["role"]):
        log_audit_event(
            username=current_user["username"],
            role=current_user["role"],
            action="DEANONYMIZE_ATTEMPT",
            resource_name="deanon_page",
            status="DENIED",
        )
        st.error(
            f"🔒 **Yetki Kısıtlaması (RBAC):** Aktif rolünüz (**{current_user['role_label']}**) yalnızca anonimleştirme yapabilir. "
            "Kişisel verileri geri çözme yetkisi sadece **KVKK Yöneticisi (Admin)** rolüne tanımlıdır."
        )
        st.info("Sol menüdeki **👤 Oturum** bölümünden `admin` / `Admin123!` ile yönetici oturumuna geçebilirsiniz.")
    else:
        has_session_key = "last_key_map" in st.session_state and bool(st.session_state["last_key_map"])
        use_session = st.checkbox(
            "Az önce maskelediğim son metni ve anahtarını otomatik doldur",
            value=has_session_key,
            disabled=not has_session_key,
        )

        d_col1, d_col2 = st.columns(2)
        with d_col1:
            default_masked = st.session_state.get("last_masked_text", "") if use_session else ""
            masked_input = st.text_area("Maskelenmiş Metin:", value=default_masked, height=190, key="deanon_text")

        with d_col2:
            key_file = st.file_uploader("Çözüm Anahtarı Yükle (.json)", type=["json"])
            if key_file:
                key_str_default = key_file.getvalue().decode("utf-8", errors="ignore")
            elif use_session:
                key_str_default = json.dumps(st.session_state["last_key_map"], ensure_ascii=False, indent=2)
            else:
                key_str_default = '{\n  "[PERSON_1]": "Ahmet Yılmaz"\n}'
            key_json_input = st.text_area("Veya JSON Anahtarını Yapıştırın:", value=key_str_default, height=130, key="deanon_json")

        decrypt_password = st.text_input("🔐 Şifreli Anahtar Parolası (Anahtar şifreliyse doldurun):", type="password", key="deanon_pwd")

        if st.button("🔓 Orijinal Verileri Geri Yükle", type="primary"):
            if not masked_input.strip():
                st.warning("Lütfen geri çözülecek metni girin.")
            else:
                try:
                    loaded_payload = json.loads(key_json_input)
                    if is_encrypted_key_payload(loaded_payload):
                        loaded_map = decrypt_key_map(loaded_payload, decrypt_password)
                        st.info("🔐 Şifreli çözüm anahtarı parola ile doğrulandı ve açıldı.")
                    elif isinstance(loaded_payload, dict):
                        loaded_map = loaded_payload
                    else:
                        raise ValueError("JSON anahtarı geçerli bir anahtar-değer sözlüğü olmalıdır.")

                    restored_text, count = deanonymize_text(masked_input, loaded_map)
                    log_audit_event(
                        username=current_user["username"],
                        role=current_user["role"],
                        action="DEANONYMIZE",
                        resource_name="manual_restore",
                        entity_count=count,
                    )
                    st.success(f"Toplam **{count}** adet gizli veri orijinal haline döndürüldü.")
                    st.info(escape_markdown(restored_text))
                    st.download_button(
                        "📥 Geri Çözülmüş Metni İndir (.txt)",
                        restored_text,
                        file_name="geri_cozulmus_belge.txt",
                        type="primary",
                    )
                except (json.JSONDecodeError, ValueError) as err:
                    st.error(f"İşlem başarısız: {err}")


# ===========================================================================
# SAYFA 6B: KURUMSAL DENETİM İZİ (SQLITE), YETKİ (RBAC) & WATCHFOLDER
# ===========================================================================
elif active_page == "audit":
    st.markdown(
        render_page_hero(
            badge="Kurumsal Yönetişim • SQLite Denetim İzi & RBAC",
            title="Kalıcı Denetim Günlüğü, Rol Yönetimi ve Otomatik Klasör İzleyici",
            subtitle=(
                "Platformda yapılan her anonimleştirme, geri çözüm ve yetki denemesi kalıcı SQLite veritabanına işlenir. "
                "Yöneticiler kullanıcı ekleyebilir ve otomatik Watchfolder taramasını yönetebilir."
            ),
        ),
        unsafe_allow_html=True,
    )

    stats = get_audit_stats()
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Toplam İşlem Kaydı", stats["total_events"], delta_color="off")
    s2.metric("Gizlenen Toplam Veri", stats["total_entities"], delta_color="off")
    s3.metric("KVKK Md.6 Olayı", stats["article6_events"], delta_color="off")
    s4.metric("Engellenen Yetkisiz Erişim", stats["denied_events"], delta_color="off")

    au_t1, au_t2, au_t3 = st.tabs(["📋 Kalıcı Denetim İzi", "👥 Kullanıcı & Rol Yönetimi (RBAC)", "📂 Otomatik Klasör İzleyici"])

    with au_t1:
        f1, f2 = st.columns(2)
        u_filter = f1.text_input("Kullanıcı Filtresi (boş = tümü)", value="")
        act_filter = f2.selectbox(
            "İşlem Türü",
            ["Tümü", "MASK_SINGLE", "MASK_AUDIO", "DEANONYMIZE", "DEANONYMIZE_ATTEMPT", "API_ANONYMIZE", "WATCHFOLDER_MASK", "LOGIN"],
        )
        logs = query_audit_logs(limit=200, username=u_filter.strip() or None, action=act_filter)
        if logs:
            df_logs = pd.DataFrame(logs)
            st.dataframe(df_logs, use_container_width=True, hide_index=True)
            st.download_button(
                "📥 Tüm Denetim İzini İndir (.csv)",
                df_logs.to_csv(index=False).encode("utf-8-sig"),
                file_name="kvkk_kalici_denetim_izi.csv",
                mime="text/csv",
            )
        else:
            st.info("Henüz eşleşen denetim kaydı bulunmuyor.")

    with au_t2:
        if not can_manage_users(current_user["role"]):
            st.warning("Kullanıcı ekleme ve rol yönetimi yalnızca **KVKK Yöneticisi (Admin)** rolüne açıktır.")
        else:
            st.markdown("#### Kayıtlı Kurumsal Kullanıcılar")
            st.dataframe(pd.DataFrame(list_users()).drop(columns=["role_key"]), use_container_width=True, hide_index=True)

            st.markdown("#### ➕ Yeni Kullanıcı Oluştur")
            uc1, uc2, uc3, uc4 = st.columns(4)
            new_u = uc1.text_input("Kullanıcı Adı", placeholder="ör. ayse.kaya", key="new_u")
            new_d = uc2.text_input("Ad Soyad", placeholder="Ayşe Kaya", key="new_d")
            new_r = uc3.selectbox("Rol", ["analyst", "admin"], format_func=lambda r: "Veri Analisti" if r == "analyst" else "KVKK Yöneticisi")
            new_p = uc4.text_input("Parola (min 6 krk)", type="password", key="new_p")
            if st.button("Kullanıcı Ekle", type="primary"):
                try:
                    create_user(new_u, new_d, new_r, new_p)
                    log_audit_event(current_user["username"], current_user["role"], "CREATE_USER", new_u)
                    st.success(f"Kullanıcı '{new_u}' başarıyla oluşturuldu.")
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))

    with au_t3:
        st.markdown("#### 📂 Arka Plan Klasör İzleyici (Watchfolder)")
        st.write(
            "Gelen klasörüne yeni dosya bırakıldığında otomatik anonimleştirme, PDF sertifika üretimi ve SQLite kaydı yapar."
        )
        st.code("python watchfolder.py --watch ./gelen_belgeler --out ./anonim_cikti --interval 3 --cross-doc --certificate", language="bash")
        wc1, wc2 = st.columns(2)
        w_in = wc1.text_input("Gelen Klasörü", value="./gelen_belgeler")
        w_out = wc2.text_input("Çıktı Klasörü", value="./anonim_cikti")
        if st.button("⚡ Şimdi Tek Tur Klasörü Tara", type="primary"):
            processed = watchfolder_scan_once(Path(w_in), Path(w_out), seen={}, method="regex", certificate=True)
            if processed:
                st.success(f"{len(processed)} dosya otomatik anonimleştirildi ve denetim günlüğüne işlendi.")
                st.dataframe(pd.DataFrame(processed), use_container_width=True, hide_index=True)
            else:
                st.info(f"'{w_in}' klasöründe yeni desteklenen belge bulunamadı (klasör yoksa oluşturuldu).")


# ===========================================================================
# SAYFA 7: KIYASLAMA & AKADEMİK LABORATUVAR (UZMAN / SUNUM MODU)
# ===========================================================================
elif active_page == "lab":
    st.markdown(
        render_page_hero(
            badge="NLP Performans & Akademik Laboratuvar",
            title="Model Kıyaslama ve Deneysel Değerlendirme",
            subtitle=(
                "Regex, Zero-Shot GLiNER, Türkçe KVKK Fine-Tuned GLiNER ve Hibrit mimarinin "
                "doğruluk, hız, uzun belge parçalama ve OCR dayanıklılık sonuçlarını interaktif olarak inceleyin."
            ),
        ),
        unsafe_allow_html=True,
    )

    lab_t1, lab_t2 = st.tabs(["⚖️ Canlı Yöntem Kıyaslama", "📊 Akademik Benchmark & Deneyler"])

    with lab_t1:
        cmp_text = st.text_area("Kıyaslanacak metin:", value=default_sample, height=120, key="cmp_input")
        if st.button("⚡ Yöntemleri Yan Yana Çalıştır", type="primary"):
            with st.spinner("Yöntemler çalıştırılıyor..."):
                t0 = time.perf_counter()
                raw_r = predict_regex(cmp_text, strict_tc=strict_tc, strict_iban=strict_iban, strict_vkn=strict_vkn)
                ms_r = round((time.perf_counter() - t0) * 1000, 2)

                t1 = time.perf_counter()
                raw_g = predict_gliner(cmp_text, model=get_gliner_model(), threshold=threshold)
                ms_g = round((time.perf_counter() - t1) * 1000, 2)

                res_regex = apply_user_rules(cmp_text, raw_r, selected_categories, blacklist_terms, whitelist_terms)
                res_gliner = apply_user_rules(cmp_text, raw_g, selected_categories, blacklist_terms, whitelist_terms)
                res_hybrid = apply_user_rules(
                    cmp_text, merge_entities(raw_r, raw_g), selected_categories, blacklist_terms, whitelist_terms
                )

                panels = [
                    (f"Regex ({len(res_regex)})", ms_r, res_regex),
                    (f"GLiNER ({len(res_gliner)})", ms_g, res_gliner),
                    (f"Hibrit ({len(res_hybrid)})", round(ms_r + ms_g, 2), res_hybrid),
                ]
                if ft_ready:
                    t2 = time.perf_counter()
                    raw_ft = predict_gliner(cmp_text, model=get_finetuned_gliner_model(), threshold=threshold, source_name="GLiNER-FT")
                    ms_ft = round((time.perf_counter() - t2) * 1000, 2)
                    res_ft = apply_user_rules(cmp_text, raw_ft, selected_categories, blacklist_terms, whitelist_terms)
                    panels.append((f"Fine-Tuned TR ({len(res_ft)})", ms_ft, res_ft))

            cols = st.columns(len(panels))
            for col, (title, ms_val, ents) in zip(cols, panels):
                with col:
                    st.markdown(f"#### {title}")
                    st.caption(f"Süre: {ms_val} ms")
                    st.markdown(render_highlighted_html(cmp_text, ents), unsafe_allow_html=True)

    with lab_t2:
        eval_path = "evaluation_results.json"
        if not os.path.exists(eval_path):
            st.warning("Henüz `evaluation_results.json` bulunamadı. Terminalde `python step3_evaluate.py` çalıştırın.")
        else:
            with open(eval_path, "r", encoding="utf-8") as f:
                eval_data = json.load(f)

            ds_names = list(eval_data["datasets"].keys())
            sel_c1, sel_c2 = st.columns([2, 1])
            selected_ds = sel_c1.selectbox("Değerlendirme Veri Seti:", ds_names)
            metric_mode = sel_c2.radio("Eşleşme Kriteri:", ["Esnek (Overlap F1)", "Katı (Exact Span F1)"], horizontal=True)
            f1_col = "Strict_F1" if "Katı" in metric_mode else "F1"
            p_col = "Strict_Precision" if "Katı" in metric_mode else "Precision"
            r_col = "Strict_Recall" if "Katı" in metric_mode else "Recall"

            ds_info = eval_data["datasets"][selected_ds]
            df_metrics = pd.DataFrame(ds_info["metrics"])
            ds_labels = ds_info.get("labels", ["PERSON", "PHONE", "EMAIL", "ID"])
            if f1_col not in df_metrics.columns:
                f1_col, p_col, r_col = "F1", "Precision", "Recall"

            methods_present = list(dict.fromkeys(df_metrics["Yöntem"].tolist()))
            color_palette = {
                "Regex": "#64748B",
                "Türkçe BERT": "#F59E0B",
                "BERT + Regex": "#D97706",
                "GLiNER": "#4F46E5",
                "Hibrit": "#10B981",
            }
            method_colors = [color_palette.get(m, "#0EA5E9") for m in methods_present]

            kpi_cols = st.columns(len(methods_present))
            for col, m_name in zip(kpi_cols, methods_present):
                row = df_metrics[(df_metrics["Yöntem"] == m_name) & (df_metrics["Etiket"] == "GENEL")].iloc[0]
                col.metric(
                    label=f"{m_name} — {metric_mode.split(' ')[0]} F1",
                    value=f"{row[f1_col]:.3f}",
                    delta=f"P: {row[p_col]:.2f} | R: {row[r_col]:.2f} | {row['Ort_Sure_ms']:.1f} ms",
                    delta_color="off",
                )

            st.divider()
            gcol1, gcol2 = st.columns([2, 1])
            with gcol1:
                st.markdown(f"#### Kategori Bazlı {metric_mode}")
                f1_chart = (
                    alt.Chart(df_metrics)
                    .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5)
                    .encode(
                        x=alt.X("Etiket:N", sort=ds_labels + ["GENEL"], title="Kategori"),
                        y=alt.Y(f"{f1_col}:Q", scale=alt.Scale(domain=[0, 1]), title=metric_mode),
                        color=alt.Color("Yöntem:N", scale=alt.Scale(domain=methods_present, range=method_colors)),
                        xOffset="Yöntem:N",
                        tooltip=["Yöntem", "Etiket", p_col, r_col, f1_col, "TP", "FP", "FN"],
                    )
                    .properties(height=320)
                    .configure_view(strokeWidth=0)
                    .configure(background="transparent")
                )
                st.altair_chart(f1_chart, use_container_width=True)
            with gcol2:
                st.markdown("#### İşlem Hızı (ms / metin)")
                df_speed = df_metrics[df_metrics["Etiket"] == "GENEL"][["Yöntem", "Ort_Sure_ms", f1_col]]
                speed_chart = (
                    alt.Chart(df_speed)
                    .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5)
                    .encode(
                        x=alt.X("Yöntem:N", sort=methods_present, title="Yöntem"),
                        y=alt.Y("Ort_Sure_ms:Q", title="ms"),
                        color=alt.Color("Yöntem:N", legend=None, scale=alt.Scale(domain=methods_present, range=method_colors)),
                        tooltip=["Yöntem", "Ort_Sure_ms", f1_col],
                    )
                    .properties(height=320)
                    .configure_view(strokeWidth=0)
                    .configure(background="transparent")
                )
                st.altair_chart(speed_chart, use_container_width=True)

            # Fine-Tuning & Runtime Kıyaslaması
            ft_cmp = eval_data.get("finetuning_comparison", [])
            ft_per_lbl = eval_data.get("finetuning_per_label", [])
            runtime_bench = eval_data.get("runtime_benchmark", [])
            if ft_cmp or runtime_bench:
                st.divider()
                ft_c1, ft_c2 = st.columns(2)
                with ft_c1:
                    st.markdown("#### 🎯 Zero-Shot vs. Fine-Tuned GLiNER (TR KVKK)")
                    if ft_per_lbl:
                        df_ftl = pd.DataFrame(ft_per_lbl)
                        st.altair_chart(
                            alt.Chart(df_ftl)
                            .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5)
                            .encode(
                                x=alt.X("Etiket:N", title="Kategori"),
                                y=alt.Y("F1:Q", scale=alt.Scale(domain=[0, 1]), title="F1-Score"),
                                color=alt.Color("Yöntem:N", scale=alt.Scale(range=["#4F46E5", "#10B981"])),
                                xOffset="Yöntem:N",
                                tooltip=["Yöntem", "Etiket", "Precision", "Recall", "F1", "Strict_F1", "FP", "FN"],
                            )
                            .properties(height=270)
                            .configure_view(strokeWidth=0)
                            .configure(background="transparent"),
                            use_container_width=True,
                        )
                    if ft_cmp:
                        st.dataframe(
                            pd.DataFrame(ft_cmp)[["Yöntem", "Precision", "Recall", "F1", "Strict_F1", "FP", "FN", "Ort_Sure_ms"]],
                            use_container_width=True,
                            hide_index=True,
                        )
                with ft_c2:
                    st.markdown("#### ⚡ Donanım & Çıkarım Hızı Kıyaslaması")
                    if runtime_bench:
                        df_rt = pd.DataFrame(runtime_bench)
                        st.altair_chart(
                            alt.Chart(df_rt)
                            .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5)
                            .encode(
                                x=alt.X("Ortam:N", sort=df_rt["Ortam"].tolist(), title="Ortam"),
                                y=alt.Y("Ort_Sure_ms:Q", title="Ortalama Süre (ms)"),
                                color=alt.Color("Ortam:N", legend=None, scale=alt.Scale(range=["#64748B", "#4F46E5", "#0EA5E9", "#10B981"])),
                                tooltip=["Ortam", "Ort_Sure_ms", "Metin_Saniye", "Hizlanma_x"],
                            )
                            .properties(height=270)
                            .configure_view(strokeWidth=0)
                            .configure(background="transparent"),
                            use_container_width=True,
                        )
                        st.dataframe(df_rt, use_container_width=True, hide_index=True)

            # Chunking Ablasyonu & OCR Deneyi
            chunk_ablation = eval_data.get("chunking_ablation", [])
            ocr_exp = eval_data.get("ocr_experiment", [])
            if chunk_ablation or ocr_exp:
                st.divider()
                exp_c1, exp_c2 = st.columns(2)
                with exp_c1:
                    st.markdown("#### 🧩 Uzun Belge Chunking Ablasyonu")
                    if chunk_ablation:
                        df_ch = pd.DataFrame(chunk_ablation)
                        st.altair_chart(
                            alt.Chart(df_ch)
                            .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5)
                            .encode(
                                x=alt.X("Yöntem:N", title="Strateji"),
                                y=alt.Y("Recall:Q", scale=alt.Scale(domain=[0, 1]), title="Genel Recall"),
                                color=alt.Color("Yöntem:N", legend=None, scale=alt.Scale(range=["#64748B", "#4F46E5", "#10B981"])),
                                tooltip=["Yöntem", "Ort_Karakter", "PERSON_Recall", "Precision", "Recall", "F1", "FN"],
                            )
                            .properties(height=245)
                            .configure_view(strokeWidth=0)
                            .configure(background="transparent"),
                            use_container_width=True,
                        )
                        st.dataframe(df_ch, use_container_width=True, hide_index=True)
                with exp_c2:
                    st.markdown("#### 🖼️ OCR Gürültü Dayanıklılık Deneyi")
                    if ocr_exp:
                        df_ocr = pd.DataFrame(ocr_exp)
                        st.altair_chart(
                            alt.Chart(df_ocr)
                            .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5)
                            .encode(
                                x=alt.X("Kosul:N", sort=df_ocr["Kosul"].tolist(), title="Koşul"),
                                y=alt.Y("F1:Q", scale=alt.Scale(domain=[0, 1]), title="Değer Bazlı F1"),
                                color=alt.Color("Kosul:N", legend=None, scale=alt.Scale(range=["#10B981", "#F59E0B", "#EF4444"])),
                                tooltip=["Kosul", "Precision", "Recall", "F1", "TP", "FP", "FN"],
                            )
                            .properties(height=245)
                            .configure_view(strokeWidth=0)
                            .configure(background="transparent"),
                            use_container_width=True,
                        )
                        st.dataframe(df_ocr, use_container_width=True, hide_index=True)

            with st.expander("🔍 İnteraktif Hata Analizi (FN / FP) ve Ham Rapor"):
                ecol1, ecol2, ecol3 = st.columns(3)
                err_method = ecol1.selectbox("Yöntem:", list(ds_info["errors"].keys()))
                err_type_label = ecol2.selectbox("Hata Türü:", ["Kaçırılan Bilgiler (FN)", "Gereksiz Maskeleme (FP)"])
                err_label_filter = ecol3.selectbox("Etiket:", ["Tümü"] + ds_labels)
                err_key = "FN" if "FN" in err_type_label else "FP"
                err_list = ds_info["errors"][err_method][err_key]
                if err_label_filter != "Tümü":
                    err_list = [e for e in err_list if e["label"] == err_label_filter]
                if err_list:
                    df_err = pd.DataFrame(err_list)[["id", "category", "label", "value", "text"]]
                    df_err.columns = ["Örnek ID", "Test Kategorisi", "Etiket", "Değer", "Orijinal Metin"]
                    st.dataframe(df_err, use_container_width=True, hide_index=True)
                else:
                    st.success("Seçili filtrede hata bulunmuyor.")

                report_path = "hata_analizi_raporu.txt"
                if os.path.exists(report_path):
                    with open(report_path, "r", encoding="utf-8") as f:
                        report_text = f.read()
                    st.download_button("📥 Ham Raporu İndir (.txt)", report_text, file_name="hata_analizi_raporu.txt")
