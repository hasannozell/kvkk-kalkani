from datasets import load_dataset
import re
from gliner import GLiNER

# 1. AI4Privacy veri kümesinden sadece ilk 20 örneği hızlıca çekelim (tüm seti indirmeden)
print("Veri kümesi yükleniyor...")
dataset = load_dataset("ai4privacy/pii-masking-200k", split="train", streaming=True)
samples = list(dataset.take(10))

# İlk örneğin yapısını inceleyelim
first_sample = samples[0]
print("\n--- ÖRNEK VERİ YAPISI ---")
print("Orijinal Metin:", first_sample["source_text"])
print("Maskelenmiş Metin:", first_sample["target_text"])
print("Gerçek Etiketler (Ground Truth):", first_sample["privacy_mask"])

# 2. Basit Kural Tabanlı (Regex) Fonksiyonu
def regex_masker(text):
    patterns = {
        "EMAIL": r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        "PHONE": r"(\+?\d{1,3}[\s-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2,4}",
        "ID_OR_CARD": r"\b\d{11,16}\b"
    }
    found = []
    for label, pattern in patterns.items():
        for match in re.finditer(pattern, text):
            found.append({"text": match.group(), "label": label, "start": match.start(), "end": match.end()})
    return found

# 3. Hazır Varlık Tanıyıcı Model (GLiNER PII)
print("\nHazır PII modeli yükleniyor...")
model = GLiNER.from_pretrained("urchade/gliner_multi_pii-v1")
target_labels = ["person", "phone number", "email", "id card", "passport number"]

# İlk 3 örnek üzerinde iki yöntemi yan yana görelim
print("\n--- İLK KARŞILAŞTIRMA SONUÇLARI ---")
for i, sample in enumerate(samples[:3]):
    text = sample["source_text"]
    print(f"\n[Metin {i+1}]: {text}")
    print(" -> Gerçek Etiketler:", [(m["value"], m["label"]) for m in sample["privacy_mask"]])
    print(" -> Regex Buldukları:", [(r["text"], r["label"]) for r in regex_masker(text)])
    
    ner_preds = model.predict_entities(text, target_labels, threshold=0.5)
    print(" -> Model Buldukları:", [(p["text"], p["label"], round(p["score"], 2)) for p in ner_preds])