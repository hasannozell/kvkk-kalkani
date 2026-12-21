"""Maskeleme, geri çözümleme, KVKK risk puanlama, HTML vurgulama ve şifreli anahtar kasası."""

from __future__ import annotations

import base64
import html
import json
import os
from collections import Counter
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from faker import Faker

from core.config import KVKK_ARTICLE6_CATEGORIES, LABEL_COLORS, RISK_WEIGHTS, tr_lower
from core.validators import make_valid_luhn_card, make_valid_tc, make_valid_tr_iban, make_valid_vkn

_fake = Faker("tr_TR")

KDF_ITERATIONS = 480_000


def calculate_kvkk_risk(entities: list[dict[str, Any]]) -> tuple[int, str, str, str]:
    """Benzersiz kişisel verilere göre 0-100 arası KVKK risk skoru ve seviye döndürür."""
    if not entities:
        return 0, "Temiz", "#166534", "#DCFCE7"

    unique_pairs = {(e["label"], tr_lower(e["value"].strip())) for e in entities}
    raw_score = sum(RISK_WEIGHTS.get(lbl, 8) for lbl, _ in unique_pairs)
    score = min(100, raw_score)

    if score >= 75:
        return score, "Kritik Risk", "#991B1B", "#FEE2E2"
    elif score >= 50:
        return score, "Yüksek Risk", "#9A3412", "#FFEDD5"
    elif score >= 25:
        return score, "Orta Risk", "#92400E", "#FEF3C7"
    else:
        return score, "Düşük Risk", "#1E40AF", "#DBEAFE"


def render_risk_banner_html(entities: list[dict[str, Any]]) -> str:
    """KVKK Risk Seviyesi özet bandı için HTML üretir."""
    score, level, fg, bg = calculate_kvkk_risk(entities)
    counts = Counter(e["label"] for e in entities)
    has_art6 = any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in entities)
    art6_badge = (
        ' <span style="background:#7F1D1D; color:#FFF; padding:2px 8px; border-radius:999px; '
        'font-size:0.8em; margin-left:6px;">KVKK Md.6 Özel Nitelikli Veri</span>'
        if has_art6
        else ""
    )
    summary = (
        ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
        if counts
        else "Kişisel veri bulunmadı"
    )
    return (
        f'<div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; '
        f'gap:12px; padding:12px 16px; border-radius:8px; background:{bg}; border:1px solid {fg}33; '
        f'color:{fg}; margin-bottom:12px;">'
        f'<div><strong style="font-size:1.05em;">KVKK Risk Seviyesi: {level}</strong>{art6_badge} '
        f'<span style="opacity:0.9;">({summary})</span></div>'
        f'<div style="font-weight:700; font-size:1.15em;">Risk Skoru: {score} / 100</div>'
        f"</div>"
    )


def render_highlighted_html(text: str, entities: list[dict[str, Any]]) -> str:
    """Tespit edilen kişisel verileri renkli etiketlerle metin içinde vurgular."""
    parts = []
    last_idx = 0
    for ent in sorted(entities, key=lambda x: x["start"]):
        parts.append(html.escape(text[last_idx : ent["start"]]))
        bg, fg = LABEL_COLORS.get(ent["label"], ("#E5E7EB", "#1F2937"))
        val_esc = html.escape(ent["value"])
        parts.append(
            f'<span style="background-color:{bg}; color:{fg}; padding:2px 6px; '
            f'border-radius:4px; font-weight:600; margin:0 2px;">'
            f'{val_esc} <sub style="font-size:0.7em; opacity:0.85;">{ent["label"]}</sub></span>'
        )
        last_idx = ent["end"]
    parts.append(html.escape(text[last_idx:]))
    body = "".join(parts).replace("\n", "<br>")
    return (
        '<div style="line-height:1.8; padding:14px; border:1px solid #E5E7EB; '
        f'border-radius:8px; background:#FFFFFF; color:#111827;">{body}</div>'
    )


