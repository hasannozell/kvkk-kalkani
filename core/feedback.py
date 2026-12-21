"""Aktif Öğrenme / İnsan Geri Bildirim Döngüsü (FP reddi ve FN manuel ekleme kaydı)."""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

DEFAULT_FEEDBACK_PATH = "feedback_log.jsonl"


def append_feedback_record(
    text: str,
    accepted_entities: list[dict[str, Any]],
    rejected_entities: list[dict[str, Any]],
    added_entities: list[dict[str, Any]],
    method: str,
    path: str = DEFAULT_FEEDBACK_PATH,
) -> dict[str, Any]:
    """İnsan onaylı düzeltmeleri (FP ve FN) JSONL aktif öğrenme günlüğüne ekler."""
    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "method": method,
        "text": text,
        "accepted_entities": [
            {"value": e["value"], "label": e["label"], "start": e["start"], "end": e["end"]}
            for e in accepted_entities
        ],
        "rejected_fp": [
            {"value": e["value"], "label": e["label"], "start": e["start"], "end": e["end"]}
            for e in rejected_entities
        ],
        "added_fn": [
            {"value": e["value"], "label": e["label"], "start": e["start"], "end": e["end"]}
            for e in added_entities
        ],
    }
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def load_feedback_records(path: str = DEFAULT_FEEDBACK_PATH) -> list[dict[str, Any]]:
    """Kayıtlı tüm aktif öğrenme geri bildirimlerini okur."""
    if not os.path.exists(path):
        return []
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def summarize_feedback(path: str = DEFAULT_FEEDBACK_PATH) -> dict[str, int]:
    """Geri bildirim günlüğündeki toplam kayıt, düzeltilen FP ve eklenen FN sayılarını özetler."""
    records = load_feedback_records(path)
    return {
        "records": len(records),
        "rejected_fp": sum(len(r.get("rejected_fp", [])) for r in records),
        "added_fn": sum(len(r.get("added_fn", [])) for r in records),
        "accepted_total": sum(len(r.get("accepted_entities", [])) for r in records),
    }


def add_manual_entity_spans(
    text: str,
    value: str,
    label: str,
    existing_entities: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Kullanıcının elle bildirdiği (kaçırılan / FN) ifadeyi metindeki tüm geçişleriyle ekler."""
    val = value.strip()
    if not val:
        return list(existing_entities)

    updated = list(existing_entities)
    start_search = 0
    while True:
        idx = text.find(val, start_search)
        if idx == -1:
            break
        end_idx = idx + len(val)
        if not any(max(idx, e["start"]) < min(end_idx, e["end"]) for e in updated):
            updated.append({
                "value": val,
                "label": label,
                "start": idx,
                "end": end_idx,
                "source": "Manuel (FN)",
                "score": 1.0,
            })
        start_search = end_idx

    return sorted(updated, key=lambda x: x["start"])
