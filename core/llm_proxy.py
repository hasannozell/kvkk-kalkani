"""Canlı LLM Gizlilik Vekili (Privacy Proxy) — Ollama, OpenAI-uyumlu API ve Çevrimdışı Simülasyon."""

from __future__ import annotations

from typing import Any

import requests

from core.masker import calculate_kvkk_risk, deanonymize_text, mask_text

DEFAULT_PRIVACY_SYSTEM_PROMPT = (
    "Aşağıdaki metinde [PERSON_1], [ID_1], [IBAN_1], [EMAIL_1] gibi anonim yer tutucular bulunmaktadır. "
    "Yanıtında bu yer tutucuları kesinlikle değiştirmeden, eksiltmeden ve çevirmeden aynen koru."
)


def call_ollama_chat(
    prompt: str,
    model: str = "llama3.2",
    base_url: str = "http://localhost:11434",
    system_prompt: str = DEFAULT_PRIVACY_SYSTEM_PROMPT,
    timeout: int = 60,
) -> str:
    """Yerel Ollama sunucusuna (/api/chat) maskelenmiş istem gönderir."""
    url = base_url.rstrip("/") + "/api/chat"
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }
    resp = requests.post(url, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    return str(data.get("message", {}).get("content", "")).strip()


def call_openai_compatible_chat(
    prompt: str,
    model: str,
    api_key: str,
    base_url: str = "https://api.openai.com/v1",
    system_prompt: str = DEFAULT_PRIVACY_SYSTEM_PROMPT,
    timeout: int = 60,
) -> str:
    """OpenAI-uyumlu herhangi bir LLM API'sine (/chat/completions) maskelenmiş istem gönderir."""
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Content-Type": "application/json",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": model,
        "temperature": 0.3,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise ValueError("LLM yanıtında 'choices' alanı bulunamadı.")
    return str(choices[0].get("message", {}).get("content", "")).strip()


def simulate_llm_reply(key_map: dict[str, str]) -> str:
    """Çevrimdışı sunum ve demo için yer tutucuları koruyan kurumsal LLM yanıtı simüle eder."""
    tokens = list(key_map.keys())
    p_tok = next((t for t in tokens if t.startswith("[PERSON_")), "[PERSON_1]")
    id_tok = next((t for t in tokens if t.startswith("[ID_")), "[ID_1]")
    iban_tok = next((t for t in tokens if t.startswith("[IBAN_")), "[IBAN_1]")
    mail_tok = next((t for t in tokens if t.startswith("[EMAIL_")), "[EMAIL_1]")
    tel_tok = next((t for t in tokens if t.startswith("[PHONE_")), "[PHONE_1]")
    return (
        f"Sayın {p_tok},\n\n"
        f"{id_tok} kimlik numarası ile ilettiğiniz talebiniz incelenmiş ve onaylanmıştır. "
        f"İlgili ödeme işlemi en geç 3 iş günü içinde {iban_tok} hesabınıza aktarılacaktır.\n"
        f"Bilgilendirme {mail_tok} adresine gönderilecek olup gerekmesi halinde {tel_tok} "
        f"numarasından sizinle irtibata geçilecektir.\n\nSaygılarımızla,\nMüşteri İlişkileri Birimi"
    )


def run_privacy_proxy_pipeline(
    raw_prompt: str,
    entities: list[dict[str, Any]],
    provider: str = "simulate",
    model: str = "llama3.2",
    base_url: str = "http://localhost:11434",
    api_key: str = "",
    system_prompt: str = DEFAULT_PRIVACY_SYSTEM_PROMPT,
) -> dict[str, Any]:
    """Uçtan uca Maskele → LLM'e Gönder → Otomatik Geri Çöz hattını yürütür."""
    masked_prompt, key_map = mask_text(raw_prompt, entities, style="Geri Çözülebilir ([PERSON_1])")
    risk_before, level_before, _, _ = calculate_kvkk_risk(entities)

    if provider == "ollama":
        llm_masked_reply = call_ollama_chat(
            masked_prompt, model=model, base_url=base_url, system_prompt=system_prompt
        )
    elif provider == "openai":
        llm_masked_reply = call_openai_compatible_chat(
            masked_prompt, model=model, api_key=api_key, base_url=base_url, system_prompt=system_prompt
        )
    else:
        llm_masked_reply = simulate_llm_reply(key_map)

    restored_reply, replaced_count = deanonymize_text(llm_masked_reply, key_map)
    return {
        "masked_prompt": masked_prompt,
        "key_map": key_map,
        "risk_before": risk_before,
        "level_before": level_before,
        "llm_masked_reply": llm_masked_reply,
        "restored_reply": restored_reply,
        "replaced_count": replaced_count,
    }
