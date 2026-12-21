"""Matematiksel doğrulama testleri: T.C. Kimlik, Luhn ve TR IBAN MOD-97."""

import pytest

from core.validators import (
    make_invalid_luhn_card,
    make_invalid_tc,
    make_invalid_tr_iban,
    make_valid_luhn_card,
    make_valid_tc,
    make_valid_tr_iban,
    validate_luhn,
    validate_tc_no,
    validate_tr_iban,
)


def test_tc_validation_valid_and_invalid():
    valid = make_valid_tc("123456789")
    invalid = make_invalid_tc("123456789")
    assert validate_tc_no("10000000146") is True
    assert validate_tc_no(valid) is True
    assert validate_tc_no(invalid) is False
    assert validate_tc_no("01234567890") is False
    assert validate_tc_no("12345") is False
    assert validate_tc_no("1234567890a") is False


def test_luhn_validation():
    valid = make_valid_luhn_card("453201511283036")
    invalid = make_invalid_luhn_card("453201511283036")
    assert validate_luhn(valid) is True
    assert validate_luhn(invalid) is False
    assert validate_luhn("4000 0000 0000 0002") is True
    assert validate_luhn("1234") is False


def test_tr_iban_mod97_validation():
    # Standart Wikipedia geçerli TR IBAN örneği
    assert validate_tr_iban("TR33 0006 1005 1978 6457 8413 26") is True
    assert validate_tr_iban("TR330006100519786457841326") is True

    valid = make_valid_tr_iban("0006100519786457841326")
    invalid = make_invalid_tr_iban("0006100519786457841326")
    assert validate_tr_iban(valid) is True
    assert validate_tr_iban(invalid) is False
    assert validate_tr_iban("DE89 3704 0044 0532 0130 00") is False
    assert validate_tr_iban("TR33 1234") is False


def test_generators_raise_on_bad_lengths():
    with pytest.raises(ValueError):
        make_valid_tc("012345678")
    with pytest.raises(ValueError):
        make_valid_tr_iban("12345")
    with pytest.raises(ValueError):
        make_valid_luhn_card("12345")
