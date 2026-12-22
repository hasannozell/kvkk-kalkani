"""TÜBİTAK 2209-A Sonuç Raporu için evaluation_results.json verilerinden 300 DPI grafikler üretir."""

from __future__ import annotations

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

OUT_DIR = "report_assets"
os.makedirs(OUT_DIR, exist_ok=True)

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.5,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.5,
    "axes.edgecolor": "#CBD5E1",
    "axes.linewidth": 0.8,
    "grid.color": "#E2E8F0",
    "grid.linestyle": "--",
    "grid.alpha": 0.8,
    "figure.facecolor": "#FFFFFF",
    "axes.facecolor": "#FFFFFF",
})

PALETTE = {
    "Regex": "#64748B",
    "Türkçe BERT": "#F59E0B",
    "BERT + Regex": "#D97706",
    "GLiNER": "#4F46E5",
    "Hibrit": "#10B981",
}


def load_eval():
    with open("evaluation_results.json", "r", encoding="utf-8") as f:
        return json.load(f)


def fig1_methods_comparison(data: dict):
    ds_order = [
        ("Türkçe Sentetik KVKK", "TR Sentetik\n(100 metin, 4 etk.)"),
        ("Türkçe Zorlayıcı (Edge-Case)", "TR Edge-Case\n(25 metin, 4 etk.)"),
        ("Türkçe Gerçekçi Kurumsal (8 Kategori)", "TR Gerçekçi\n(60 metin, 8 etk.)"),
        ("İngilizce AI4Privacy (Birleştirilmiş)", "EN AI4Privacy\n(100 metin, 4 etk.)"),
    ]
    methods = ["Regex", "Türkçe BERT", "BERT + Regex", "GLiNER", "Hibrit"]

    fig, axes = plt.subplots(1, 2, figsize=(12.2, 4.5), sharey=True)
    x = np.arange(len(ds_order))
    width = 0.155

    for ax, metric_key, title in [
        (axes[0], "F1", "Esnek (Overlap) Genel F1-Skoru"),
        (axes[1], "Strict_F1", "Katı (Exact Span) Genel F1-Skoru"),
    ]:
        for mi, m in enumerate(methods):
            vals = []
            for ds_key, _ in ds_order:
                rows = data["datasets"][ds_key]["metrics"]
                row = [r for r in rows if r["Yöntem"] == m and r["Etiket"] == "GENEL"][0]
                vals.append(row[metric_key])
            offset = (mi - (len(methods) - 1) / 2) * width
            bars = ax.bar(x + offset, vals, width=width * 0.92, label=m, color=PALETTE[m], edgecolor="none")
            for b, v in zip(bars, vals):
                ax.text(
                    b.get_x() + b.get_width() / 2,
                    v + 0.015,
                    f"{v:.2f}",
                    ha="center",
                    va="bottom",
                    fontsize=6.8,
                    fontweight="bold",
                    color="#1E293B",
                    rotation=90 if v > 0.1 else 0,
                )

        ax.set_title(title, pad=12, color="#0F172A")
        ax.set_xticks(x)
        ax.set_xticklabels([lbl for _, lbl in ds_order], fontsize=8.5)
        ax.set_ylim(0, 1.15)
        ax.grid(axis="y", zorder=0)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    axes[0].set_ylabel("F1-Skoru (0.00 – 1.00)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=5, frameon=False, bbox_to_anchor=(0.5, 1.02), fontsize=9)
    plt.tight_layout(rect=[0, 0, 1, 0.93])
    plt.savefig(os.path.join(OUT_DIR, "fig1_methods_comparison.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def fig2_finetuning_comparison(data: dict):
    per_lbl = data.get("finetuning_per_label", [])
    labels = ["PERSON", "PHONE", "EMAIL", "ID", "IBAN", "CREDIT_CARD", "LOCATION", "DATE_OF_BIRTH"]
    zs_f1 = [next(r["F1"] for r in per_lbl if r["Yöntem"] == "GLiNER (Zero-Shot)" and r["Etiket"] == l) for l in labels]
    ft_f1 = [next(r["F1"] for r in per_lbl if r["Yöntem"] == "GLiNER (Fine-Tuned TR)" and r["Etiket"] == l) for l in labels]

    # Hibrit (Zero-Shot) referans çizgisi değerleri
    real_rows = data["datasets"]["Türkçe Gerçekçi Kurumsal (8 Kategori)"]["metrics"]
    hyb_f1 = [next(r["F1"] for r in real_rows if r["Yöntem"] == "Hibrit" and r["Etiket"] == l) for l in labels]

    fig, ax = plt.subplots(figsize=(10.5, 4.3))
    x = np.arange(len(labels))
    w = 0.27

    b1 = ax.bar(x - w, zs_f1, width=w * 0.92, label="GLiNER (Zero-Shot)", color="#4F46E5")
    b2 = ax.bar(x, ft_f1, width=w * 0.92, label="GLiNER (Fine-Tuned TR KVKK)", color="#0EA5E9")
    b3 = ax.bar(x + w, hyb_f1, width=w * 0.92, label="Hibrit (Regex + GLiNER)", color="#10B981")

    for bars in (b1, b2, b3):
        for b in bars:
            v = b.get_height()
            ax.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.2f}", ha="center", va="bottom", fontsize=7.5, fontweight="bold")

    ax.set_title("Türkçe Gerçekçi Benchmark (8 Kategori) — Zero-Shot vs. Fine-Tuned GLiNER vs. Hibrit", pad=12, color="#0F172A")
    ax.set_ylabel("F1-Skoru")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5, rotation=14)
    ax.set_ylim(0, 1.13)
    ax.grid(axis="y")
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 1.01))
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "fig2_finetuning_comparison.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def fig3_threshold_analysis(data: dict):
    th_rows = data.get("threshold_analysis", [])
    en_hyb = [r for r in th_rows if r["Veri_Seti"] == "İngilizce AI4Privacy (Birleştirilmiş)" and r["Yöntem"] == "Hibrit"]
    tr_hyb = [r for r in th_rows if r["Veri_Seti"] == "Türkçe Gerçekçi Kurumsal (8 Kategori)" and r["Yöntem"] == "Hibrit"]

    fig, axes = plt.subplots(1, 2, figsize=(11.2, 4.1))

    # Sol: AI4Privacy Precision / Recall / F1 / Strict_F1
    ths = [r["Eşik"] for r in en_hyb]
    axes[0].plot(ths, [r["Precision"] for r in en_hyb], marker="o", lw=2.2, label="Precision", color="#2563EB")
    axes[0].plot(ths, [r["Recall"] for r in en_hyb], marker="s", lw=2.2, label="Recall", color="#F59E0B")
    axes[0].plot(ths, [r["F1"] for r in en_hyb], marker="^", lw=2.4, label="Esnek F1", color="#10B981")
    axes[0].plot(ths, [r["Strict_F1"] for r in en_hyb], marker="D", lw=2.0, ls="--", label="Katı (Exact) F1", color="#7C3AED")
    axes[0].set_title("AI4Privacy (Hibrit) — Eşik Değerine Göre Metrikler", color="#0F172A")
    axes[0].set_xlabel("GLiNER Güven Eşiği (Threshold)")
    axes[0].set_ylabel("Skor")
    axes[0].set_ylim(0.70, 1.02)
    axes[0].set_xticks(ths)
    axes[0].grid(True)
    axes[0].spines["top"].set_visible(False)
    axes[0].spines["right"].set_visible(False)
    axes[0].legend(frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=8)

    # Sağ: FP (Gereksiz Maskeleme) vs FN (Kaçırılan) AI4Privacy + TR Gerçekçi
    x = np.arange(len(ths))
    w = 0.28
    b_fp = axes[1].bar(x - w / 2, [r["FP"] for r in en_hyb], width=w, label="AI4Privacy FP (Gereksiz)", color="#EF4444")
    b_fn = axes[1].bar(x + w / 2, [r["FN"] for r in en_hyb], width=w, label="AI4Privacy FN (Kaçırılan)", color="#6366F1")
    axes[1].plot(x, [r["FP"] for r in tr_hyb], marker="o", lw=2.0, color="#10B981", label="TR Gerçekçi FP")

    for bars in (b_fp, b_fn):
        for b in bars:
            v = int(b.get_height())
            axes[1].text(b.get_x() + b.get_width() / 2, v + 0.6, str(v), ha="center", va="bottom", fontsize=8, fontweight="bold")

    axes[1].set_title("Eşik Değerine Göre Hata Sayıları (FP vs. FN)", color="#0F172A")
    axes[1].set_xlabel("GLiNER Güven Eşiği (Threshold)")
    axes[1].set_ylabel("Hata Adedi")
    axes[1].set_xticks(x)
    axes[1].set_xticklabels([f"{t:.2f}" for t in ths])
    axes[1].set_ylim(0, 34)
    axes[1].grid(axis="y")
    axes[1].set_axisbelow(True)
    axes[1].spines["top"].set_visible(False)
    axes[1].spines["right"].set_visible(False)
    axes[1].legend(frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=8)

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "fig3_threshold_analysis.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def fig4_chunking_and_ocr(data: dict):
    ch_rows = data.get("chunking_ablation", [])
    ocr_rows = data.get("ocr_experiment", [])

    fig, axes = plt.subplots(1, 2, figsize=(11.2, 4.0))

    # Sol: Chunking Ablasyonu
    ch_labels = ["GLiNER\n(Tek Geçiş)", "GLiNER\n(Chunking)", "Hibrit\n(Regex+Chunk)"]
    x1 = np.arange(len(ch_rows))
    w = 0.25
    b_pr = axes[0].bar(x1 - w, [r["PERSON_Recall"] for r in ch_rows], width=w, label="PERSON Recall", color="#0EA5E9")
    b_rec = axes[0].bar(x1, [r["Recall"] for r in ch_rows], width=w, label="Genel Recall", color="#4F46E5")
    b_f1 = axes[0].bar(x1 + w, [r["F1"] for r in ch_rows], width=w, label="Genel F1", color="#10B981")
    for bars in (b_pr, b_rec, b_f1):
        for b in bars:
            v = b.get_height()
            axes[0].text(b.get_x() + b.get_width() / 2, v + 0.02, f"{v:.2f}", ha="center", va="bottom", fontsize=7.8, fontweight="bold")
    axes[0].set_title("Uzun Belge Chunking Ablasyonu (Ort. 4.610 krk)", color="#0F172A")
    axes[0].set_xticks(x1)
    axes[0].set_xticklabels(ch_labels, fontsize=8.5)
    axes[0].set_ylim(0, 1.15)
    axes[0].set_ylabel("Skor")
    axes[0].grid(axis="y")
    axes[0].set_axisbelow(True)
    axes[0].spines["top"].set_visible(False)
    axes[0].spines["right"].set_visible(False)
    axes[0].legend(frameon=False, fontsize=8, loc="upper left")

    # Sağ: OCR Gürültü Dayanıklılık
    ocr_labels = ["Dijital Metin\n(%0 Gürültü)", "Hafif OCR\nGürültüsü", "Yüksek OCR\nGürültüsü"]
    x2 = np.arange(len(ocr_rows))
    bp = axes[1].bar(x2 - w, [r["Precision"] for r in ocr_rows], width=w, label="Precision", color="#2563EB")
    br = axes[1].bar(x2, [r["Recall"] for r in ocr_rows], width=w, label="Recall", color="#F59E0B")
    bf = axes[1].bar(x2 + w, [r["F1"] for r in ocr_rows], width=w, label="Değer Bazlı F1", color="#10B981")
    for bars in (bp, br, bf):
        for b in bars:
            v = b.get_height()
            axes[1].text(b.get_x() + b.get_width() / 2, v + 0.02, f"{v:.2f}", ha="center", va="bottom", fontsize=7.8, fontweight="bold")
    axes[1].set_title("OCR Karakter Gürültüsü Altında PII Dayanıklılığı", color="#0F172A")
    axes[1].set_xticks(x2)
    axes[1].set_xticklabels(ocr_labels, fontsize=8.5)
    axes[1].set_ylim(0, 1.15)
    axes[1].set_ylabel("Skor")
    axes[1].grid(axis="y")
    axes[1].set_axisbelow(True)
    axes[1].spines["top"].set_visible(False)
    axes[1].spines["right"].set_visible(False)
    axes[1].legend(frameon=False, fontsize=8, loc="upper right")

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "fig4_chunking_and_ocr.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def fig5_runtime_speed(data: dict):
    rt_rows = data.get("runtime_benchmark", [])
    real_rows = data["datasets"]["Türkçe Gerçekçi Kurumsal (8 Kategori)"]["metrics"]
    method_speeds = [
        (m, next(r["Ort_Sure_ms"] for r in real_rows if r["Yöntem"] == m and r["Etiket"] == "GENEL"))
        for m in ["Regex", "Türkçe BERT", "BERT + Regex", "GLiNER", "Hibrit"]
    ]

    fig, axes = plt.subplots(1, 2, figsize=(11.2, 3.8))

    # Sol: Donanım hızlanması
    rt_labels = ["PyTorch CPU\n(FP32)", "GPU FP32\n(RTX 4070)", "GPU AMP\n(FP16)"]
    rt_ms = [r["Ort_Sure_ms"] for r in rt_rows]
    rt_spd = [r["Hizlanma_x"] for r in rt_rows]
    bars = axes[0].bar(rt_labels, rt_ms, color=["#64748B", "#10B981", "#4F46E5"], width=0.52)
    for b, ms, sp in zip(bars, rt_ms, rt_spd):
        axes[0].text(b.get_x() + b.get_width() / 2, ms + 6, f"{ms:.1f} ms\n({sp:.2f}x)", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
    axes[0].set_title("GLiNER Donanım Çıkarım Hızı (CPU vs. GPU)", color="#0F172A")
    axes[0].set_ylabel("Ortalama Süre (ms / metin)")
    axes[0].set_ylim(0, max(rt_ms) * 1.25)
    axes[0].grid(axis="y")
    axes[0].set_axisbelow(True)
    axes[0].spines["top"].set_visible(False)
    axes[0].spines["right"].set_visible(False)

    # Sağ: Yöntem bazlı gecikme
    m_names = [m for m, _ in method_speeds]
    m_vals = [v for _, v in method_speeds]
    bars2 = axes[1].bar(m_names, m_vals, color=[PALETTE[m] for m in m_names], width=0.55)
    for b, v in zip(bars2, m_vals):
        axes[1].text(b.get_x() + b.get_width() / 2, v + 0.6, f"{v:.2f} ms", ha="center", va="bottom", fontsize=8.2, fontweight="bold")
    axes[1].set_title("Yöntem Bazlı Ortalama İşlem Gecikmesi (TR Gerçekçi)", color="#0F172A")
    axes[1].set_ylabel("Ortalama Süre (ms / metin)")
    axes[1].set_ylim(0, max(m_vals) * 1.22)
    axes[1].tick_params(axis="x", labelsize=8.3)
    axes[1].grid(axis="y")
    axes[1].set_axisbelow(True)
    axes[1].spines["top"].set_visible(False)
    axes[1].spines["right"].set_visible(False)

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "fig5_runtime_speed.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def main():
    data = load_eval()
    fig1_methods_comparison(data)
    fig2_finetuning_comparison(data)
    fig3_threshold_analysis(data)
    fig4_chunking_and_ocr(data)
    fig5_runtime_speed(data)
    print("Tüm 300 DPI akademik grafikler üretildi:", sorted(os.listdir(OUT_DIR)))


if __name__ == "__main__":
    main()
