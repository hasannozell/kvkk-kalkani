"""Maskeleme, geri çözümleme, risk puanlama ve şifreli anahtar kasası testleri."""

import pytest

from core.masker import (
    calculate_kvkk_risk,
    deanonymize_text,
    decrypt_key_map,
    encrypt_key_map,
    is_encrypted_key_payload,
    mask_text,
)


def test_reversible_mask_and_deanonymize_roundtrip():
    text = "Ahmet Yılmaz aradı. Ahmet Yılmaz için TC: 10000000146."
    entities = [
        {"value": "Ahmet Yılmaz", "label": "PERSON", "start": 0, "end": 12},
        {"value": "Ahmet Yılmaz", "label": "PERSON", "start": 20, "end": 32},
        {"value": "10000000146", "label": "ID", "start": 42, "end": 53},
    ]
    masked, key_map = mask_text(text, entities, style="Geri Çözülebilir ([PERSON_1])")
    assert masked == "[PERSON_1] aradı. [PERSON_1] için TC: [ID_1]."
    assert key_map == {"[PERSON_1]": "Ahmet Yılmaz", "[ID_1]": "10000000146"}

    restored, count = deanonymize_text(masked, key_map)
    assert restored == text
    assert count == 3


def test_all_masking_styles():
    text = "Ali Veli maili ali.veli@ornek.com"
    entities = [
        {"value": "Ali Veli", "label": "PERSON", "start": 0, "end": 8},
        {"value": "ali.veli@ornek.com", "label": "EMAIL", "start": 15, "end": 33},
    ]
    m_tag, _ = mask_text(text, entities, style="Etiketli ([PERSON])")
    assert m_tag == "[PERSON] maili [EMAIL]"

    m_star, _ = mask_text(text, entities, style="Sansürlü (***)")
    assert m_star == "*** maili ***"

    m_partial, _ = mask_text(text, entities, style="Kısmi Maskeleme (A**** Y*****)")
    assert "A** V***" in m_partial
    assert "@ornek.com" in m_partial

    m_pseudo, _ = mask_text(text, entities, style="Sahte Veri (Pseudonymization)")
    assert "Ali Veli" not in m_pseudo
    assert "ali.veli@ornek.com" not in m_pseudo


def test_encrypt_and_decrypt_key_map():
    key_map = {"[PERSON_1]": "Ayşe Yılmaz", "[ID_1]": "10000000146"}
    encrypted = encrypt_key_map(key_map, "GizliParola!2026")
    assert is_encrypted_key_payload(encrypted) is True
    assert "Ayşe Yılmaz" not in str(encrypted)

    decrypted = decrypt_key_map(encrypted, "GizliParola!2026")
    assert decrypted == key_map

    with pytest.raises(ValueError):
        decrypt_key_map(encrypted, "YanlisParola")


def test_kvkk_risk_score_bounds():
    assert calculate_kvkk_risk([])[:2] == (0, "Temiz")
    score, level, _, _ = calculate_kvkk_risk(
        [
            {"label": "ID", "value": "10000000146"},
            {"label": "CREDIT_CARD", "value": "4000 0000 0000 0002"},
            {"label": "IBAN", "value": "TR33 0006 1005 1978 6457 8413 26"},
            {"label": "PERSON", "value": "Ahmet Yılmaz"},
        ]
    )
    assert score >= 75
    assert level == "Kritik Risk"
