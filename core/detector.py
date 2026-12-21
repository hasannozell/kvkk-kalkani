"""Kişisel veri tespit motorları: Regex, GLiNER (zero-shot & fine-tuned), Türkçe BERT ve Hibrit."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Any

from core.config import (
    ALL_CATEGORIES,
    GLINER_FINETUNED_DIR,
    GLINER_LABELS,
    GLINER_MODEL_NAME,
    GLINER_TO_STD,
    TURKISH_BERT_MODEL_NAME,
    TURKISH_BERT_TO_STD,
    tr_lower,
)
from core.validators import (
    validate_ipv4,
    validate_luhn,
    validate_tc_no,
    validate_tr_iban,
    validate_vkn,
)

PHONE_PATTERN = (
    r"(?<!\d)(?:"
    r"(?:\+90|0090)[\s.-]?\(?0?[2-5]\d{2}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}"
    r"|0\(?[2-5]\d{2}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}"
    r"|\([2-5]\d{2}\)[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}"
    r"|[2-5]\d{2}[\s.-]\d{3}[\s.-]\d{2}[\s.-]?\d{2}"
    r"|(?:\+\d{1,3}[\s.-])?\(\d{3}\)[\s.-]?\d{3}[\s.-]?\d{4}"
    r"|(?:\+\d{1,3}[\s.-])?\d{3}[\s.-]\d{3}[\s.-]\d{4}"
    r"|\+\d{1,3}[\s.-]\d{2,4}[\s.-]\d{3,4}[\s.-]\d{3,4}"
    r")(?!\d)"
)

# Bağlam duyarlı doğum tarihi kalıbı
DOB_CONTEXT_PATTERN = (
    r"(?i)(?:doğum\s*tarihi|d\.?\s*t\.?|dogum\s*tarihi|date\s*of\s*birth|dob)"
    r"[\s:=-]{1,4}"
    r"((?:0?[1-9]|[12]\d|3[01])[./-](?:0?[1-9]|1[0-2])[./-](?:19\d{2}|20[0-2]\d)"
    r"|(?:19\d{2}|20[0-2]\d)-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01]))"
)

# Bağlam duyarlı 10 haneli Türkiye Vergi Kimlik No (VKN)
VKN_CONTEXT_PATTERN = (
    r"(?i)(?:vergi\s*(?:kimlik\s*)?(?:no|numarası|numarasi)|v\.?\s*k\.?\s*n\.?)"
    r"[\s:=-]{1,4}(\d{10})\b"
)

# Resmi Türk Araç Plakası (01-81 il kodu + 1-3 büyük ASCII harf + 2-4 rakam)
TR_PLATE_PATTERN = r"\b(?:0[1-9]|[1-7]\d|8[01])\s+[A-Z]{1,3}\s+\d{2,4}\b"

# IPv4 ve MAC adresi
IPV4_PATTERN = r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)"
MAC_PATTERN = r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"

# KVKK Madde 6 — Özel Nitelikli Kişisel Veri (Sağlık / Kan Grubu / Tanı / Engellilik)
BLOOD_GROUP_PATTERN = (
    r"(?i)\b(?:AB|A|B|0)\s*(?:Rh\s*)?(?:\(\s*[+-]\s*\)|[+-](?!\w)|(?:pozitif|negatif)\b)"
)
HEALTH_TERMS_PATTERN = (
    r"(?i)\b(?:"
    r"tip\s*[12]\s*diyabet|diyabet(?:\s+mellitus)?|hipertansiyon|epilepsi|"
    r"kanser[iı]?|lösemi|kemoterapi|radyoterapi|astım|koah|alzheimer|parkinson|"
    r"şizofreni|bipolar(?:\s+bozukluk)?|majör\s+depresyon|depresyon|"
    r"hiv\s*pozitif|hepatit\s*[abc]|insülin|antidepresan|"
    r"%\s*\d{1,3}\s*engelli(?:lik)?(?:\s+raporu)?"
    r")\b"
)


def split_text_chunks(
    text: str,
    max_chars: int = 1200,
    overlap_chars: int = 200,
) -> list[tuple[int, str]]:
    """Uzun metinleri cümle/kelime sınırlarından örtüşmeli (sliding window) parçalara böler."""
    if not text:
        return []
    n = len(text)
    if n <= max_chars:
        return [(0, text)]

    if overlap_chars >= max_chars:
        overlap_chars = max_chars // 4

    chunks: list[tuple[int, str]] = []
    start = 0
    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            window_start = start + int((end - start) * 0.65)
            cut = -1
            for sep in ("\n\n", "\n", ". ", "! ", "? ", "; ", " "):
                pos = text.rfind(sep, window_start, end)
                if pos != -1:
                    cut = pos + len(sep)
                    break
            if cut > start:
                end = cut

        chunks.append((start, text[start:end]))
        if end >= n:
            break

        next_start = max(start + 1, end - overlap_chars)
        if next_start > 0 and next_start < n and not text[next_start - 1].isspace():
            ws = text.find(" ", next_start, end)
            if ws != -1 and ws + 1 < end:
                next_start = ws + 1
        start = next_start

    return chunks


def deduplicate_entities(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Örtüşen tahminleri güven skoru ve span uzunluğu önceliğine göre tekilleştirir."""
    sorted_ents = sorted(
        entities,
        key=lambda x: (x.get("score", 0.0), x["end"] - x["start"]),
        reverse=True,
    )
    kept: list[dict[str, Any]] = []
    for ent in sorted_ents:
        if any(max(ent["start"], ex["start"]) < min(ent["end"], ex["end"]) for ex in kept):
            continue
        kept.append(ent)
    return sorted(kept, key=lambda x: x["start"])


