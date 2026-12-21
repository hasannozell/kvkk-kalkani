"""Audio PII, Multi-Modal Face/QR Redaksiyon, RBAC/SQLite, Watchfolder ve Chrome Eklentisi testleri."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from api import app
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
    map_entities_to_time_intervals,
    read_wav_bytes,
    redact_audio_wav_bytes,
    transcribe_audio_with_timestamps,
)
from core.detector import predict_regex
from core.vision import (
    detect_faces_in_image,
    detect_qr_codes_in_image,
    redact_multimodal_image_bytes,
    redact_visual_regions,
)
from watchfolder import main as watchfolder_main

client = TestClient(app)


def test_audio_pii_beep_and_mute_redaction():
    wav_bytes, transcript, _ = generate_demo_call_wav()
    dur = get_wav_duration_sec(wav_bytes)
    assert abs(dur - 12.0) < 0.1

    txt, segs, src = transcribe_audio_with_timestamps(wav_bytes, fallback_transcript=transcript)
    assert txt == transcript
    assert len(segs) > 10

    ents = predict_regex(txt)
    intervals = map_entities_to_time_intervals(ents, segs, duration_sec=dur)
    assert len(intervals) >= 4

    # 1. Sessize alma (mute) modunda sansürlü bölgenin ortası sıfır olmalı
    muted_wav = redact_audio_wav_bytes(wav_bytes, intervals, mode="mute")
    sr, muted_samples, _ = read_wav_bytes(muted_wav)
    iv0 = intervals[0]
    mid_idx = int(((iv0["start_sec"] + iv0["end_sec"]) / 2.0) * sr)
    assert abs(float(muted_samples[mid_idx])) < 1e-4

    # 2. Bip tonu modunda orijinalden farklı ve sıfır olmayan 1000 Hz sinyal olmalı
    beep_wav = redact_audio_wav_bytes(wav_bytes, intervals, mode="beep")
    assert beep_wav != wav_bytes
    _, beep_samples, _ = read_wav_bytes(beep_wav)
    seg_slice = beep_samples[int(iv0["start_sec"] * sr) : int(iv0["end_sec"] * sr)]
    assert float(np.max(np.abs(seg_slice))) > 0.2

    # 3. Dalga formu zarfında sansürlü noktalar işaretli olmalı
    env = compute_waveform_envelope(wav_bytes, intervals=intervals, bins=120)
    assert any(r["Durum"] == "Sansürlenen PII" for r in env)


def test_qr_detection_and_multimodal_redaction_makes_qr_unreadable():
    # OpenCV QRCodeEncoder ile gerçek bir QR kod görseli üret
    encoder = cv2.QRCodeEncoder_create()
    qr_mat = encoder.encode("TC:10000000146|IBAN:TR330006100519786457841326")
    # Quiet-zone + büyütme
    qr_big = cv2.resize(qr_mat, (240, 240), interpolation=cv2.INTER_NEAREST)
    canvas = np.full((340, 340, 3), 255, dtype=np.uint8)
    canvas[50:290, 50:290] = cv2.cvtColor(qr_big, cv2.COLOR_GRAY2BGR)
    ok, png_enc = cv2.imencode(".png", canvas)
    assert ok
    img_bytes = png_enc.tobytes()

    qrs = detect_qr_codes_in_image(img_bytes)
    assert len(qrs) >= 1
    assert "10000000146" in qrs[0]["decoded"]

    # Çoklu ortam redaksiyon sonrası QR kod artık okunamamalı!
    redacted_bytes, visual_hits = redact_multimodal_image_bytes(
        img_bytes, ocr_boxes=[], entities=[], redact_faces=False, redact_qr=True, visual_style="blur"
    )
    assert len(visual_hits) >= 1
    after_qrs = detect_qr_codes_in_image(redacted_bytes)
    assert all("10000000146" not in q.get("decoded", "") for q in after_qrs)

    # Pixelate ve black stilleri + face detector hatasız çalışmalı
    pix_bytes = redact_visual_regions(img_bytes, qrs, style="pixelate")
    blk_bytes = redact_visual_regions(img_bytes, qrs, style="black")
    assert len(pix_bytes) > 100 and len(blk_bytes) > 100
    assert isinstance(detect_faces_in_image(img_bytes), list)


def test_rbac_sqlite_audit_db_and_watchfolder(tmp_path):
    db_file = str(tmp_path / "test_audit.db")
    init_db(db_file)

    admin = authenticate_user("admin", "Admin123!", db_path=db_file)
    analyst = authenticate_user("analist", "Analist123!", db_path=db_file)
    bad = authenticate_user("admin", "YanlisParola", db_path=db_file)

    assert admin is not None and admin["role"] == "admin"
    assert analyst is not None and analyst["role"] == "analyst"
    assert bad is None
    assert can_deanonymize(admin["role"]) is True
    assert can_manage_users(admin["role"]) is True
    assert can_deanonymize(analyst["role"]) is False
    assert can_manage_users(analyst["role"]) is False

    create_user("ayse.y", "Ayşe Yılmaz", "analyst", "GucluSifre99", db_path=db_file)
    assert authenticate_user("ayse.y", "GucluSifre99", db_path=db_file) is not None
    assert len(list_users(db_path=db_file)) == 3

    log_audit_event("analist", "analyst", "MASK_SINGLE", "sozlesme.pdf", "Hibrit", 5, 80, 0, True, "SUCCESS", db_path=db_file)
    log_audit_event("analist", "analyst", "DEANONYMIZE_ATTEMPT", "deanon_page", status="DENIED", db_path=db_file)
    stats = get_audit_stats(db_path=db_file)
    assert stats["total_events"] == 2
    assert stats["article6_events"] == 1
    assert stats["denied_events"] == 1
    assert len(query_audit_logs(username="analist", db_path=db_file)) == 2

    # Watchfolder --once testi
    w_in = tmp_path / "gelen"
    w_out = tmp_path / "temiz"
    w_in.mkdir()
    (w_in / "rapor.txt").write_text("Hasta TC: 10000000146, Kan: A Rh+, Mail: a@b.com", encoding="utf-8")
    (w_in / "tablo.csv").write_text("Ad_Soyad,Yas,Sehir\nAli,32,İstanbul\nAyşe,35,Bursa\nCan,38,Kocaeli\n", encoding="utf-8")

    rc = watchfolder_main([
        "--watch", str(w_in), "--out", str(w_out),
        "--method", "regex", "--once", "--certificate", "--db", db_file,
    ])
    assert rc == 0
    assert (w_out / "maskelenmis_rapor.txt").exists()
    assert (w_out / "rapor_kvkk_sertifika.pdf").exists()
    assert (w_out / "anonim_tablo.xlsx").exists()
    assert "10000000146" not in (w_out / "maskelenmis_rapor.txt").read_text(encoding="utf-8")
    assert get_audit_stats(db_path=db_file)["total_events"] >= 4


def test_api_auth_and_audit_endpoints():
    r_ok = client.post("/auth/login", json={"username": "admin", "password": "Admin123!"})
    assert r_ok.status_code == 200
    assert r_ok.json()["can_deanonymize"] is True

    r_analyst = client.post("/auth/login", json={"username": "analist", "password": "Analist123!"})
    assert r_analyst.status_code == 200
    assert r_analyst.json()["can_deanonymize"] is False

    r_bad = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
    assert r_bad.status_code == 401

    assert client.get("/audit/stats").status_code == 200
    assert client.get("/audit/logs").status_code == 200


def test_chrome_extension_manifest_and_assets_valid():
    ext_dir = Path("chrome_extension")
    manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert "http://localhost:8000/*" in manifest["host_permissions"]
    for rel in ("popup.html", "popup.css", "popup.js", "content.js", "icons/icon16.png", "icons/icon48.png", "icons/icon128.png"):
        assert (ext_dir / rel).exists(), f"Eksik eklenti dosyası: {rel}"
