"""Modern kurumsal SaaS tema CSS'i, sabit üst bar ve görsel arayüz bileşenleri."""

from __future__ import annotations

import html
from collections import Counter
from typing import Any

from core.config import KVKK_ARTICLE6_CATEGORIES
from core.masker import calculate_kvkk_risk

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

:root {
    --brand-primary: #4F46E5;
    --brand-secondary: #0EA5E9;
    --brand-emerald: #10B981;
    --bg-canvas: #F4F7FB;
    --bg-card: #FFFFFF;
    --text-main: #0F172A;
    --text-muted: #64748B;
    --border-soft: #E2E8F0;
    --sidebar-bg: linear-gradient(180deg, #0B1220 0%, #111C33 55%, #172542 100%);
}

html, body, [class*="css"] {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
}

/* Ana sayfa arka planı - yumuşak ışık geçişli inci tonu */
[data-testid="stAppViewContainer"] {
    background:
        radial-gradient(circle at 12% 8%, rgba(79, 70, 229, 0.08) 0%, transparent 38%),
        radial-gradient(circle at 90% 12%, rgba(14, 165, 233, 0.08) 0%, transparent 35%),
        radial-gradient(circle at 80% 88%, rgba(16, 185, 129, 0.06) 0%, transparent 40%),
        #F4F7FB !important;
    color: var(--text-main);
}

/* En üstteki Streamlit header barını şeffaf ve bulanıklıksız yap (sidebar açma butonu çalışmaya devam eder) */
[data-testid="stHeader"] {
    background: transparent !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    border-bottom: none !important;
    height: 2.4rem !important;
    pointer-events: none;
}

[data-testid="stHeader"] button,
[data-testid="stHeader"] [data-testid="stExpandSidebarButton"],
[data-testid="stHeader"] [data-testid="stToolbar"] {
    pointer-events: auto;
}

/* Yan menü kapalıyken sol üstte çıkan açma (>>) butonu */
[data-testid="stExpandSidebarButton"] button,
[data-testid="collapsedControl"] button {
    background: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 10px !important;
    box-shadow: 0 4px 12px rgba(15, 23, 42, 0.10) !important;
    color: #1E293B !important;
    transition: all 0.18s ease !important;
}

[data-testid="stExpandSidebarButton"] button span,
[data-testid="stExpandSidebarButton"] button svg,
[data-testid="collapsedControl"] button span,
[data-testid="collapsedControl"] button svg {
    color: #1E293B !important;
    fill: #1E293B !important;
}

[data-testid="stExpandSidebarButton"] button:hover,
[data-testid="collapsedControl"] button:hover {
    background: #EEF2FF !important;
    border-color: #4F46E5 !important;
    color: #4F46E5 !important;
}

[data-testid="stExpandSidebarButton"] button:hover span,
[data-testid="stExpandSidebarButton"] button:hover svg {
    color: #4F46E5 !important;
    fill: #4F46E5 !important;
}

/* Yan menü açıkken sağ üstteki kapatma (<<) butonu — koyu arka planda parlak beyaz ikon */
[data-testid="stSidebarHeader"] {
    padding-bottom: 0.2rem !important;
}

[data-testid="stSidebarCollapseButton"] button,
[data-testid="stSidebarHeader"] button {
    background: rgba(255, 255, 255, 0.12) !important;
    border: 1px solid rgba(148, 163, 184, 0.35) !important;
    border-radius: 10px !important;
    color: #F8FAFC !important;
    opacity: 1 !important;
    transition: all 0.18s ease !important;
}

[data-testid="stSidebarCollapseButton"] button span,
[data-testid="stSidebarCollapseButton"] button svg,
[data-testid="stSidebarCollapseButton"] button path,
[data-testid="stSidebarHeader"] button span,
[data-testid="stSidebarHeader"] button svg,
[data-testid="stSidebarHeader"] button path,
[data-testid="stSidebar"] [data-testid="stIconMaterial"] {
    color: #F8FAFC !important;
    fill: #F8FAFC !important;
    -webkit-text-fill-color: #F8FAFC !important;
}

[data-testid="stSidebarCollapseButton"] button:hover,
[data-testid="stSidebarHeader"] button:hover {
    background: rgba(79, 70, 229, 0.45) !important;
    border-color: #818CF8 !important;
    color: #FFFFFF !important;
}

.block-container {
    padding-top: 0.75rem !important;
    padding-bottom: 3rem !important;
    max-width: 1320px !important;
}

#MainMenu, footer,
[data-testid="stToolbar"],
[data-testid="stToolbarActions"],
[data-testid="stHeaderActionElements"],
[data-testid="stAppDeployButton"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"],
.stAppToolbar {
    display: none !important;
    visibility: hidden !important;
}

/* ================== SABİT (STICKY) ÜST BAR ================== */
[data-testid="stElementContainer"]:has(.kvkk-topbar) {
    position: sticky !important;
    top: 0.65rem !important;
    z-index: 95 !important;
    margin-bottom: 1rem !important;
}

.kvkk-topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 12px;
    background: rgba(255, 255, 255, 0.90);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
    border: 1px solid #E2E8F0;
    border-radius: 16px;
    padding: 10px 18px;
    box-shadow: 0 8px 24px rgba(15, 23, 42, 0.07);
}

.kvkk-topbar-left {
    display: flex;
    align-items: center;
    gap: 10px;
}

.kvkk-topbar-logo {
    width: 34px;
    height: 34px;
    border-radius: 10px;
    background: linear-gradient(135deg, #4F46E5 0%, #0EA5E9 100%);
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 4px 12px rgba(79, 70, 229, 0.30);
    flex-shrink: 0;
}

.kvkk-topbar-brand {
    font-size: 1.02rem;
    font-weight: 800;
    color: #0F172A;
    letter-spacing: -0.02em;
}

.kvkk-topbar-sep {
    color: #CBD5E1;
    font-weight: 500;
    margin: 0 2px;
}

.kvkk-topbar-page {
    font-size: 0.90rem;
    font-weight: 600;
    color: #4F46E5;
    background: #EEF2FF;
    padding: 3px 10px;
    border-radius: 999px;
}

.kvkk-topbar-right {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
}

.topbar-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 0.77rem;
    font-weight: 600;
    padding: 5px 11px;
    border-radius: 999px;
    border: 1px solid #E2E8F0;
    background: #F8FAFC;
    color: #334155;
    white-space: nowrap;
}

.topbar-chip-green {
    background: #ECFDF5;
    border-color: #A7F3D0;
    color: #065F46;
}

.topbar-chip-indigo {
    background: #EEF2FF;
    border-color: #C7D2FE;
    color: #3730A3;
}

.topbar-chip-amber {
    background: #FFFBEB;
    border-color: #FDE68A;
    color: #92400E;
}

.live-dot {
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: #10B981;
    box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.25);
    display: inline-block;
}

