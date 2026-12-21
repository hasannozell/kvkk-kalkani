"""Gelişmiş modül testleri: VKN/Plaka/IP/KVKK Md.6, Excel/k-Anonimlik, PDF Sertifika, Feedback, Proxy ve CLI."""

from __future__ import annotations

import json

import pandas as pd
import pymupdf as fitz
from fastapi.testclient import TestClient

from api import app
from cli import main as cli_main
from core.detector import predict_regex
from core.feedback import add_manual_entity_spans, append_feedback_record, summarize_feedback
from core.llm_proxy import run_privacy_proxy_pipeline
from core.masker import calculate_kvkk_risk, mask_text
from core.reports import generate_kvkk_certificate_pdf
from core.tabular import (
    anonymize_dataframe,
    compute_k_anonymity,
    profile_dataframe_pii,
    read_tabular_bytes,
    write_xlsx_bytes,
)
from core.validators import make_invalid_vkn, make_valid_vkn, validate_ipv4, validate_vkn

client = TestClient(app)


def test_vkn_plate_ip_and_kvkk_article6_detection():
    good_vkn = make_valid_vkn("123456789")
    bad_vkn = make_invalid_vkn("123456789")
    assert validate_vkn(good_vkn) is True
    assert validate_vkn(bad_vkn) is False
    assert validate_ipv4("192.168.1.45") is True
    assert validate_ipv4("999.168.1.1") is False

    text = (
        f"VKN: {good_vkn}, Hatalı VKN: {bad_vkn}, Plaka: 34 ABC 1234, "
        f"IP: 192.168.1.45, Kan grubu A Rh+ ve Tip 2 diyabet tanısı."
    )
    ents = predict_regex(text, strict_vkn=True, include_extended=True)
    pairs = {(e["label"], e["value"]) for e in ents}

    assert ("TAX_ID", good_vkn) in pairs
    assert ("TAX_ID", bad_vkn) not in pairs
    assert ("LICENSE_PLATE", "34 ABC 1234") in pairs
    assert ("IP_ADDRESS", "192.168.1.45") in pairs
    assert any(lbl == "SENSITIVE_HEALTH" for lbl, _ in pairs)

    # KVKK Madde 6 verisi tek başına en az 30 puan risk üretmeli
    health_only = [e for e in ents if e["label"] == "SENSITIVE_HEALTH"][:1]
    score, _, _, _ = calculate_kvkk_risk(health_only)
    assert score >= 30


def test_xlsx_roundtrip_and_k_anonymity():
    df = pd.DataFrame([
        {"Ad_Soyad": "Ahmet Yılmaz", "TC_No": "10000000146", "Yas": 34, "Maas": 47500, "Sehir": "İstanbul"},
        {"Ad_Soyad": "Ayşe Kaya", "TC_No": "23456789138", "Yas": 31, "Maas": 42000, "Sehir": "Bursa"},
        {"Ad_Soyad": "Mehmet Demir", "TC_No": "31415926562", "Yas": 38, "Maas": 49000, "Sehir": "Kocaeli"},
        {"Ad_Soyad": "Burak Şahin", "TC_No": "19283746550", "Yas": 64, "Maas": 95000, "Sehir": "Antalya"},
    ])
    xlsx_bytes = write_xlsx_bytes(df)
    reloaded = read_tabular_bytes("musteri.xlsx", xlsx_bytes)
    assert list(reloaded.columns) == list(df.columns)
    assert len(reloaded) == 4

    profiles = profile_dataframe_pii(reloaded, detect_fn=predict_regex)
    actions = {p["Sütun"]: p["Eylem"] for p in profiles}
    types = {p["Sütun"]: p["Tespit Türü"] for p in profiles}

    assert actions["Ad_Soyad"] == "Maskele"
    assert actions["TC_No"] == "Maskele"
    assert actions["Yas"] == "Genelleştir"
    assert actions["Sehir"] == "Genelleştir"

    anon_df, key_map, report = anonymize_dataframe(
        reloaded,
        column_actions=actions,
        column_types=types,
        target_k=3,
        suppress_below_k=True,
    )
    assert "Ahmet Yılmaz" not in anon_df["Ad_Soyad"].tolist()
    assert "30-39" in anon_df["Yas"].tolist()
    assert "Marmara" in anon_df["Sehir"].tolist()
    # Tekil kalan 64 yaş / Antalya kaydı k<3 olduğu için '*' ile bastırılmalı
    assert report["suppressed_rows"] == 1
    assert anon_df.iloc[3]["Yas"] == "*"
    assert compute_k_anonymity(anon_df.iloc[:3], ["Yas", "Maas", "Sehir"])["k_value"] == 3
    assert "Ahmet Yılmaz" in key_map.values()