def escape_markdown(text: str) -> str:
    """Streamlit Markdown çıktısında yıldız ve alt çizgi bozulmalarını önler."""
    return text.replace("\\", "\\\\").replace("*", r"\*").replace("_", r"\_")


def partial_mask(val: str, label: str) -> str:
    """Değerin sadece küçük bir kısmını açık bırakarak kısmi maskeleme uygular."""
    if label == "EMAIL" and "@" in val:
        local, domain = val.split("@", 1)
        masked_local = local[:2] + "*" * max(3, len(local) - 2)
        return f"{masked_local}@{domain}"
    elif label == "PERSON":
        return " ".join(
            w[0] + "*" * (len(w) - 1) if len(w) > 1 else "*" for w in val.split()
        )
    elif label in ("PHONE", "ID", "TAX_ID", "IBAN", "CREDIT_CARD", "IP_ADDRESS") and len(val) > 6:
        return val[:4] + "*" * (len(val) - 6) + val[-2:]
    elif label == "LICENSE_PLATE" and len(val) >= 5:
        return val[:2] + " *** " + val[-2:]
    return val[0] + "*" * max(2, len(val) - 2) + val[-1] if len(val) > 2 else "***"


def generate_pseudonym(val: str, label: str, cache: dict[tuple[str, str], str]) -> str:
    """Aynı değer için belge içinde tutarlı sahte veri (pseudonym) üretir."""
    key = (label, val)
    if key in cache:
        return cache[key]
    if label == "PERSON":
        rep = _fake.name()
    elif label == "EMAIL":
        rep = _fake.email()
    elif label == "PHONE":
        rep = (
            f"05{_fake.random_int(30, 55)} {_fake.random_int(100, 999)} "
            f"{_fake.random_int(10, 99)} {_fake.random_int(10, 99)}"
        )
    elif label == "ID":
        prefix9 = f"{_fake.random_int(1, 9)}{_fake.random_int(10000000, 99999999)}"
        rep = make_valid_tc(prefix9)
    elif label == "IBAN":
        bban22 = "000610" + "".join(str(_fake.random_int(0, 9)) for _ in range(16))
        rep = make_valid_tr_iban(bban22, grouped=True)
    elif label == "CREDIT_CARD":
        prefix15 = "4" + "".join(str(_fake.random_int(0, 9)) for _ in range(14))
        rep = make_valid_luhn_card(prefix15, grouped=True)
    elif label == "LOCATION":
        rep = _fake.city()
    elif label == "DATE_OF_BIRTH":
        rep = _fake.date_of_birth(minimum_age=20, maximum_age=60).strftime("%d.%m.%Y")
    elif label == "TAX_ID":
        prefix9 = f"{_fake.random_int(100000000, 999999999)}"
        rep = make_valid_vkn(prefix9)
    elif label == "LICENSE_PLATE":
        rep = f"{_fake.random_int(1, 81):02d} ABC {_fake.random_int(100, 999)}"
    elif label == "IP_ADDRESS":
        rep = f"10.{_fake.random_int(0, 255)}.{_fake.random_int(0, 255)}.{_fake.random_int(1, 254)}"
    elif label == "SENSITIVE_HEALTH":
        rep = "[ÖZEL_NİTELİKLİ_SAĞLIK_VERİSİ]"
    else:
        rep = f"[{label}]"
    cache[key] = rep
    return rep


