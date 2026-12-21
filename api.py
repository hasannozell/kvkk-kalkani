"""KVKK / PII Anonimleştirme, k-Anonimlik ve Canlı LLM Gizlilik Vekili REST API (FastAPI)."""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from core.audit_db import (
    authenticate_user,
    can_deanonymize,
    get_audit_stats,
    init_db,
    log_audit_event,
    query_audit_logs,
)
from core.config import ALL_CATEGORIES, KVKK_ARTICLE6_CATEGORIES, MASK_STYLES
from core.detector import has_finetuned_gliner, run_detection
from core.feedback import summarize_feedback
from core.llm_proxy import DEFAULT_PRIVACY_SYSTEM_PROMPT, run_privacy_proxy_pipeline
from core.masker import (
    calculate_kvkk_risk,
    deanonymize_text,
    decrypt_key_map,
    encrypt_key_map,
    is_encrypted_key_payload,
    mask_text,
)
from core.tabular import anonymize_dataframe, profile_dataframe_pii

app = FastAPI(
    title="KVKK / PII Anonimleştirme API",
    description=(
        "Türkçe ve İngilizce metinlerde kişisel veri (PII) ve KVKK Madde 6 tespiti, "
        "tablo k-Anonimlik, şifreli geri çözümleme ve Canlı LLM Gizlilik Vekili servisi."
    ),
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

init_db()


class LoginRequest(BaseModel):
    username: str
    password: str


class DetectionRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Analiz edilecek ham metin")
    method: str = Field(
        default="hybrid",
        description="Tespit yöntemi: hybrid | gliner | gliner_ft | hybrid_ft | regex | bert | hybrid_bert",
    )
    threshold: float = Field(default=0.5, ge=0.05, le=0.99)
    strict_tc: bool = Field(default=True, description="T.C. Kimlik algoritma doğrulaması")
    strict_iban: bool = Field(default=True, description="TR IBAN MOD-97 doğrulaması")
    strict_vkn: bool = Field(default=True, description="TR VKN algoritma doğrulaması")
    selected_categories: list[str] = Field(default_factory=lambda: list(ALL_CATEGORIES))
    blacklist: list[str] = Field(default_factory=list)
    whitelist: list[str] = Field(default_factory=list)


class AnonymizeRequest(DetectionRequest):
    mask_style: str = Field(
        default="Geri Çözülebilir ([PERSON_1])",
        description=f"Maskeleme stili: {', '.join(MASK_STYLES)}",
    )
    encrypt_password: str | None = Field(
        default=None,
        description="Verilirse çözüm anahtarı PBKDF2+Fernet ile şifrelenerek döndürülür.",
    )


class DeanonymizeRequest(BaseModel):
    masked_text: str = Field(..., description="Geri çözülecek maskeli metin")
    key_map: dict[str, Any] = Field(
        ...,
        description="Düz çözüm anahtarı veya şifreli anahtar zarfı",
    )
    password: str | None = Field(default=None, description="Anahtar şifreliyse çözme parolası")


class ProxyPrepareRequest(DetectionRequest):
    system_instruction: str = Field(
        default=DEFAULT_PRIVACY_SYSTEM_PROMPT,
        description="LLM'e eklenecek gizlilik talimatı",
    )
    encrypt_password: str | None = None


class ProxyChatRequest(DetectionRequest):
    provider: str = Field(default="simulate", description="simulate | ollama | openai")
    model: str = Field(default="llama3.2")
    base_url: str = Field(default="http://localhost:11434")
    api_key: str = Field(default="")
    system_instruction: str = Field(default=DEFAULT_PRIVACY_SYSTEM_PROMPT)


class TabularAnonymizeRequest(BaseModel):
    rows: list[dict[str, Any]] = Field(..., min_length=1, description="JSON satır listesi")
    target_k: int = Field(default=3, ge=1, le=100)
    suppress_below_k: bool = Field(default=True)
    mask_style: str = Field(default="Geri Çözülebilir ([PERSON_1])")
    column_actions: dict[str, str] | None = Field(
        default=None,
        description="Opsiyonel sütun eylemleri (Maskele | Genelleştir | Koru | Sil). Boşsa otomatik profil çıkarılır.",
    )


@app.get("/health")
def health_check():
    """Servis sağlık durumunu, modelleri ve desteklenen kategorileri döndürür."""
    try:
        import torch

        cuda_available = torch.cuda.is_available()
    except Exception:
        cuda_available = False

    return {
        "status": "ok",
        "version": app.version,
        "cuda_available": cuda_available,
        "finetuned_gliner_available": has_finetuned_gliner(),
        "categories": ALL_CATEGORIES,
        "kvkk_article6_categories": sorted(KVKK_ARTICLE6_CATEGORIES),
        "mask_styles": MASK_STYLES,
    }


@app.get("/feedback/summary")
def feedback_summary():
    """Aktif öğrenme insan geri bildirim günlüğü özetini döndürür."""
    return summarize_feedback()


@app.post("/auth/login")
def auth_login(req: LoginRequest):
    """PBKDF2-HMAC-SHA256 ile kurumsal RBAC kullanıcı girişi doğrular."""
    user = authenticate_user(req.username, req.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Geçersiz kullanıcı adı veya parola.")
    return {
        **user,
        "can_deanonymize": can_deanonymize(user["role"]),
    }


@app.get("/audit/stats")
def audit_stats():
    """Kalıcı SQLite denetim günlüğü istatistiklerini döndürür."""
    return get_audit_stats()


@app.get("/audit/logs")
def audit_logs(limit: int = 50, username: str | None = None, action: str | None = None):
    """Kalıcı SQLite denetim kayıtlarını döndürür."""
    return {"logs": query_audit_logs(limit=limit, username=username, action=action)}


@app.post("/risk-score")
def risk_score(req: DetectionRequest):
    """Metindeki kişisel verileri tespit edip 0-100 KVKK risk skorunu hesaplar."""
    t0 = time.perf_counter()
    entities = run_detection(
        text=req.text,
        method=req.method,
        threshold=req.threshold,
        strict_tc=req.strict_tc,
        strict_iban=req.strict_iban,
        strict_vkn=req.strict_vkn,
        selected_categories=req.selected_categories,
        blacklist=req.blacklist,
        whitelist=req.whitelist,
    )
    score, level, _, _ = calculate_kvkk_risk(entities)
    counts = dict(sorted(Counter(e["label"] for e in entities).items()))
    has_art6 = any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in entities)
    return {
        "risk_score": score,
        "risk_level": level,
        "has_kvkk_article6": has_art6,
        "entity_count": len(entities),
        "category_counts": counts,
        "entities": entities,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
    }


@app.post("/anonymize")
def anonymize(req: AnonymizeRequest):
    """Metni anonimleştirir; isteğe bağlı olarak çözüm anahtarını parola ile şifreler."""
    t0 = time.perf_counter()
    entities = run_detection(
        text=req.text,
        method=req.method,
        threshold=req.threshold,
        strict_tc=req.strict_tc,
        strict_iban=req.strict_iban,
        strict_vkn=req.strict_vkn,
        selected_categories=req.selected_categories,
        blacklist=req.blacklist,
        whitelist=req.whitelist,
    )
    masked, key_map = mask_text(req.text, entities, style=req.mask_style)
    score, level, _, _ = calculate_kvkk_risk(entities)

    key_output: dict[str, Any] = key_map
    encrypted = False
    if key_map and req.encrypt_password:
        key_output = encrypt_key_map(key_map, req.encrypt_password)
        encrypted = True

    log_audit_event(
        username="api_client",
        role="api",
        action="API_ANONYMIZE",
        resource_name="api_text",
        method=req.method,
        entity_count=len(entities),
        risk_before=score,
        risk_after=0,
        has_article6=any(e["label"] in KVKK_ARTICLE6_CATEGORIES for e in entities),
    )

    return {
        "masked_text": masked,
        "entities": entities,
        "entity_count": len(entities),
        "risk_score": score,
        "risk_level": level,
        "key_map": key_output,
        "key_encrypted": encrypted,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
    }


@app.post("/deanonymize")
def deanonymize(req: DeanonymizeRequest):
    """Maskeli metni düz veya şifreli çözüm anahtarıyla orijinal verilerine döndürür."""
    raw_map = req.key_map
    if is_encrypted_key_payload(raw_map):
        if not req.password:
            raise HTTPException(
                status_code=400,
                detail="Çözüm anahtarı şifreli; 'password' alanı gereklidir.",
            )
        try:
            plain_map = decrypt_key_map(raw_map, req.password)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
    else:
        plain_map = {str(k): str(v) for k, v in raw_map.items()}

    restored, replaced_count = deanonymize_text(req.masked_text, plain_map)
    return {
        "restored_text": restored,
        "replaced_count": replaced_count,
    }


@app.post("/tabular/anonymize")
def tabular_anonymize(req: TabularAnonymizeRequest):
    """Tablo verisini otomatik PII profilleme, genelleştirme ve k-Anonimlik ile anonimleştirir."""
    df = pd.DataFrame(req.rows)
    profiles = profile_dataframe_pii(df, detect_fn=lambda t: run_detection(t, method="regex"))
    actions = req.column_actions or {p["Sütun"]: p["Eylem"] for p in profiles}
    types = {p["Sütun"]: p["Tespit Türü"] for p in profiles}

    anon_df, key_map, report = anonymize_dataframe(
        df,
        column_actions=actions,
        column_types=types,
        mask_style=req.mask_style,
        target_k=req.target_k,
        suppress_below_k=req.suppress_below_k,
    )
    return {
        "rows": anon_df.to_dict(orient="records"),
        "profiles": profiles,
        "k_anonymity_report": report,
        "key_map": key_map,
    }


@app.post("/proxy/prepare")
def proxy_prepare(req: ProxyPrepareRequest):
    """LLM Gizlilik Vekili — Adım 1: Ham kullanıcı istemini LLM'e güvenli gönderilecek hale getirir."""
    t0 = time.perf_counter()
    entities = run_detection(
        text=req.text,
        method=req.method,
        threshold=req.threshold,
        strict_tc=req.strict_tc,
        strict_iban=req.strict_iban,
        strict_vkn=req.strict_vkn,
        selected_categories=req.selected_categories,
        blacklist=req.blacklist,
        whitelist=req.whitelist,
    )
    masked, key_map = mask_text(req.text, entities, style="Geri Çözülebilir ([PERSON_1])")
    score, level, _, _ = calculate_kvkk_risk(entities)

    key_output: dict[str, Any] = key_map
    encrypted = False
    if key_map and req.encrypt_password:
        key_output = encrypt_key_map(key_map, req.encrypt_password)
        encrypted = True

    safe_prompt = f"{req.system_instruction}\n\n---\n{masked}" if req.system_instruction else masked
    return {
        "safe_prompt": safe_prompt,
        "masked_text": masked,
        "key_map": key_output,
        "key_encrypted": encrypted,
        "risk_score": score,
        "risk_level": level,
        "detected_count": len(entities),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
    }


@app.post("/proxy/chat")
def proxy_chat(req: ProxyChatRequest):
    """Uçtan uca Canlı LLM Gizlilik Vekili: Maskele -> Ollama/OpenAI/Simüle -> Otomatik Geri Çöz."""
    entities = run_detection(
        text=req.text,
        method=req.method,
        threshold=req.threshold,
        strict_tc=req.strict_tc,
        strict_iban=req.strict_iban,
        strict_vkn=req.strict_vkn,
        selected_categories=req.selected_categories,
        blacklist=req.blacklist,
        whitelist=req.whitelist,
    )
    try:
        return run_privacy_proxy_pipeline(
            raw_prompt=req.text,
            entities=entities,
            provider=req.provider,
            model=req.model,
            base_url=req.base_url,
            api_key=req.api_key,
            system_prompt=req.system_instruction,
        )
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"LLM bağlantı hatası: {err}") from err


@app.post("/proxy/restore")
def proxy_restore(req: DeanonymizeRequest):
    """LLM Gizlilik Vekili — Adım 2: LLM'den dönen anonim yanıtı orijinal verilerle geri çözer."""
    return deanonymize(req)