def predict_regex(
    text: str,
    strict_tc: bool = True,
    strict_iban: bool = True,
    strict_vkn: bool = True,
    include_dob: bool = True,
    include_extended: bool = True,
) -> list[dict[str, Any]]:
    """Kural tabanlı + matematiksel doğrulamalı (T.C., VKN, Luhn, IBAN MOD-97) PII tespiti."""
    patterns = [
        ("EMAIL", r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"),
        ("IBAN", r"(?i)\bTR\d{2}(?:[\s-]?\d{4}){5}[\s-]?\d{2}\b"),
        ("CREDIT_CARD", r"\b(?:(?:[3-6]\d{3}|9792)[\s-]?(?:\d{4}[\s-]?){2}\d{4})\b"),
        ("ID", r"\b[1-9]\d{10}\b|\b\d{3}-\d{2}-\d{4}\b"),
        ("PHONE", PHONE_PATTERN),
    ]
    preds: list[dict[str, Any]] = []

    def _add(label: str, val: str, start: int, end: int, source: str = "Regex"):
        if any(max(start, p["start"]) < min(end, p["end"]) for p in preds):
            return
        preds.append(
            {
                "value": val,
                "label": label,
                "start": start,
                "end": end,
                "source": source,
                "score": 1.0,
            }
        )

    for label, pattern in patterns:
        for match in re.finditer(pattern, text):
            val = match.group()
            start, end = match.start(), match.end()

            if label == "CREDIT_CARD" and not validate_luhn(val):
                continue
            if label == "IBAN" and strict_iban and not validate_tr_iban(val):
                continue
            if label == "ID" and len(val) == 11 and val.isdigit() and strict_tc:
                if not validate_tc_no(val):
                    continue

            _add(label, val, start, end)

    if include_dob:
        for match in re.finditer(DOB_CONTEXT_PATTERN, text):
            _add("DATE_OF_BIRTH", match.group(1), match.start(1), match.end(1))

    if include_extended:
        # 10 haneli Vergi Kimlik No (bağlam + VKN algoritma doğrulaması)
        for match in re.finditer(VKN_CONTEXT_PATTERN, text):
            val = match.group(1)
            if strict_vkn and not validate_vkn(val):
                continue
            _add("TAX_ID", val, match.start(1), match.end(1))

        # Türk Araç Plakası
        for match in re.finditer(TR_PLATE_PATTERN, text):
            _add("LICENSE_PLATE", match.group(), match.start(), match.end())

        # IPv4 ve MAC Adresi
        for match in re.finditer(MAC_PATTERN, text):
            _add("IP_ADDRESS", match.group(), match.start(), match.end())
        for match in re.finditer(IPV4_PATTERN, text):
            val = match.group()
            if validate_ipv4(val):
                _add("IP_ADDRESS", val, match.start(), match.end())

        # KVKK Madde 6 — Özel Nitelikli Sağlık Verileri (Kan Grubu + Klinik Terimler)
        for match in re.finditer(BLOOD_GROUP_PATTERN, text):
            _add("SENSITIVE_HEALTH", match.group(), match.start(), match.end(), source="KVKK Md.6")
        for match in re.finditer(HEALTH_TERMS_PATTERN, text):
            _add("SENSITIVE_HEALTH", match.group(), match.start(), match.end(), source="KVKK Md.6")

    return sorted(preds, key=lambda x: x["start"])


def has_finetuned_gliner(model_dir: str = GLINER_FINETUNED_DIR) -> bool:
    """Yerel olarak ince ayar yapılmış Türkçe KVKK GLiNER modelinin varlığını kontrol eder."""
    return os.path.isdir(model_dir) and os.path.exists(os.path.join(model_dir, "gliner_config.json"))


@lru_cache(maxsize=2)
def load_gliner_model(
    model_name: str = GLINER_MODEL_NAME,
    local_files_only: bool = True,
):
    """GLiNER PII modelini önbellekli olarak yükler (GPU varsa otomatik kullanır)."""
    from gliner import GLiNER

    if os.path.isdir(model_name):
        model = GLiNER.from_pretrained(model_name, local_files_only=True)
    else:
        try:
            model = GLiNER.from_pretrained(model_name, local_files_only=local_files_only)
        except Exception:
            if local_files_only:
                model = GLiNER.from_pretrained(model_name, local_files_only=False)
            else:
                raise

    try:
        import torch

        if torch.cuda.is_available():
            model = model.to("cuda")
    except Exception:
        pass
    return model


@lru_cache(maxsize=1)
def load_turkish_bert_pipeline(
    model_name: str = TURKISH_BERT_MODEL_NAME,
    local_files_only: bool = True,
    allow_download: bool = True,
):
    """Türkçe BERT NER modelini HuggingFace pipeline olarak önbellekli yükler."""
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer, pipeline

    device = 0 if torch.cuda.is_available() else -1
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=local_files_only)
        model = AutoModelForTokenClassification.from_pretrained(
            model_name, local_files_only=local_files_only
        )
    except Exception:
        if local_files_only and allow_download:
            tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=False)
            model = AutoModelForTokenClassification.from_pretrained(
                model_name, local_files_only=False
            )
        else:
            raise

    return pipeline(
        "token-classification",
        model=model,
        tokenizer=tokenizer,
        aggregation_strategy="simple",
        device=device,
    )