/* ================== YAN MENÜ (DARK NAVY SAAS — YÜKSEK KONTRAST) ================== */
[data-testid="stSidebar"] {
    background: var(--sidebar-bg) !important;
    border-right: 1px solid rgba(255, 255, 255, 0.08);
}

[data-testid="stSidebar"][aria-expanded="true"] {
    min-width: 276px !important;
    max-width: 300px !important;
}

[data-testid="stSidebar"][aria-expanded="false"] {
    min-width: 0px !important;
    width: 0px !important;
    max-width: 0px !important;
    margin-left: 0px !important;
    transform: translateX(-100%) !important;
    overflow: hidden !important;
    border-right: none !important;
    box-shadow: none !important;
}

[data-testid="stSidebar"] > div:first-child {
    padding-top: 0.9rem;
}

[data-testid="stSidebar"] h1,
[data-testid="stSidebar"] h2,
[data-testid="stSidebar"] h3,
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] .stMarkdown p,
[data-testid="stSidebar"] .stCaption {
    color: #E2E8F0 !important;
}

[data-testid="stSidebar"] hr {
    border-color: rgba(148, 163, 184, 0.20) !important;
    margin: 0.8rem 0 !important;
}

/* Yan menü pasif (secondary) butonları — KOYU ARKA PLAN + PARLAK AÇIK YAZI */
[data-testid="stSidebar"] .stButton > button,
[data-testid="stSidebar"] .stButton > button[kind="secondary"],
[data-testid="stSidebar"] .stButton > button[data-testid="stBaseButton-secondary"] {
    width: 100% !important;
    text-align: left !important;
    justify-content: flex-start !important;
    background: rgba(255, 255, 255, 0.08) !important;
    color: #F8FAFC !important;
    border: 1px solid rgba(148, 163, 184, 0.22) !important;
    border-radius: 10px !important;
    padding: 0.54rem 0.82rem !important;
    font-weight: 600 !important;
    font-size: 0.88rem !important;
    white-space: nowrap !important;
    transition: all 0.18s ease !important;
    margin-bottom: 3px !important;
}

