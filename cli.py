"""KVKK / PII Anonimleştirme Komut Satırı Aracı (CLI).

Örnek kullanımlar:
  python cli.py scan ./belgeler --out ./anonim --cross-doc --certificate
  python cli.py tabular musteriler.xlsx --out temiz.xlsx --k 3
  python cli.py risk ./belgeler
  python cli.py deanonymize maskeli.txt --key anahtar.json --password Gizli
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import pandas as pd

from core.config import ALL_CATEGORIES, MASK_STYLES
from core.detector import run_detection
from core.documents import (
    extract_document_content,
    mask_docx_preserving_format,
    redact_digital_pdf_bytes,
    redact_image_bytes,
    redact_scanned_pdf_bytes,
)
from core.masker import (
    calculate_kvkk_risk,
    deanonymize_text,
    decrypt_key_map,
    encrypt_key_map,
    is_encrypted_key_payload,
    mask_text,
)
from core.reports import generate_kvkk_certificate_pdf
from core.tabular import (
    anonymize_dataframe,
    profile_dataframe_pii,
    read_tabular_bytes,
    write_xlsx_bytes,
)

STYLE_ALIASES = {
    "reversible": MASK_STYLES[0],
    "labeled": MASK_STYLES[1],
    "partial": MASK_STYLES[2],
    "pseudo": MASK_STYLES[3],
    "stars": MASK_STYLES[4],
}

SUPPORTED_DOC_EXTS = {".txt", ".docx", ".pdf", ".png", ".jpg", ".jpeg"}


def _collect_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(p for p in target.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_DOC_EXTS)
    raise FileNotFoundError(f"Hedef bulunamadı: {target}")


def cmd_scan(args: argparse.Namespace) -> int:
    target = Path(args.input)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    files = _collect_files(target)
    if not files:
        print("İşlenecek desteklenen belge bulunamadı.")
        return 1

    style = STYLE_ALIASES.get(args.style, args.style)
    shared_state = {} if args.cross_doc else None
    audit_rows = []
    all_entities = []

    for fpath in files:
        t0 = time.perf_counter()
        raw_bytes = fpath.read_bytes()
        text, ftype, ocr_boxes = extract_document_content(fpath.name, raw_bytes, force_pdf_ocr=args.force_ocr)
        ents = (
            run_detection(
                text=text,
                method=args.method,
                threshold=args.threshold,
                strict_tc=not args.no_strict_tc,
                strict_iban=not args.no_strict_iban,
                selected_categories=ALL_CATEGORIES,
            )
            if text.strip()
            else []
        )
        all_entities.extend(ents)
        risk_score, risk_level, _, _ = calculate_kvkk_risk(ents)
        masked_txt, k_map = mask_text(text, ents, style=style, shared_state=shared_state)

        stem = fpath.stem
        if ftype == "image":
            out_bytes = redact_image_bytes(raw_bytes, ocr_boxes, ents)
            out_path = out_dir / f"karartilmis_{stem}.png"
            out_path.write_bytes(out_bytes)
        elif ftype == "pdf_scanned":
            out_bytes = redact_scanned_pdf_bytes(raw_bytes, ocr_boxes, ents, scrub_metadata=True)
            out_path = out_dir / f"karartilmis_{fpath.name}"
            out_path.write_bytes(out_bytes)
        elif ftype == "pdf_digital":
            out_bytes = redact_digital_pdf_bytes(raw_bytes, ents, scrub_metadata=True)
            out_path = out_dir / f"karartilmis_{fpath.name}"
            out_path.write_bytes(out_bytes)
        elif ftype == "docx":
            out_bytes, docx_kmap = mask_docx_preserving_format(
                raw_bytes,
                detect_fn=lambda t: run_detection(
                    t, method=args.method, threshold=args.threshold,
                    strict_tc=not args.no_strict_tc, strict_iban=not args.no_strict_iban,
                ),
                style=style,
                scrub_metadata=True,
                shared_state=shared_state,
            )
            if docx_kmap:
                k_map = docx_kmap
            out_path = out_dir / f"maskelenmis_{fpath.name}"
            out_path.write_bytes(out_bytes)
        else:
            out_bytes = masked_txt.encode("utf-8")
            out_path = out_dir / f"maskelenmis_{stem}.txt"
            out_path.write_bytes(out_bytes)

        if not args.cross_doc and k_map:
            key_payload = encrypt_key_map(k_map, args.password) if args.password else k_map
            (out_dir / f"{stem}_anahtar.json").write_text(
                json.dumps(key_payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        audit_rows.append({
            "Dosya Adı": fpath.name,
            "Çıktı": out_path.name,
            "Tespit Sayısı": len(ents),
            "KVKK Risk Skoru": risk_score,
            "Risk Seviyesi": risk_level,
            "Süre (ms)": elapsed_ms,
        })
        print(f"[OK] {fpath.name} -> {out_path.name} | Tespit: {len(ents)} | Risk: {risk_score}/100 ({risk_level})")

    if args.cross_doc and shared_state and shared_state.get("key_map"):
        merged_kmap = dict(shared_state["key_map"])
        key_payload = encrypt_key_map(merged_kmap, args.password) if args.password else merged_kmap
        (out_dir / "ortak_cozum_anahtari.json").write_text(
            json.dumps(key_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    df_audit = pd.DataFrame(audit_rows)
    df_audit.to_csv(out_dir / "denetim_raporu_audit_log.csv", index=False, encoding="utf-8-sig")

    if args.certificate:
        cert_bytes = generate_kvkk_certificate_pdf(
            document_name=target.name,
            original_bytes=f"batch:{len(files)}:{target.name}",
            masked_bytes=df_audit.to_csv(index=False),
            entities=all_entities,
            method=args.method,
            mask_style=style,
            metadata_scrubbed=True,
            key_encrypted=bool(args.password),
            batch_rows=audit_rows,
        )
        cert_path = out_dir / "kvkk_anonimlestirme_sertifikasi.pdf"
        cert_path.write_bytes(cert_bytes)
        print(f"[SERTİFİKA] {cert_path}")

    print(f"\nTamamlandı: {len(files)} belge işlendi. Çıktı klasörü: {out_dir}")
    return 0


def cmd_tabular(args: argparse.Namespace) -> int:
    in_path = Path(args.input)
    out_path = Path(args.out)
    df = read_tabular_bytes(in_path.name, in_path.read_bytes())

    detect_fn = lambda t: run_detection(t, method=args.method, threshold=args.threshold)
    profiles = profile_dataframe_pii(df, detect_fn=detect_fn)
    actions = {p["Sütun"]: p["Eylem"] for p in profiles}
    types = {p["Sütun"]: p["Tespit Türü"] for p in profiles}

    style = STYLE_ALIASES.get(args.style, args.style)
    anon_df, key_map, report = anonymize_dataframe(
        df,
        column_actions=actions,
        column_types=types,
        mask_style=style,
        target_k=args.k,
        suppress_below_k=not args.no_suppress,
        detect_fn=detect_fn,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.suffix.lower() == ".xlsx":
        out_path.write_bytes(write_xlsx_bytes(anon_df))
    else:
        anon_df.to_csv(out_path, index=False, encoding="utf-8-sig")

    if key_map:
        key_path = out_path.with_suffix(".anahtar.json")
        payload = encrypt_key_map(key_map, args.password) if args.password else key_map
        key_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[OK] Tablo anonimleştirildi -> {out_path}")
    print(f"     Satır: {report['rows']} | Yarı Tanımlayıcılar: {report['quasi_identifiers']}")
    print(f"     k-Anonimlik Öncesi: k={report['k_before']['k_value']} -> Sonrası: k={report['k_after']['k_value']} (Hedef k={args.k}, Bastırılan: {report['suppressed_rows']})")
    return 0


def cmd_risk(args: argparse.Namespace) -> int:
    files = _collect_files(Path(args.input))
    for fpath in files:
        text, _, _ = extract_document_content(fpath.name, fpath.read_bytes())
        ents = run_detection(text, method=args.method, threshold=args.threshold) if text.strip() else []
        score, level, _, _ = calculate_kvkk_risk(ents)
        counts = dict(sorted(Counter(e["label"] for e in ents).items()))
        print(f"{fpath.name:<35} | Risk: {score:>3}/100 ({level:<12}) | Veri: {len(ents):>3} | {counts}")
    return 0


def cmd_deanonymize(args: argparse.Namespace) -> int:
    masked_text = Path(args.input).read_text(encoding="utf-8")
    payload = json.loads(Path(args.key).read_text(encoding="utf-8"))
    if is_encrypted_key_payload(payload):
        if not args.password:
            print("Hata: Anahtar dosyası şifreli, --password parametresi gereklidir.", file=sys.stderr)
            return 2
        key_map = decrypt_key_map(payload, args.password)
    else:
        key_map = payload

    restored, count = deanonymize_text(masked_text, key_map)
    if args.out:
        Path(args.out).write_text(restored, encoding="utf-8")
        print(f"[OK] {count} etiket geri çözüldü -> {args.out}")
    else:
        print(restored)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kvkk-cli",
        description="KVKK / PII Anonimleştirme, k-Anonimlik ve Risk Denetimi CLI Aracı",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Tek dosya veya klasördeki tüm belgeleri maskele / karart")
    p_scan.add_argument("input", help="Girdi dosya veya klasör yolu")
    p_scan.add_argument("--out", default="./kvkk_cikti", help="Çıktı klasörü")
    p_scan.add_argument("--method", default="hybrid", choices=["hybrid", "gliner", "regex", "bert", "hybrid_bert", "gliner_ft", "hybrid_ft"])
    p_scan.add_argument("--style", default="reversible", choices=list(STYLE_ALIASES.keys()))
    p_scan.add_argument("--threshold", type=float, default=0.5)
    p_scan.add_argument("--cross-doc", action="store_true", help="Tüm belgeler arasında tutarlı [PERSON_1] kodlaması")
    p_scan.add_argument("--certificate", action="store_true", help="KVKK 6698 PDF Denetim Sertifikası üret")
    p_scan.add_argument("--password", default=None, help="Çözüm anahtarını PBKDF2+Fernet ile şifrele")
    p_scan.add_argument("--force-ocr", action="store_true")
    p_scan.add_argument("--no-strict-tc", action="store_true")
    p_scan.add_argument("--no-strict-iban", action="store_true")
    p_scan.set_defaults(func=cmd_scan)

    p_tab = sub.add_parser("tabular", help="Excel (.xlsx) veya CSV tablosunu k-Anonimlik ile anonimleştir")
    p_tab.add_argument("input", help="Girdi .csv veya .xlsx dosyası")
    p_tab.add_argument("--out", required=True, help="Çıktı .csv veya .xlsx dosyası")
    p_tab.add_argument("--k", type=int, default=3, help="Hedef k-Anonimlik değeri (varsayılan: 3)")
    p_tab.add_argument("--method", default="regex", choices=["regex", "hybrid", "gliner"])
    p_tab.add_argument("--style", default="reversible", choices=list(STYLE_ALIASES.keys()))
    p_tab.add_argument("--threshold", type=float, default=0.5)
    p_tab.add_argument("--password", default=None)
    p_tab.add_argument("--no-suppress", action="store_true")
    p_tab.set_defaults(func=cmd_tabular)

    p_risk = sub.add_parser("risk", help="Belge veya klasör için KVKK Risk Skoru raporu yazdır")
    p_risk.add_argument("input")
    p_risk.add_argument("--method", default="hybrid", choices=["hybrid", "gliner", "regex", "bert", "hybrid_bert"])
    p_risk.add_argument("--threshold", type=float, default=0.5)
    p_risk.set_defaults(func=cmd_risk)

    p_de = sub.add_parser("deanonymize", help="Maskelenmiş metni çözüm anahtarıyla geri çöz")
    p_de.add_argument("input", help="Maskelenmiş .txt dosyası")
    p_de.add_argument("--key", required=True, help="Düz veya şifreli .json anahtar dosyası")
    p_de.add_argument("--password", default=None, help="Şifreli anahtar parolası")
    p_de.add_argument("--out", default=None, help="Çıktı dosyası (boşsa ekrana yazdırır)")
    p_de.set_defaults(func=cmd_deanonymize)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
