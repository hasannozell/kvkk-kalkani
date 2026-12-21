"""Otomatik Klasör İzleyici (Watchfolder) Servisi.

Belirtilen gelen klasöre düşen yeni .txt, .docx, .pdf, .png, .jpg, .csv ve .xlsx
dosyalarını otomatik olarak anonimleştirir, isteğe bağlı KVKK PDF sertifikası üretir
ve her işlemi kalıcı SQLite denetim günlüğüne (kvkk_audit.db) işler.

Kullanım:
  python watchfolder.py --watch ./gelen --out ./temiz --interval 3 --certificate
  python watchfolder.py --watch ./gelen --out ./temiz --once
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from core.audit_db import DEFAULT_DB_PATH, log_audit_event
from core.config import ALL_CATEGORIES, KVKK_ARTICLE6_CATEGORIES, MASK_STYLES
from core.detector import run_detection
from core.documents import (
    extract_document_content,
    mask_docx_preserving_format,
    redact_digital_pdf_bytes,
    redact_scanned_pdf_bytes,
)
from core.masker import calculate_kvkk_risk, encrypt_key_map, mask_text
from core.reports import generate_kvkk_certificate_pdf
from core.tabular import anonymize_dataframe, profile_dataframe_pii, read_tabular_bytes, write_xlsx_bytes
from core.vision import redact_multimodal_image_bytes

WATCH_EXTS = {".txt", ".docx", ".pdf", ".png", ".jpg", ".jpeg", ".csv", ".xlsx"}


def process_watch_file(
    fpath: Path,
    out_dir: Path,
    method: str = "hybrid",
    style: str = MASK_STYLES[0],
    threshold: float = 0.5,
    cross_doc_state: dict[str, Any] | None = None,
    certificate: bool = True,
    redact_faces: bool = True,
    redact_qr: bool = True,
    password: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Tek bir dosyayı türüne göre otomatik anonimleştirip denetim günlüğüne yazar."""
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_bytes = fpath.read_bytes()
    ext = fpath.suffix.lower()

    if ext in (".csv", ".xlsx"):
        df = read_tabular_bytes(fpath.name, raw_bytes)
        detect_fn = lambda t: run_detection(t, method=method, threshold=threshold)
        profiles = profile_dataframe_pii(df, detect_fn=detect_fn)
        actions = {p["Sütun"]: p["Eylem"] for p in profiles}
        types = {p["Sütun"]: p["Tespit Türü"] for p in profiles}
        anon_df, k_map, rep = anonymize_dataframe(
            df, column_actions=actions, column_types=types, mask_style=style, target_k=3, shared_state=cross_doc_state
        )
        out_path = out_dir / f"anonim_{fpath.stem}.xlsx"
        out_path.write_bytes(write_xlsx_bytes(anon_df))
        if k_map and cross_doc_state is None:
            payload = encrypt_key_map(k_map, password) if password else k_map
            (out_dir / f"{fpath.stem}_anahtar.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        log_audit_event(
            username="watchfolder",
            role="system",
            action="WATCHFOLDER_TABULAR",
            resource_name=fpath.name,
            method=method,
            entity_count=len(k_map),
            risk_before=60 if k_map else 0,
            risk_after=0,
            details={"k_after": rep["k_after"]["k_value"]},
            db_path=db_path,
        )
        return {"file": fpath.name, "output": out_path.name, "entities": len(k_map), "risk": 60 if k_map else 0}

    text, ftype, ocr_boxes = extract_document_content(fpath.name, raw_bytes)
    ents = (
        run_detection(text, method=method, threshold=threshold, selected_categories=ALL_CATEGORIES)
        if text.strip()
        else []
    )
    risk_score, risk_level, _, _ = calculate_kvkk_risk(ents)
    has_art6 = any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in ents)
    masked_txt, k_map = mask_text(text, ents, style=style, shared_state=cross_doc_state)

    if ftype == "image":
        out_bytes, visual_hits = redact_multimodal_image_bytes(
            raw_bytes, ocr_boxes, ents, redact_faces=redact_faces, redact_qr=redact_qr
        )
        out_path = out_dir / f"karartilmis_{fpath.stem}.png"
        out_path.write_bytes(out_bytes)
    elif ftype == "pdf_scanned":
        out_bytes = redact_scanned_pdf_bytes(raw_bytes, ocr_boxes, ents, scrub_metadata=True)
        out_path = out_dir / f"karartilmis_{fpath.name}"
        out_path.write_bytes(out_bytes)
        visual_hits = []
    elif ftype == "pdf_digital":
        out_bytes = redact_digital_pdf_bytes(raw_bytes, ents, scrub_metadata=True)
        out_path = out_dir / f"karartilmis_{fpath.name}"
        out_path.write_bytes(out_bytes)
        visual_hits = []
    elif ftype == "docx":
        out_bytes, docx_kmap = mask_docx_preserving_format(
            raw_bytes,
            detect_fn=lambda t: run_detection(t, method=method, threshold=threshold),
            style=style,
            scrub_metadata=True,
            shared_state=cross_doc_state,
        )
        if docx_kmap:
            k_map = docx_kmap
        out_path = out_dir / f"maskelenmis_{fpath.name}"
        out_path.write_bytes(out_bytes)
        visual_hits = []
    else:
        out_bytes = masked_txt.encode("utf-8")
        out_path = out_dir / f"maskelenmis_{fpath.stem}.txt"
        out_path.write_bytes(out_bytes)
        visual_hits = []

    if k_map and cross_doc_state is None:
        payload = encrypt_key_map(k_map, password) if password else k_map
        (out_dir / f"{fpath.stem}_anahtar.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if certificate:
        cert = generate_kvkk_certificate_pdf(
            document_name=fpath.name,
            original_bytes=raw_bytes,
            masked_bytes=out_bytes,
            entities=ents,
            method=method,
            mask_style=style,
            metadata_scrubbed=True,
            key_encrypted=bool(password),
        )
        (out_dir / f"{fpath.stem}_kvkk_sertifika.pdf").write_bytes(cert)

    log_audit_event(
        username="watchfolder",
        role="system",
        action="WATCHFOLDER_MASK",
        resource_name=fpath.name,
        method=method,
        entity_count=len(ents) + len(visual_hits),
        risk_before=risk_score,
        risk_after=0,
        has_article6=has_art6,
        details={"output": out_path.name, "visual_redactions": len(visual_hits)},
        db_path=db_path,
    )
    return {
        "file": fpath.name,
        "output": out_path.name,
        "entities": len(ents),
        "visual": len(visual_hits),
        "risk": risk_score,
        "risk_level": risk_level,
    }


def scan_once(
    watch_dir: Path,
    out_dir: Path,
    seen: dict[str, tuple[int, float]],
    **kwargs,
) -> list[dict[str, Any]]:
    """Klasördeki yeni veya güncellenmiş dosyaları bir tur tarayıp işler."""
    processed = []
    if not watch_dir.exists():
        watch_dir.mkdir(parents=True, exist_ok=True)
        return processed

    for fpath in sorted(watch_dir.iterdir()):
        if not fpath.is_file() or fpath.suffix.lower() not in WATCH_EXTS:
            continue
        stat = fpath.stat()
        sig = (stat.st_size, stat.st_mtime)
        if seen.get(str(fpath)) == sig:
            continue
        res = process_watch_file(fpath, out_dir, **kwargs)
        seen[str(fpath)] = sig
        processed.append(res)
        print(f"[WATCHFOLDER] {res['file']} -> {res['output']} | Veri: {res['entities']} | Risk: {res['risk']}/100")

    cross_doc_state = kwargs.get("cross_doc_state")
    if processed and cross_doc_state and cross_doc_state.get("key_map"):
        pwd = kwargs.get("password")
        payload = encrypt_key_map(dict(cross_doc_state["key_map"]), pwd) if pwd else dict(cross_doc_state["key_map"])
        (out_dir / "ortak_cozum_anahtari.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return processed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KVKK Kalkanı Otomatik Klasör İzleyici (Watchfolder)")
    parser.add_argument("--watch", required=True, help="İzlenecek gelen dosya klasörü")
    parser.add_argument("--out", required=True, help="Anonimleştirilmiş çıktı klasörü")
    parser.add_argument("--method", default="hybrid", choices=["hybrid", "gliner", "regex", "hybrid_ft", "gliner_ft"])
    parser.add_argument("--interval", type=float, default=3.0, help="Tarama aralığı (saniye)")
    parser.add_argument("--once", action="store_true", help="Sadece tek tur tara ve çık")
    parser.add_argument("--cross-doc", action="store_true", help="Dosyalar arası tutarlı kodlama")
    parser.add_argument("--certificate", action="store_true", help="Her belge için KVKK PDF sertifikası üret")
    parser.add_argument("--password", default=None, help="Çözüm anahtarı şifreleme parolası")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help="SQLite denetim veritabanı yolu")
    args = parser.parse_args(argv)

    watch_dir = Path(args.watch)
    out_dir = Path(args.out)
    seen: dict[str, tuple[int, float]] = {}
    shared_state = {} if args.cross_doc else None

    print(f"KVKK Kalkanı Watchfolder başlatıldı: {watch_dir} -> {out_dir}")
    while True:
        scan_once(
            watch_dir,
            out_dir,
            seen,
            method=args.method,
            cross_doc_state=shared_state,
            certificate=args.certificate,
            password=args.password,
            db_path=args.db,
        )
        if args.once:
            break
        time.sleep(max(0.5, args.interval))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