[data-testid="stSidebar"] .stButton > button p,
[data-testid="stSidebar"] .stButton > button span,
[data-testid="stSidebar"] .stButton > button div {
    color: #F8FAFC !important;
    font-weight: 600 !important;
    font-size: 0.88rem !important;
    white-space: nowrap !important;
}

[data-testid="stSidebar"] .stButton > button:hover,
[data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover,
[data-testid="stSidebar"] .stButton > button[data-testid="stBaseButton-secondary"]:hover {
    background: rgba(99, 102, 241, 0.28) !important;
    border-color: rgba(129, 140, 248, 0.60) !important;
    color: #FFFFFF !important;
    transform: translateX(2px);
}

[data-testid="stSidebar"] .stButton > button:hover p,
[data-testid="stSidebar"] .stButton > button:hover span {
    color: #FFFFFF !important;
}

/* Yan menü aktif (primary) butonu */
[data-testid="stSidebar"] .stButton > button[kind="primary"],
[data-testid="stSidebar"] .stButton > button[data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, #4F46E5 0%, #2563EB 100%) !important;
    color: #FFFFFF !important;
    border: 1px solid rgba(199, 210, 254, 0.50) !important;
    box-shadow: 0 6px 18px rgba(79, 70, 229, 0.42) !important;
}

[data-testid="stSidebar"] .stButton > button[kind="primary"] p,
[data-testid="stSidebar"] .stButton > button[kind="primary"] span,
[data-testid="stSidebar"] .stButton > button[data-testid="stBaseButton-primary"] p,
[data-testid="stSidebar"] .stButton > button[data-testid="stBaseButton-primary"] span {
    color: #FFFFFF !important;
    font-weight: 700 !important;
}

/* Yan menü expander ve inputlar */
[data-testid="stSidebar"] [data-testid="stExpander"] {
    background: rgba(255, 255, 255, 0.05) !important;
    border: 1px solid rgba(148, 163, 184, 0.22) !important;
    border-radius: 12px !important;
    margin-bottom: 0.5rem !important;
}

[data-testid="stSidebar"] [data-testid="stExpander"] summary,
[data-testid="stSidebar"] [data-testid="stExpander"] summary p {
    color: #F8FAFC !important;
    font-weight: 600 !important;
    font-size: 0.86rem !important;
}

[data-testid="stSidebar"] [data-baseweb="select"] > div,
[data-testid="stSidebar"] [data-baseweb="base-input"],
[data-testid="stSidebar"] [data-baseweb="textarea"],
[data-testid="stSidebar"] input,
[data-testid="stSidebar"] textarea {
    background-color: #0F172A !important;
    color: #F8FAFC !important;
    -webkit-text-fill-color: #F8FAFC !important;
    caret-color: #FFFFFF !important;
    border-color: rgba(148, 163, 184, 0.42) !important;
    border-radius: 8px !important;
}

[data-testid="stSidebar"] input::placeholder,
[data-testid="stSidebar"] textarea::placeholder {
    color: #94A3B8 !important;
    -webkit-text-fill-color: #94A3B8 !important;
    opacity: 1 !important;
}

[data-testid="stSidebar"] [data-baseweb="select"] svg,
[data-testid="stSidebar"] [data-baseweb="base-input"] svg {
    fill: #CBD5E1 !important;
    color: #CBD5E1 !important;
}

[data-testid="stSidebar"] [data-baseweb="select"] span,
[data-testid="stSidebar"] [data-baseweb="select"] div {
    color: #F8FAFC !important;
}

[data-testid="stSidebar"] [data-testid="stCheckbox"] label span,
[data-testid="stSidebar"] [data-testid="stCheckbox"] p {
    color: #E2E8F0 !important;
}

/* ================== ANA İÇERİK BUTONLARI (YAN MENÜDEN İZOLE!) ================== */
[data-testid="stMain"] .stButton > button[kind="primary"],
[data-testid="stMain"] .stButton > button[data-testid="stBaseButton-primary"],
[data-testid="stMain"] .stDownloadButton > button[kind="primary"],
[data-testid="stMain"] .stDownloadButton > button[data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, #4F46E5 0%, #2563EB 100%) !important;
    color: #FFFFFF !important;
    border: none !important;
    border-radius: 10px !important;
    padding: 0.56rem 1.2rem !important;
    font-weight: 600 !important;
    box-shadow: 0 6px 18px rgba(79, 70, 229, 0.24) !important;
    transition: all 0.2s ease !important;
}

[data-testid="stMain"] .stButton > button[kind="primary"] p,
[data-testid="stMain"] .stButton > button[data-testid="stBaseButton-primary"] p,
[data-testid="stMain"] .stDownloadButton > button[kind="primary"] p,
[data-testid="stMain"] .stDownloadButton > button[data-testid="stBaseButton-primary"] p {
    color: #FFFFFF !important;
}

[data-testid="stMain"] .stButton > button[kind="primary"]:hover,
[data-testid="stMain"] .stButton > button[data-testid="stBaseButton-primary"]:hover,
[data-testid="stMain"] .stDownloadButton > button[kind="primary"]:hover,
[data-testid="stMain"] .stDownloadButton > button[data-testid="stBaseButton-primary"]:hover {
    transform: translateY(-1px);
    box-shadow: 0 10px 22px rgba(79, 70, 229, 0.34) !important;
}

[data-testid="stMain"] .stButton > button[kind="secondary"],
[data-testid="stMain"] .stButton > button[data-testid="stBaseButton-secondary"],
[data-testid="stMain"] .stDownloadButton > button[kind="secondary"],
[data-testid="stMain"] .stDownloadButton > button[data-testid="stBaseButton-secondary"] {
    background: #FFFFFF !important;
    color: #1E293B !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 10px !important;
    font-weight: 600 !important;
    transition: all 0.18s ease !important;
}

[data-testid="stMain"] .stButton > button[kind="secondary"] p,
[data-testid="stMain"] .stButton > button[data-testid="stBaseButton-secondary"] p,
[data-testid="stMain"] .stDownloadButton > button[kind="secondary"] p,
[data-testid="stMain"] .stDownloadButton > button[data-testid="stBaseButton-secondary"] p {
    color: #1E293B !important;
}

[data-testid="stMain"] .stButton > button[kind="secondary"]:hover,
[data-testid="stMain"] .stButton > button[data-testid="stBaseButton-secondary"]:hover,
[data-testid="stMain"] .stDownloadButton > button[kind="secondary"]:hover,
[data-testid="stMain"] .stDownloadButton > button[data-testid="stBaseButton-secondary"]:hover {
    border-color: #4F46E5 !important;
    color: #4F46E5 !important;
    background: #EEF2FF !important;
    transform: translateY(-1px);
}

[data-testid="stMain"] .stButton > button[kind="secondary"]:hover p,
[data-testid="stMain"] .stButton > button[data-testid="stBaseButton-secondary"]:hover p,
[data-testid="stMain"] .stDownloadButton > button[kind="secondary"]:hover p,
[data-testid="stMain"] .stDownloadButton > button[data-testid="stBaseButton-secondary"]:hover p {
    color: #4F46E5 !important;
}

/* Metrik kartları */
[data-testid="stMetric"] {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    padding: 14px 18px !important;
    box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
}

[data-testid="stMetricLabel"] {
    color: #64748B !important;
    font-weight: 600 !important;
    font-size: 0.82rem !important;
}

[data-testid="stMetricValue"] {
    color: #0F172A !important;
    font-weight: 800 !important;
}

/* Dosya yükleme alanı */
[data-testid="stFileUploaderDropzone"] {
    background: #FFFFFF !important;
    border: 2px dashed #C7D2FE !important;
    border-radius: 16px !important;
    padding: 1.4rem !important;
    transition: border-color 0.2s ease, background 0.2s ease;
}

[data-testid="stFileUploaderDropzone"]:hover {
    border-color: #4F46E5 !important;
    background: #F8FAFF !important;
}

/* Text area ve input alanları (ana içerik) */
[data-testid="stMain"] .stTextArea textarea,
[data-testid="stMain"] .stTextInput input {
    background: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    border-radius: 12px !important;
    color: #0F172A !important;
}

[data-testid="stMain"] .stTextArea textarea:focus,
[data-testid="stMain"] .stTextInput input:focus {
    border-color: #4F46E5 !important;
    box-shadow: 0 0 0 3px rgba(79, 70, 229, 0.12) !important;
}

/* Expander kartları (ana içerik) */
[data-testid="stMain"] [data-testid="stExpander"] {
    background: #FFFFFF !important;
    border: 1px solid #E2E8F0 !important;
    border-radius: 14px !important;
    box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
}

/* Alt sekmeler */
.stTabs [data-baseweb="tab-list"] {
    gap: 8px;
    background: #FFFFFF;
    padding: 6px;
    border-radius: 12px;
    border: 1px solid #E2E8F0;
}

.stTabs [data-baseweb="tab"] {
    border-radius: 8px !important;
    font-weight: 600 !important;
    color: #475569 !important;
    padding: 8px 16px !important;
}

.stTabs [aria-selected="true"] {
    background: #EEF2FF !important;
    color: #4F46E5 !important;
}

/* Özel bileşen sınıfları */
.sidebar-section-label {
    font-size: 0.70rem;
    font-weight: 700;
    letter-spacing: 0.09em;
    text-transform: uppercase;
    color: #94A3B8 !important;
    margin: 0.8rem 0 0.35rem 0.2rem;
}

.hero-banner {
    background: linear-gradient(125deg, #0F172A 0%, #1E3A8A 52%, #0284C7 100%);
    border-radius: 20px;
    padding: 24px 28px;
    color: #FFFFFF;
    box-shadow: 0 14px 34px rgba(15, 23, 42, 0.14);
    margin-bottom: 1.25rem;
    position: relative;
    overflow: hidden;
}

.hero-banner::after {
    content: "";
    position: absolute;
    right: -40px;
    top: -40px;
    width: 220px;
    height: 220px;
    background: radial-gradient(circle, rgba(255,255,255,0.16) 0%, transparent 70%);
    pointer-events: none;
}

.hero-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: rgba(255, 255, 255, 0.14);
    border: 1px solid rgba(255, 255, 255, 0.22);
    color: #E0F2FE;
    padding: 4px 12px;
    border-radius: 999px;
    font-size: 0.76rem;
    font-weight: 600;
    margin-bottom: 10px;
}

.hero-title {
    font-size: 1.68rem;
    font-weight: 800;
    margin: 0 0 6px 0;
    letter-spacing: -0.02em;
    color: #FFFFFF;
}

.hero-subtitle {
    font-size: 0.94rem;
    color: #DBEAFE;
    margin: 0;
    max-width: 780px;
    line-height: 1.55;
}

.feature-card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 16px;
    padding: 20px 22px;
    box-shadow: 0 6px 20px rgba(15, 23, 42, 0.04);
    transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
    min-height: 152px;
    margin-bottom: 10px;
}

