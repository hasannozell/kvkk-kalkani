"""Paylaşılan sabitler, renk paletleri, risk ağırlıkları ve Türkçe metin yardımcıları."""

import re

ALL_CATEGORIES = [
    "PERSON",
    "ID",
    "TAX_ID",
    "PHONE",
    "EMAIL",
    "IBAN",
    "CREDIT_CARD",
    "LOCATION",
    "DATE_OF_BIRTH",
    "LICENSE_PLATE",
    "IP_ADDRESS",
    "SENSITIVE_HEALTH",
    "CUSTOM",
]

# KVKK Madde 6 — Özel Nitelikli Kişisel Veri kategorileri
KVKK_ARTICLE6_CATEGORIES = {"SENSITIVE_HEALTH"}

# KVKK Hassasiyet Ağırlıkları (Benzersiz veri başına puan, tavan 100)
RISK_WEIGHTS = {
    "SENSITIVE_HEALTH": 30,  # KVKK Madde 6 (Özel Nitelikli Kişisel Veri)
    "ID": 25,
    "CREDIT_CARD": 25,
    "IBAN": 20,
    "TAX_ID": 18,
    "CUSTOM": 12,
    "LICENSE_PLATE": 12,
    "PHONE": 10,
    "DATE_OF_BIRTH": 10,
    "IP_ADDRESS": 10,
    "PERSON": 8,
    "EMAIL": 8,
    "LOCATION": 8,
}

# Renk paleti (Kategori -> (Arka Plan, Yazı Rengi))
LABEL_COLORS = {
    "PERSON": ("#DBEAFE", "#1E40AF"),
    "ID": ("#FEE2E2", "#991B1B"),
    "TAX_ID": ("#FFE4E6", "#9F1239"),
    "PHONE": ("#DCFCE7", "#166534"),
    "EMAIL": ("#FFEDD5", "#9A3412"),
    "IBAN": ("#F3E8FF", "#6B21A8"),
    "CREDIT_CARD": ("#FCE7F3", "#9D174D"),
    "LOCATION": ("#E0F2FE", "#075985"),
    "DATE_OF_BIRTH": ("#FEF3C7", "#92400E"),
    "LICENSE_PLATE": ("#CCFBF1", "#115E59"),
    "IP_ADDRESS": ("#E0E7FF", "#3730A3"),
    "SENSITIVE_HEALTH": ("#FECACA", "#7F1D1D"),
    "CUSTOM": ("#E2E8F0", "#0F172A"),
}

GLINER_MODEL_NAME = "urchade/gliner_multi_pii-v1"
GLINER_FINETUNED_DIR = "models/gliner_tr_kvkk_ft"
TURKISH_BERT_MODEL_NAME = "savasy/bert-base-turkish-ner-cased"

GLINER_LABELS = [
    "person",
    "phone number",
    "email",
    "id card",
    "passport number",
    "social security number",
    "driver license",
    "iban",
    "credit card number",
    "address",
    "date of birth",
]

GLINER_TO_STD = {
    "person": "PERSON",
    "phone number": "PHONE",
    "email": "EMAIL",
    "id card": "ID",
    "passport number": "ID",
    "social security number": "ID",
    "driver license": "ID",
    "iban": "IBAN",
    "credit card number": "CREDIT_CARD",
    "address": "LOCATION",
    "date of birth": "DATE_OF_BIRTH",
}

TURKISH_BERT_TO_STD = {
    "PER": "PERSON",
    "PERSON": "PERSON",
    "LOC": "LOCATION",
    "LOCATION": "LOCATION",
}

MASK_STYLES = [
    "Geri Çözülebilir ([PERSON_1])",
    "Etiketli ([PERSON])",
    "Kısmi Maskeleme (A**** Y*****)",
    "Sahte Veri (Pseudonymization)",
    "Sansürlü (***)",
]


def tr_lower(s: str) -> str:
    """Türkçe büyük/küçük harf uyumlu küçük harfe çevirme."""
    return s.replace("İ", "i").replace("I", "ı").lower()


def parse_term_list(raw: str) -> list[str]:
    """Virgül, noktalı virgül veya satır sonu ile ayrılmış terim listesini ayırır."""
    if not raw or not raw.strip():
        return []
    terms = re.split(r"[,;\n]+", raw)
    return [t.strip() for t in terms if t.strip()]
