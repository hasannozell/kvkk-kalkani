"""Matematiksel doğrulama ve sentetik geçerli/geçersiz veri üreteçleri."""

import re


def validate_tc_no(tc: str) -> bool:
    """11 haneli T.C. Kimlik Numarası algoritma doğrulaması."""
    if not tc.isdigit() or len(tc) != 11 or tc[0] == "0":
        return False
    digits = [int(d) for d in tc]
    d10 = ((sum(digits[0:9:2]) * 7) - sum(digits[1:8:2])) % 10
    d11 = sum(digits[:10]) % 10
    return digits[9] == d10 and digits[10] == d11


def validate_vkn(vkn: str) -> bool:
    """10 haneli Türkiye Vergi Kimlik Numarası (VKN) algoritma doğrulaması."""
    cleaned = re.sub(r"\D", "", vkn)
    if len(cleaned) != 10:
        return False
    digits = [int(d) for d in cleaned]
    total = 0
    for i in range(9):
        tmp = (digits[i] + (9 - i)) % 10
        if tmp == 9:
            val = 9
        else:
            val = (tmp * (2 ** (9 - i))) % 9
        total += val
    check = (10 - (total % 10)) % 10
    return digits[9] == check


def validate_luhn(card_str: str) -> bool:
    """Kredi kartı numaraları için Luhn (Mod-10) doğrulaması."""
    digits = [int(d) for d in re.sub(r"\D", "", card_str)]
    if not (13 <= len(digits) <= 19):
        return False
    checksum = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def validate_tr_iban(iban_str: str) -> bool:
    """Türkiye IBAN (ISO 13616 MOD-97) matematiksel doğrulaması.

    Format: TR + 2 kontrol hanesi + 22 rakam (toplam 26 karakter).
    """
    cleaned = re.sub(r"[\s-]+", "", iban_str).upper()
    if not re.fullmatch(r"TR\d{24}", cleaned):
        return False
    rearranged = cleaned[4:] + cleaned[:4]
    numeric_parts = []
    for ch in rearranged:
        if ch.isdigit():
            numeric_parts.append(ch)
        else:
            numeric_parts.append(str(ord(ch) - ord("A") + 10))
    return int("".join(numeric_parts)) % 97 == 1


def validate_ipv4(ip_str: str) -> bool:
    """IPv4 adresinin 4 oktetinin de 0-255 aralığında olduğunu doğrular."""
    parts = ip_str.strip().split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        if not p.isdigit() or (len(p) > 1 and p.startswith("0")):
            return False
        if not (0 <= int(p) <= 255):
            return False
    return True


def make_valid_tc(prefix9: str) -> str:
    """İlk 9 haneden geçerli 11 haneli T.C. Kimlik No üretir."""
    if len(prefix9) != 9 or not prefix9.isdigit() or prefix9[0] == "0":
        raise ValueError("prefix9 0 ile başlamayan 9 rakam olmalıdır.")
    digits = [int(d) for d in prefix9]
    d10 = ((sum(digits[0:9:2]) * 7) - sum(digits[1:8:2])) % 10
    digits.append(d10)
    d11 = sum(digits) % 10
    digits.append(d11)
    return "".join(map(str, digits))


def make_invalid_tc(prefix9: str) -> str:
    """İlk 9 haneden algoritma dışı (geçersiz) 11 haneli sayı üretir."""
    valid = make_valid_tc(prefix9)
    wrong_last = str((int(valid[-1]) + 1) % 10)
    return valid[:-1] + wrong_last


def make_valid_vkn(prefix9: str) -> str:
    """İlk 9 rakamdan algoritma geçerli 10 haneli VKN üretir."""
    if len(prefix9) != 9 or not prefix9.isdigit():
        raise ValueError("prefix9 tam 9 rakam olmalıdır.")
    digits = [int(d) for d in prefix9]
    total = 0
    for i in range(9):
        tmp = (digits[i] + (9 - i)) % 10
        val = 9 if tmp == 9 else (tmp * (2 ** (9 - i))) % 9
        total += val
    check = (10 - (total % 10)) % 10
    return prefix9 + str(check)


def make_invalid_vkn(prefix9: str) -> str:
    """Algoritma dışı (geçersiz) 10 haneli VKN üretir."""
    valid = make_valid_vkn(prefix9)
    wrong_last = str((int(valid[-1]) + 1) % 10)
    return valid[:-1] + wrong_last


def make_valid_tr_iban(bban22: str, grouped: bool = True) -> str:
    """22 haneli hesap bölümünden MOD-97 geçerli TR IBAN üretir."""
    bban = re.sub(r"\D", "", bban22)
    if len(bban) != 22:
        raise ValueError("bban22 tam 22 rakam olmalıdır.")
    remainder = int(f"{bban}292700") % 97
    check = 98 - remainder
    raw = f"TR{check:02d}{bban}"
    if not grouped:
        return raw
    return " ".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def make_invalid_tr_iban(bban22: str, grouped: bool = True) -> str:
    """MOD-97 kontrolünden geçmeyen (aldatıcı) 26 karakterlik TR IBAN üretir."""
    raw = make_valid_tr_iban(bban22, grouped=False)
    bad_check = (int(raw[2:4]) + 1) % 97
    bad_raw = f"TR{bad_check:02d}{raw[4:]}"
    if not grouped:
        return bad_raw
    return " ".join(bad_raw[i : i + 4] for i in range(0, len(bad_raw), 4))


def make_valid_luhn_card(prefix15: str, grouped: bool = True) -> str:
    """İlk 15 haneden Luhn geçerli 16 haneli kart numarası üretir."""
    digits = [int(d) for d in re.sub(r"\D", "", prefix15)]
    if len(digits) != 15:
        raise ValueError("prefix15 tam 15 rakam olmalıdır.")
    for check in range(10):
        cand = "".join(map(str, digits)) + str(check)
        if validate_luhn(cand):
            if not grouped:
                return cand
            return " ".join(cand[i : i + 4] for i in range(0, 16, 4))
    raise RuntimeError("Geçerli Luhn kontrol hanesi hesaplanamadı.")


def make_invalid_luhn_card(prefix15: str, grouped: bool = True) -> str:
    """Luhn kontrolünden geçmeyen 16 haneli sayı üretir."""
    raw = make_valid_luhn_card(prefix15, grouped=False)
    wrong_last = str((int(raw[-1]) + 1) % 10)
    bad = raw[:-1] + wrong_last
    if not grouped:
        return bad
    return " ".join(bad[i : i + 4] for i in range(0, 16, 4))