.feature-card:hover {
    transform: translateY(-2px);
    box-shadow: 0 12px 26px rgba(79, 70, 229, 0.10);
    border-color: #C7D2FE;
}

.feature-icon {
    width: 42px;
    height: 42px;
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.25rem;
    margin-bottom: 12px;
}

.feature-title {
    font-size: 1.04rem;
    font-weight: 700;
    color: #0F172A;
    margin: 0 0 6px 0;
}

.feature-desc {
    font-size: 0.86rem;
    color: #64748B;
    line-height: 1.5;
    margin: 0;
}

.step-strip {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 14px;
    margin: 0.8rem 0 1.4rem 0;
}

.step-box {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    padding: 14px 18px;
    display: flex;
    align-items: flex-start;
    gap: 12px;
}

.step-num {
    width: 30px;
    height: 30px;
    min-width: 30px;
    border-radius: 999px;
    background: linear-gradient(135deg, #4F46E5, #0EA5E9);
    color: #FFFFFF;
    font-weight: 800;
    font-size: 0.86rem;
    display: flex;
    align-items: center;
    justify-content: center;
}

.surface-card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 16px;
    padding: 18px 20px;
    box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04);
    margin-bottom: 14px;
}
</style>
"""


def _compact_html(raw: str) -> str:
    """Markdown'ın 4+ boşluklu satırları kod bloğu sanmasını önlemek için HTML'i sıkıştırır."""
    return "".join(line.strip() for line in raw.splitlines() if line.strip())


def render_sticky_topbar(
    current_page_label: str,
    preset_label: str,
    category_count: int,
    encrypted_mode: bool = False,
    gpu_active: bool = False,
    user_label: str | None = None,
) -> str:
    """Sayfa kaydırılırken üstte sabit kalan kurumsal KVKK Kalkanı üst barı."""
    vault_chip = (
        '<span class="topbar-chip topbar-chip-amber">🔐 Şifreli Kasa</span>'
        if encrypted_mode
        else ""
    )
    hw_chip = (
        '<span class="topbar-chip topbar-chip-indigo">⚡ GPU Aktif</span>'
        if gpu_active
        else '<span class="topbar-chip">💻 Yerel CPU</span>'
    )
    user_chip = (
        f'<span class="topbar-chip">👤 {html.escape(user_label)}</span>'
        if user_label
        else ""
    )
    return _compact_html(
        f"""
        <div class="kvkk-topbar">
            <div class="kvkk-topbar-left">
                <div class="kvkk-topbar-logo">
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
                        <path d="M12 2L4 5.5V11.5C4 16.8 7.4 21.6 12 23C16.6 21.6 20 16.8 20 11.5V5.5L12 2Z"
                              stroke="white" stroke-width="2" stroke-linejoin="round" fill="rgba(255,255,255,0.18)"/>
                        <path d="M9 12.2L11 14.2L15.5 9.7" stroke="white" stroke-width="2.2"
                              stroke-linecap="round" stroke-linejoin="round"/>
                    </svg>
                </div>
                <span class="kvkk-topbar-brand">KVKK Kalkanı</span>
                <span class="kvkk-topbar-sep">/</span>
                <span class="kvkk-topbar-page">{html.escape(current_page_label)}</span>
            </div>
            <div class="kvkk-topbar-right">
                {user_chip}
                <span class="topbar-chip">{html.escape(preset_label)}</span>
                <span class="topbar-chip">🛡️ {category_count} Kategori</span>
                {hw_chip}
                {vault_chip}
                <span class="topbar-chip topbar-chip-green">
                    <span class="live-dot"></span> %100 Yerel • KVKK 6698
                </span>
            </div>
        </div>
        """
    )


def render_sidebar_brand() -> str:
    """Yan menünün en üstü için kurumsal kalkan logolu marka bloğu."""
    return _compact_html(
        """
        <div style="display:flex; align-items:center; gap:12px; padding:4px 4px 10px 4px;">
            <div style="width:40px; height:40px; border-radius:12px;
                        background:linear-gradient(135deg, #4F46E5 0%, #0EA5E9 100%);
                        display:flex; align-items:center; justify-content:center;
                        box-shadow:0 6px 18px rgba(79,70,229,0.42); flex-shrink:0;">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
                    <path d="M12 2L4 5.5V11.5C4 16.8 7.4 21.6 12 23C16.6 21.6 20 16.8 20 11.5V5.5L12 2Z"
                          stroke="white" stroke-width="2" stroke-linejoin="round" fill="rgba(255,255,255,0.16)"/>
                    <path d="M9 12.2L11 14.2L15.5 9.7" stroke="white" stroke-width="2.2"
                          stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
            </div>
            <div>
                <div style="font-size:1.08rem; font-weight:800; color:#FFFFFF; letter-spacing:-0.01em; line-height:1.15;">
                    KVKK Kalkanı
                </div>
                <div style="font-size:0.73rem; color:#94A3B8; font-weight:500;">
                    Akıllı Gizlilik Platformu
                </div>
            </div>
        </div>
        """
    )


def render_page_hero(badge: str, title: str, subtitle: str, badges_right: list[str] | None = None) -> str:
    """Sayfa üstünde temiz, okunaklı, kurumsal gradient başlık kartı."""
    pills = ""
    if badges_right:
        pill_items = "".join(
            f'<span style="background:rgba(255,255,255,0.14); border:1px solid rgba(255,255,255,0.20); '
            f'padding:4px 11px; border-radius:999px; font-size:0.76rem; color:#F1F5F9; font-weight:600;">'
            f'{html.escape(b)}</span>'
            for b in badges_right
        )
        pills = f'<div style="display:flex; flex-wrap:wrap; gap:8px; margin-top:14px;">{pill_items}</div>'

    return (
        f'<div class="hero-banner">'
        f'<div class="hero-pill">{html.escape(badge)}</div>'
        f'<h1 class="hero-title">{html.escape(title)}</h1>'
        f'<p class="hero-subtitle">{html.escape(subtitle)}</p>'
        f"{pills}"
        f"</div>"
    )


def render_modern_risk_card(entities: list[dict[str, Any]]) -> str:
    """Görsel ilerleme çubuklu modern KVKK Risk Kartı."""
    score, level, fg, bg = calculate_kvkk_risk(entities)
    counts = Counter(e["label"] for e in entities)
    has_art6 = any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in entities)

    bar_color = "#16A34A" if score == 0 else "#3B82F6" if score < 25 else "#F59E0B" if score < 50 else "#EA580C" if score < 75 else "#DC2626"
    art6_pill = (
        '<span style="background:#991B1B; color:#FFF; padding:3px 10px; border-radius:999px; '
        'font-size:0.74rem; font-weight:700; margin-left:8px;">KVKK Madde 6 • Özel Nitelikli Veri</span>'
        if has_art6
        else ""
    )

    chips = "".join(
        f'<span style="background:{bg}; color:{fg}; border:1px solid {fg}2A; padding:3px 9px; '
        f'border-radius:999px; font-size:0.76rem; font-weight:600;">{html.escape(k)}: {v}</span>'
        for k, v in sorted(counts.items())
    )
    if not chips:
        chips = '<span style="color:#166534; font-size:0.84rem; font-weight:600;">Kişisel veri tespit edilmedi — belge paylaşıma hazır.</span>'

    return _compact_html(
        f"""
        <div class="surface-card" style="border-left:5px solid {bar_color};">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
                <div>
                    <span style="font-size:0.78rem; text-transform:uppercase; letter-spacing:0.06em; color:#64748B; font-weight:700;">
                        KVKK Risk Analizi
                    </span>
                    <div style="font-size:1.18rem; font-weight:800; color:{fg}; margin-top:2px;">
                        {html.escape(level)}{art6_pill}
                    </div>
                </div>
                <div style="text-align:right;">
                    <span style="font-size:1.6rem; font-weight:800; color:{bar_color};">{score}</span>
                    <span style="font-size:0.88rem; color:#64748B; font-weight:600;"> / 100</span>
                </div>
            </div>
            <div style="background:#E2E8F0; height:8px; border-radius:999px; overflow:hidden; margin:12px 0;">
                <div style="width:{score}%; height:100%; background:{bar_color}; border-radius:999px; transition:width 0.4s ease;"></div>
            </div>
            <div style="display:flex; flex-wrap:wrap; gap:6px; align-items:center;">{chips}</div>
        </div>
        """
    )


def render_feature_card(icon: str, icon_bg: str, title: str, desc: str) -> str:
    """Ana sayfa için modern özellik kartı."""
    return _compact_html(
        f"""
        <div class="feature-card">
            <div class="feature-icon" style="background:{icon_bg};">{icon}</div>
            <div class="feature-title">{html.escape(title)}</div>
            <div class="feature-desc">{html.escape(desc)}</div>
        </div>
        """
    )


def render_workflow_steps() -> str:
    """Müşteriye süreci 3 basit adımda anlatan görsel şerit."""
    return _compact_html(
        """
        <div class="step-strip">
            <div class="step-box">
                <div class="step-num">1</div>
                <div>
                    <div style="font-weight:700; color:#0F172A; font-size:0.92rem;">Belgenizi Yükleyin</div>
                    <div style="color:#64748B; font-size:0.81rem; margin-top:2px;">Word, PDF, görsel, Excel ya da düz metin bırakın.</div>
                </div>
            </div>
            <div class="step-box">
                <div class="step-num">2</div>
                <div>
                    <div style="font-weight:700; color:#0F172A; font-size:0.92rem;">Kontrol Edip Onaylayın</div>
                    <div style="color:#64748B; font-size:0.81rem; margin-top:2px;">Renkli vurgularla gizlenecek verileri tek tıkla düzenleyin.</div>
                </div>
            </div>
            <div class="step-box">
                <div class="step-num">3</div>
                <div>
                    <div style="font-weight:700; color:#0F172A; font-size:0.92rem;">Güvenle İndirin</div>
                    <div style="color:#64748B; font-size:0.81rem; margin-top:2px;">Maskeli belgeyi, şifreli anahtarı ve KVKK PDF sertifikasını alın.</div>
                </div>
            </div>
        </div>
        """
    )