def predict_gliner_raw(
    text: str,
    model,
    threshold: float = 0.5,
    labels: list[str] | None = None,
    max_chunk_chars: int = 1200,
    overlap_chars: int = 200,
) -> list[dict[str, Any]]:
    """Uzun metinleri otomatik parçalayarak ham GLiNER tahminleri üretir."""
    active_labels = labels or GLINER_LABELS
    chunks = split_text_chunks(text, max_chars=max_chunk_chars, overlap_chars=overlap_chars)
    raw_all: list[dict[str, Any]] = []

    for offset, chunk_text in chunks:
        if not chunk_text.strip():
            continue
        chunk_preds = model.predict_entities(chunk_text, active_labels, threshold=threshold)
        for p in chunk_preds:
            g_start = offset + int(p["start"])
            g_end = offset + int(p["end"])
            raw_all.append(
                {
                    "text": text[g_start:g_end],
                    "label": p["label"],
                    "start": g_start,
                    "end": g_end,
                    "score": float(p["score"]),
                }
            )
    return raw_all


def filter_gliner_raw(
    raw_preds: list[dict[str, Any]],
    threshold: float = 0.5,
    label_map: dict[str, str] | None = None,
    source_name: str = "GLiNER",
) -> list[dict[str, Any]]:
    """Ham GLiNER tahminlerini eşik ve standart kategori haritasına göre süzer."""
    mapping = label_map or GLINER_TO_STD
    candidates: list[dict[str, Any]] = []
    for p in raw_preds:
        if float(p["score"]) < threshold:
            continue
        std_label = mapping.get(p["label"])
        if not std_label:
            continue
        candidates.append(
            {
                "value": p["text"],
                "label": std_label,
                "start": int(p["start"]),
                "end": int(p["end"]),
                "source": source_name,
                "score": round(float(p["score"]), 3),
            }
        )
    return deduplicate_entities(candidates)


