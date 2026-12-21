"""Tespit motoru, chunking, birleştirme ve kullanıcı kuralı testleri."""

from core.detector import (
    apply_user_rules,
    merge_entities,
    predict_gliner,
    predict_regex,
    split_text_chunks,
)
from core.validators import (
    make_invalid_luhn_card,
    make_invalid_tc,
    make_invalid_tr_iban,
    make_valid_luhn_card,
    make_valid_tc,
    make_valid_tr_iban,
)


def test_regex_detects_valid_and_rejects_invalid_checksums():
    valid_tc = make_valid_tc("234567891")
    invalid_tc = make_invalid_tc("987654321")
    valid_iban = make_valid_tr_iban("0006100519786457841326")
    invalid_iban = make_invalid_tr_iban("0006100519786457841326")
    valid_card = make_valid_luhn_card("453201511283036")
    invalid_card = make_invalid_luhn_card("453201511283036")

    text = (
        f"TC: {valid_tc}, Sipariş: {invalid_tc}, "
        f"IBAN: {valid_iban}, Hatalı IBAN: {invalid_iban}, "
        f"Kart: {valid_card}, Hatalı Kart: {invalid_card}, "
        f"Tel: 0532 555 44 33, Mail: test@ornek.com, Doğum Tarihi: 14.05.1994."
    )
    ents = predict_regex(text, strict_tc=True, strict_iban=True)
    by_label = {(e["label"], e["value"]) for e in ents}

    assert ("ID", valid_tc) in by_label
    assert ("ID", invalid_tc) not in by_label
    assert ("IBAN", valid_iban) in by_label
    assert ("IBAN", invalid_iban) not in by_label
    assert ("CREDIT_CARD", valid_card) in by_label
    assert ("CREDIT_CARD", invalid_card) not in by_label
    assert ("PHONE", "0532 555 44 33") in by_label
    assert ("EMAIL", "test@ornek.com") in by_label
    assert ("DATE_OF_BIRTH", "14.05.1994") in by_label


def test_split_text_chunks_covers_entire_long_document():
    sentence = "Bu uzun sözleşme paragrafı test amacıyla tekrar edilmektedir. "
    long_text = sentence * 60 + "Son kişi: Mehmet Kaya."
    chunks = split_text_chunks(long_text, max_chars=500, overlap_chars=100)

    assert len(chunks) > 4
    assert chunks[0][0] == 0
    last_offset, last_chunk = chunks[-1]
    assert last_offset + len(last_chunk) == len(long_text)
    assert "Mehmet Kaya" in last_chunk
    for offset, chunk_str in chunks:
        assert long_text[offset : offset + len(chunk_str)] == chunk_str


def test_predict_gliner_chunking_preserves_global_offsets_and_deduplicates():
    class FakeGLiNER:
        def predict_entities(self, text, labels, threshold=0.5):
            found = []
            for target in ("Ahmet Yılmaz", "Zeynep Kaya"):
                idx = text.find(target)
                if idx != -1:
                    found.append(
                        {
                            "text": target,
                            "label": "person",
                            "start": idx,
                            "end": idx + len(target),
                            "score": 0.92,
                        }
                    )
            return found

    filler = "Normal kurumsal metin satırı. " * 45
    long_text = f"Başlangıçta Ahmet Yılmaz var. {filler} Bitişte Zeynep Kaya var."
    preds = predict_gliner(long_text, model=FakeGLiNER(), max_chunk_chars=400, overlap_chars=80)

    assert len(preds) == 2
    for p in preds:
        assert long_text[p["start"] : p["end"]] == p["value"]
    assert [p["value"] for p in preds] == ["Ahmet Yılmaz", "Zeynep Kaya"]


def test_merge_and_user_rules_blacklist_whitelist():
    text = "Proje-Apollo dosyası Ahmet Yılmaz ve Ankara şubesi için hazırlandı."
    regex_ents = []
    ai_ents = [
        {"value": "Ahmet Yılmaz", "label": "PERSON", "start": 21, "end": 33, "source": "GLiNER", "score": 0.95},
        {"value": "Ankara", "label": "LOCATION", "start": 37, "end": 43, "source": "GLiNER", "score": 0.91},
    ]
    merged = merge_entities(regex_ents, ai_ents)
    filtered = apply_user_rules(
        text,
        merged,
        selected_categories=["PERSON", "CUSTOM", "LOCATION"],
        blacklist=["Proje-Apollo"],
        whitelist=["Ankara"],
    )
    values = [(e["label"], e["value"]) for e in filtered]
    assert ("CUSTOM", "Proje-Apollo") in values
    assert ("PERSON", "Ahmet Yılmaz") in values
    assert ("LOCATION", "Ankara") not in values


def test_invalid_iban_does_not_trigger_false_credit_card():
    # IBAN içindeki '0006 ...' blokları kredi kartı olarak yanlış eşleşmemeli
    bad_ibans = [make_invalid_tr_iban(f"000610{i:016d}") for i in range(25)]
    text = " ".join(bad_ibans)
    ents = predict_regex(text, strict_tc=True, strict_iban=True)
    assert all(e["label"] != "CREDIT_CARD" for e in ents)
    assert all(e["label"] != "IBAN" for e in ents)
