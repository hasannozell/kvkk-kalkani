import json
import random
from faker import Faker
from datasets import load_dataset

fake = Faker("tr_TR")
random.seed(42)
Faker.seed(42)

# 1. Geçerli T.C. Kimlik No algoritmasına uygun sahte numara üreteci
def generate_tc_no():
    digits = [random.randint(1, 9)] + [random.randint(0, 9) for _ in range(8)]
    d10 = ((sum(digits[0:9:2]) * 7) - sum(digits[1:8:2])) % 10
    digits.append(d10)
    d11 = sum(digits) % 10
    digits.append(d11)
    return "".join(map(str, digits))

# Farklı gerçekçi Türk telefon formatları
def generate_tr_phone():
    op = random.choice(["530", "532", "535", "542", "544", "553", "555"])
    p1 = f"{random.randint(100, 999)}"
    p2 = f"{random.randint(10, 99)}"
    p3 = f"{random.randint(10, 99)}"
    formats = [
        f"0{op} {p1} {p2} {p3}",
        f"+90 {op} {p1} {p2} {p3}",
        f"0{op}{p1}{p2}{p3}",
        f"({op}) {p1}-{p2}-{p3}"
    ]
    return random.choice(formats)

# 2. Sentetik Türkçe KVKK Veri Seti Üretimi (100 Cümle)
def create_turkish_dataset(n=100):
    templates = [
        "Müşterimiz {PERSON}, {PHONE} numaralı telefondan aranmak istiyor.",
        "Başvuru sahibi {PERSON} (TC: {ID}) için onay maili {EMAIL} adresine iletildi.",
        "Lütfen {EMAIL} adresine fatura gönderin, iletişim: {PHONE}.",
        "{ID} kimlik numaralı {PERSON} isimli personel yarın izinlidir.",
        "Kargo teslimatı için {PERSON} ile {PHONE} üzerinden iletişime geçiniz.",
        "Sistem kaydı: Ad Soyad: {PERSON}, E-posta: {EMAIL}, Kimlik No: {ID}, Tel: {PHONE}.",
        "Acil durumda {PERSON} aranmalı ({PHONE}) veya {EMAIL} adresine yazılmalıdır.",
        "Sözleşme {ID} T.C. kimlik numaralı {PERSON} tarafından imzalanmıştır."
    ]

    data = []
    for i in range(n):
        template = random.choice(templates)
        values = {
            "PERSON": fake.name(),
            "PHONE": generate_tr_phone(),
            "EMAIL": fake.email(),
            "ID": generate_tc_no()
        }

        # Metni oluştururken her etiketin tam başlangıç/bitiş indeksini hesapla
        text = template
        entities = []
        for label in ["PERSON", "PHONE", "EMAIL", "ID"]:
            placeholder = "{" + label + "}"
            if placeholder in text:
                val = values[label]
                text = text.replace(placeholder, val, 1)

        # İndeksleri netleştir
        for label, val in values.items():
            start = text.find(val)
            if start != -1:
                entities.append({
                    "value": val,
                    "label": label,
                    "start": start,
                    "end": start + len(val)
                })

        entities.sort(key=lambda x: x["start"])
        data.append({"id": f"tr_{i+1}", "text": text, "entities": entities})

    with open("tr_kvkk_test.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Türkçe sentetik veri seti kaydedildi: tr_kvkk_test.json ({len(data)} örnek)")

# 3. AI4Privacy Veri Setini Standartlaştırıp Kaydetme (100 Cümle)
def create_ai4privacy_dataset(n=100):
    label_map = {
        "FIRSTNAME": "PERSON",
        "LASTNAME": "PERSON",
        "MIDDLENAME": "PERSON",
        "PHONENUMBER": "PHONE",
        "EMAIL": "EMAIL",
        "SSN": "ID",
        "IDCARD": "ID",
        "PASSPORT": "ID",
        "DRIVERLICENSE": "ID"
    }

    print("AI4Privacy verisi çekiliyor...")
    dataset = load_dataset("ai4privacy/pii-masking-200k", split="train", streaming=True)
    data = []

    for sample in dataset:
        mapped_entities = []
        for m in sample["privacy_mask"]:
            if m["label"] in label_map:
                mapped_entities.append({
                    "value": m["value"],
                    "label": label_map[m["label"]],
                    "start": m["start"],
                    "end": m["end"]
                })
        # Sadece hedef 4 etiketimizden en az birini içeren örnekleri alalım
        if mapped_entities:
            data.append({
                "id": f"en_{len(data)+1}",
                "text": sample["source_text"],
                "entities": mapped_entities
            })
        if len(data) >= n:
            break

    with open("en_ai4privacy_test.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"AI4Privacy standart veri seti kaydedildi: en_ai4privacy_test.json ({len(data)} örnek)")

if __name__ == "__main__":
    create_turkish_dataset(100)
    create_ai4privacy_dataset(100)