def predict_gliner(
    text: str,
    model=None,
    threshold: float = 0.5,
    labels: list[str] | None = None,
    label_map: dict[str, str] | None = None,
    max_chunk_chars: int = 1200,
    overlap_chars: int = 200,
    source_name: str = "GLiNER",
) -> list[dict[str, Any]]:
    """Chunking destekli standart GLiNER PII tespiti."""
    if model is None:
        model = load_gliner_model()
    raw = predict_gliner_raw(
        text,
        model=model,
        threshold=threshold,
        labels=labels,
        max_chunk_chars=max_chunk_chars,
        overlap_chars=overlap_chars,
    )
    return filter_gliner_raw(raw, threshold=threshold, label_map=label_map, source_name=source_name)


def predict_turkish_bert(
    text: str,
    ner_pipeline=None,
    threshold: float = 0.5,
    max_chunk_chars: int = 1000,
    overlap_chars: int = 160,
    include_location: bool = True,
) -> list[dict[str, Any]]:
    """Türkçe BERT NER modeli ile chunking destekli tespit."""
    if ner_pipeline is None:
        ner_pipeline = load_turkish_bert_pipeline()

    chunks = split_text_chunks(text, max_chars=max_chunk_chars, overlap_chars=overlap_chars)
    candidates: list[dict[str, Any]] = []

    for offset, chunk_text in chunks:
        if not chunk_text.strip():
            continue
        results = ner_pipeline(chunk_text)
        for r in results:
            score = float(r.get("score", 0.0))
            if score < threshold:
                continue
            raw_lbl = str(r.get("entity_group", "")).upper()
            std_label = TURKISH_BERT_TO_STD.get(raw_lbl)
            if not std_label:
                continue
            if std_label == "LOCATION" and not include_location:
                continue

            g_start = offset + int(r["start"])
            g_end = offset + int(r["end"])
            val = text[g_start:g_end].strip()
            if not val:
                continue
            lead = len(text[g_start:g_end]) - len(text[g_start:g_end].lstrip())
            g_start += lead
            g_end = g_start + len(val)

            candidates.append(
                {
                    "value": val,
                    "label": std_label,
                    "start": g_start,
                    "end": g_end,
                    "source": "Türkçe BERT",
                    "score": round(score, 3),
                }
            )

    return deduplicate_entities(candidates)