def test_cross_document_masking_consistency():
    shared = {}
    t1 = "Belge 1: TC 10000000146, mail ahmet@ornek.com"
    t2 = "Belge 2: Aynı kişi TC 10000000146 ve mail ahmet@ornek.com"
    m1, _ = mask_text(t1, predict_regex(t1), shared_state=shared)
    m2, kmap = mask_text(t2, predict_regex(t2), shared_state=shared)

    assert "[ID_1]" in m1 and "[ID_1]" in m2
    assert "[EMAIL_1]" in m1 and "[EMAIL_1]" in m2
    assert len(kmap) == 2


def test_kvkk_certificate_pdf_generation():
    text = "TC: 10000000146, Kan grubu: A Rh+, Mail: test@ornek.com"
    ents = predict_regex(text)
    pdf_bytes = generate_kvkk_certificate_pdf(
        document_name="sozlesme.pdf",
        original_bytes=text,
        masked_bytes="[ID_1]",
        entities=ents,
        method="Hibrit",
        mask_style="Geri Çözülebilir ([PERSON_1])",
        key_encrypted=True,
    )
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    full_txt = doc[0].get_text().replace("\xa0", " ")
    doc.close()
    assert "KVKK 6698" in full_txt
    assert "sozlesme.pdf" in full_txt
    assert "Madde 6" in full_txt


def test_feedback_loop_and_manual_fn(tmp_path):
    text = "Gizli kod X-9910 ve TC 10000000146 kaydedildi."
    ents = predict_regex(text)
    updated = add_manual_entity_spans(text, "X-9910", "CUSTOM", ents)
    assert any(e["value"] == "X-9910" and e["source"] == "Manuel (FN)" for e in updated)

    fb_path = str(tmp_path / "feedback_test.jsonl")
    append_feedback_record(
        text=text,
        accepted_entities=updated,
        rejected_entities=[],
        added_entities=[e for e in updated if e["value"] == "X-9910"],
        method="Hibrit",
        path=fb_path,
    )
    stats = summarize_feedback(fb_path)
    assert stats["records"] == 1
    assert stats["added_fn"] == 1


def test_live_proxy_and_new_api_endpoints():
    text = "TC 10000000146, mail test@ornek.com, tel 0532 555 44 33"
    res = run_privacy_proxy_pipeline(text, predict_regex(text), provider="simulate")
    assert "10000000146" not in res["masked_prompt"]
    assert "10000000146" in res["restored_reply"]
    assert res["replaced_count"] >= 2

    # FastAPI /proxy/chat
    r_chat = client.post("/proxy/chat", json={"text": text, "method": "regex", "provider": "simulate"})
    assert r_chat.status_code == 200
    assert "test@ornek.com" in r_chat.json()["restored_reply"]

    # FastAPI /tabular/anonymize
    r_tab = client.post(
        "/tabular/anonymize",
        json={
            "rows": [
                {"Ad_Soyad": "Ali Veli", "Yas": 32, "Sehir": "İstanbul"},
                {"Ad_Soyad": "Ayşe Fatma", "Yas": 35, "Sehir": "Bursa"},
                {"Ad_Soyad": "Can Demir", "Yas": 38, "Sehir": "Kocaeli"},
            ],
            "target_k": 3,
        },
    )
    assert r_tab.status_code == 200
    body = r_tab.json()
    assert body["k_anonymity_report"]["k_satisfied"] is True
    assert body["rows"][0]["Yas"] == "30-39"