def mask_text(
    text: str,
    entities: list[dict[str, Any]],
    style: str = "Geri Çözülebilir ([PERSON_1])",
    shared_state: dict[str, Any] | None = None,
) -> tuple[str, dict[str, str]]:
    """Metindeki kişisel verileri seçilen stile göre maskeler.

    ``shared_state`` verilirse birden fazla paragraf/hücre boyunca aynı kişi için
    tutarlı ``[PERSON_1]`` veya sahte veri üretimi korunur.
    """
    state = shared_state if shared_state is not None else {}
    counters: dict[str, int] = state.setdefault("counters", {})
    val_to_token: dict[tuple[str, str], str] = state.setdefault("val_to_token", {})
    key_map: dict[str, str] = state.setdefault("key_map", {})
    pseudo_cache: dict[tuple[str, str], str] = state.setdefault("pseudo_cache", {})

    ent_tokens: dict[tuple[int, int], str] = {}
    if style == "Geri Çözülebilir ([PERSON_1])":
        for ent in sorted(entities, key=lambda x: x["start"]):
            pair = (ent["label"], ent["value"])
            if pair not in val_to_token:
                counters[ent["label"]] = counters.get(ent["label"], 0) + 1
                token = f"[{ent['label']}_{counters[ent['label']]}]"
                val_to_token[pair] = token
                key_map[token] = ent["value"]
            ent_tokens[(ent["start"], ent["end"])] = val_to_token[pair]

    masked = text
    for ent in sorted(entities, key=lambda x: x["start"], reverse=True):
        if style == "Geri Çözülebilir ([PERSON_1])":
            rep = ent_tokens[(ent["start"], ent["end"])]
        elif style == "Etiketli ([PERSON])":
            rep = f"[{ent['label']}]"
        elif style == "Sansürlü (***)":
            rep = "***"
        elif style == "Kısmi Maskeleme (A**** Y*****)":
            rep = partial_mask(ent["value"], ent["label"])
        else:
            rep = generate_pseudonym(ent["value"], ent["label"], pseudo_cache)
        masked = masked[: ent["start"]] + rep + masked[ent["end"] :]

    return masked, dict(key_map)


def deanonymize_text(masked_text: str, key_map: dict[str, str]) -> tuple[str, int]:
    """Geri çözülebilir etiketleri çözüm anahtarıyla orijinal verilerine döndürür."""
    restored = masked_text
    total_replaced = 0
    for token, original_val in sorted(key_map.items(), key=lambda x: len(x[0]), reverse=True):
        cnt = restored.count(token)
        if cnt > 0:
            restored = restored.replace(token, str(original_val))
            total_replaced += cnt
    return restored, total_replaced


def _derive_fernet_key(password: str, salt: bytes, iterations: int = KDF_ITERATIONS) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def is_encrypted_key_payload(payload: Any) -> bool:
    """Yüklenen JSON çözüm anahtarının şifreli zarf olup olmadığını kontrol eder."""
    return isinstance(payload, dict) and payload.get("encrypted") is True and "token" in payload


def encrypt_key_map(key_map: dict[str, str], password: str) -> dict[str, Any]:
    """Çözüm anahtarını parola türetmeli PBKDF2-HMAC-SHA256 + Fernet ile şifreler."""
    if not password:
        raise ValueError("Şifreleme için boş olmayan bir parola gereklidir.")
    salt = os.urandom(16)
    fernet = Fernet(_derive_fernet_key(password, salt, KDF_ITERATIONS))
    plaintext = json.dumps(key_map, ensure_ascii=False).encode("utf-8")
    token = fernet.encrypt(plaintext).decode("utf-8")
    return {
        "encrypted": True,
        "algorithm": "PBKDF2-HMAC-SHA256 + Fernet (AES-128-CBC + HMAC-SHA256)",
        "iterations": KDF_ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "token": token,
    }


def decrypt_key_map(payload: dict[str, Any], password: str) -> dict[str, str]:
    """Şifreli çözüm anahtarı zarfını parola ile açar."""
    if not is_encrypted_key_payload(payload):
        raise ValueError("Geçerli bir şifreli anahtar formatı değil.")
    if not password:
        raise ValueError("Şifreli anahtarı açmak için parola gereklidir.")
    try:
        salt = base64.b64decode(payload["salt"])
        iterations = int(payload.get("iterations", KDF_ITERATIONS))
        fernet = Fernet(_derive_fernet_key(password, salt, iterations))
        raw = fernet.decrypt(payload["token"].encode("utf-8"))
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Çözülen anahtar sözlük formatında değil.")
        return {str(k): str(v) for k, v in data.items()}
    except InvalidToken as exc:
        raise ValueError("Parola hatalı veya şifreli anahtar dosyası bozulmuş.") from exc