def merge_entities(
    primary_preds: list[dict[str, Any]],
    secondary_preds: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """İki tespit kaynağını birleştirir (birincil kaynak çakışmalarda önceliklidir)."""
    merged = list(primary_preds)
    for item in secondary_preds:
        if not any(max(item["start"], r["start"]) < min(item["end"], r["end"]) for r in merged):
            merged.append(item)
    return sorted(merged, key=lambda x: x["start"])


def apply_user_rules(
    text: str,
    entities: list[dict[str, Any]],
    selected_categories: list[str] | None = None,
    blacklist: list[str] | None = None,
    whitelist: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Kara liste (zorunlu gizleme), beyaz liste (istisna) ve kategori filtrelerini uygular."""
    selected_set = set(selected_categories if selected_categories is not None else ALL_CATEGORIES)
    blacklist = blacklist or []
    whitelist = whitelist or []

    blacklist_preds: list[dict[str, Any]] = []
    lower_text = tr_lower(text)
    for term in sorted(blacklist, key=len, reverse=True):
        lower_term = tr_lower(term)
        if not lower_term:
            continue
        for m in re.finditer(re.escape(lower_term), lower_text):
            start, end = m.start(), m.end()
            if any(max(start, b["start"]) < min(end, b["end"]) for b in blacklist_preds):
                continue
            blacklist_preds.append(
                {
                    "value": text[start:end],
                    "label": "CUSTOM",
                    "start": start,
                    "end": end,
                    "source": "Kara Liste",
                    "score": 1.0,
                }
            )

    combined = list(blacklist_preds)
    for ent in entities:
        if not any(max(ent["start"], b["start"]) < min(ent["end"], b["end"]) for b in combined):
            combined.append(ent)

    whitelist_set = {tr_lower(w.strip()) for w in whitelist if w.strip()}
    filtered: list[dict[str, Any]] = []
    for ent in combined:
        if tr_lower(ent["value"].strip()) in whitelist_set:
            continue
        if ent["label"] not in selected_set:
            continue
        filtered.append(ent)

    return sorted(filtered, key=lambda x: x["start"])


def run_detection(
    text: str,
    method: str = "Hibrit (Regex + GLiNER)",
    threshold: float = 0.5,
    strict_tc: bool = True,
    strict_iban: bool = True,
    strict_vkn: bool = True,
    selected_categories: list[str] | None = None,
    blacklist: list[str] | None = None,
    whitelist: list[str] | None = None,
    gliner_model=None,
    bert_pipeline=None,
) -> list[dict[str, Any]]:
    """Seçilen yöntem ve kullanıcı kurallarına göre uçtan uca PII tespiti yapar."""
    if not text or not text.strip():
        return []

    if method in ("Sadece Kural Tabanlı (Regex)", "regex"):
        base_ents = predict_regex(
            text, strict_tc=strict_tc, strict_iban=strict_iban, strict_vkn=strict_vkn
        )
    elif method in ("Sadece Yapay Zeka (GLiNER)", "gliner"):
        base_ents = predict_gliner(text, model=gliner_model, threshold=threshold)
    elif method in ("Fine-Tuned GLiNER (TR KVKK)", "gliner_ft"):
        ft_model = gliner_model or load_gliner_model(GLINER_FINETUNED_DIR, local_files_only=True)
        base_ents = predict_gliner(text, model=ft_model, threshold=threshold, source_name="GLiNER-FT")
    elif method in ("Hibrit (Regex + Fine-Tuned GLiNER)", "hybrid_ft"):
        ft_model = gliner_model or load_gliner_model(GLINER_FINETUNED_DIR, local_files_only=True)
        base_ents = merge_entities(
            predict_regex(text, strict_tc=strict_tc, strict_iban=strict_iban, strict_vkn=strict_vkn),
            predict_gliner(text, model=ft_model, threshold=threshold, source_name="GLiNER-FT"),
        )
    elif method in ("Türkçe BERT NER", "bert"):
        base_ents = predict_turkish_bert(text, ner_pipeline=bert_pipeline, threshold=threshold)
    elif method in ("Hibrit (Regex + Türkçe BERT)", "hybrid_bert"):
        base_ents = merge_entities(
            predict_regex(text, strict_tc=strict_tc, strict_iban=strict_iban, strict_vkn=strict_vkn),
            predict_turkish_bert(text, ner_pipeline=bert_pipeline, threshold=threshold),
        )
    else:
        base_ents = merge_entities(
            predict_regex(text, strict_tc=strict_tc, strict_iban=strict_iban, strict_vkn=strict_vkn),
            predict_gliner(text, model=gliner_model, threshold=threshold),
        )

    return apply_user_rules(
        text,
        base_ents,
        selected_categories=selected_categories,
        blacklist=blacklist,
        whitelist=whitelist,
    )