def test_cli_scan_tabular_and_deanonymize(tmp_path):
    in_dir = tmp_path / "in_docs"
    out_dir = tmp_path / "out_docs"
    in_dir.mkdir()
    (in_dir / "doc1.txt").write_text("Müşteri TC: 10000000146, Mail: ali@ornek.com", encoding="utf-8")
    (in_dir / "doc2.txt").write_text("İkinci belge TC: 10000000146, Mail: ali@ornek.com", encoding="utf-8")

    rc = cli_main([
        "scan", str(in_dir), "--out", str(out_dir),
        "--method", "regex", "--cross-doc", "--certificate", "--password", "CliSifre!1",
    ])
    assert rc == 0
    assert (out_dir / "kvkk_anonimlestirme_sertifikasi.pdf").exists()
    assert (out_dir / "ortak_cozum_anahtari.json").exists()
    assert (out_dir / "denetim_raporu_audit_log.csv").exists()

    # Cross-doc aynı [ID_1] üretmeli
    m1 = (out_dir / "maskelenmis_doc1.txt").read_text(encoding="utf-8")
    m2 = (out_dir / "maskelenmis_doc2.txt").read_text(encoding="utf-8")
    assert "[ID_1]" in m1 and "[ID_1]" in m2

    # Şifreli anahtarla CLI deanonymize
    restored_path = tmp_path / "restored.txt"
    rc_de = cli_main([
        "deanonymize", str(out_dir / "maskelenmis_doc1.txt"),
        "--key", str(out_dir / "ortak_cozum_anahtari.json"),
        "--password", "CliSifre!1",
        "--out", str(restored_path),
    ])
    assert rc_de == 0
    assert "10000000146" in restored_path.read_text(encoding="utf-8")

    # CLI tabular k-anonimlik
    csv_in = tmp_path / "data.csv"
    xlsx_out = tmp_path / "data_anon.xlsx"
    csv_in.write_text("Ad_Soyad,Yas,Sehir\nAli,32,İstanbul\nVeli,36,Bursa\n", encoding="utf-8")
    rc_tab = cli_main(["tabular", str(csv_in), "--out", str(xlsx_out), "--k", "2"])
    assert rc_tab == 0
    assert xlsx_out.exists()


def test_ui_theme_renders_components():
    from core.ui_theme import (
        CUSTOM_CSS,
        render_feature_card,
        render_modern_risk_card,
        render_page_hero,
        render_sidebar_brand,
        render_sticky_topbar,
        render_workflow_steps,
    )

    assert "Plus Jakarta Sans" in CUSTOM_CSS
    assert "stBaseButton-secondary" in CUSTOM_CSS
    assert "KVKK Kalkanı" in render_sidebar_brand()
    topbar = render_sticky_topbar("Belge & Metin Maskele", "Dengeli", 13, encrypted_mode=True, gpu_active=True)
    assert "KVKK Kalkanı" in topbar and "Şifreli Kasa" in topbar and "GPU Aktif" in topbar
    assert "\n" not in topbar
    topbar_plain = render_sticky_topbar("Genel Bakış", "Dengeli", 13, encrypted_mode=False, gpu_active=True)
    assert "\n" not in topbar_plain and "topbar-chip-green" in topbar_plain
    assert "Başlık" in render_page_hero("Rozet", "Başlık", "Alt metin", ["Etiket 1"])
    assert "KVKK Risk Analizi" in render_modern_risk_card([{"label": "ID", "value": "10000000146"}])
    assert "Kart" in render_feature_card("🛡️", "#EEF2FF", "Kart", "Açıklama")
    assert "Belgenizi Yükleyin" in render_workflow_steps()
