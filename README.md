# KVKK / PII Anonimleştirme, k-Anonimlik, Akademik Analiz ve Canlı LLM Gizlilik Vekili Platformu

Türkçe ve İngilizce belgelerde kişisel verileri (PII) ve **KVKK Madde 6 Özel Nitelikli Verileri** hibrit yaklaşımla (**Regex + Matematiksel Doğrulama + Zero-Shot / Fine-Tuned GLiNER + opsiyonel Türkçe BERT**) tespit eden, format koruyarak anonimleştiren, Excel/CSV tablolarında **k-Anonimlik** sağlayan, görsel/taranmış belgelerde kalıcı karartma uygulayan ve kurumsal **KVKK 6698 PDF Sertifikası** üreten uçtan uca Doğal Dil İşleme platformu.

## Öne Çıkan Özellikler

### 1. Gelişmiş Tespit Motoru & KVKK Madde 6 (`core/`)
- **13 Kategori:** `PERSON`, `ID` (T.C. Kimlik algoritmalı), `TAX_ID` (10 haneli VKN algoritmalı), `PHONE`, `EMAIL`, `IBAN` (ISO 13616 MOD-97), `CREDIT_CARD` (Luhn), `LOCATION`, `DATE_OF_BIRTH`, `LICENSE_PLATE` (TR plaka), `IP_ADDRESS` (IPv4/MAC), `SENSITIVE_HEALTH` (**KVKK Madde 6** — kan grubu, klinik tanı/hastalık) ve `CUSTOM` (Kara/Beyaz Liste).
- **Sliding-Window Chunking:** Uzun belgelerde model token sınırından veri kaçırmayı önleyen örtüşmeli parçalama.
- **Türkçe KVKK Fine-Tuned GLiNER (`step4_finetune_gliner.py`):** `urchade/gliner_multi_pii-v1` modelinin Türkçe KVKK verisiyle ince ayarı ve PyTorch CPU/GPU/FP16/ONNX Runtime hız kıyaslaması.
- **Şifreli Anahtar Kasası:** PBKDF2-HMAC-SHA256 + Fernet (AES) parola korumalı geri çözüm anahtarı.

### 2. Belge, Görsel, Ses ve Tablo Anonimleştirme (`core/documents.py`, `core/vision.py`, `core/audio.py`, `core/tabular.py`)
- **Format Korumalı DOCX Maskeleme:** Paragraflar, **tablolar**, **üstbilgiler ve altbilgiler** içindeki verileri yazı tipi biçimini bozmadan maskeler ve üst verileri temizler.
- **Çoklu Ortam (Multi-Modal) Görsel & PDF Redaksiyonu:** PyMuPDF kalıcı katman silme + Metadata/XMP temizleme + EasyOCR metin karartma + OpenCV ile **kimlik/CV yüz fotoğrafı ve QR kod bulanıklaştırma** (*Gaussian Blur / Mozaik Pikselleştirme / Siyah*).
- **Çağrı Merkezi Ses Kaydı Anonimleştirme (`core/audio.py`):** `.wav` kayıtlarında yerel Whisper veya zaman hizalı dökümle PII saniyelerini tespit edip **1000 Hz bip tonu** veya **sessizle** sansürler, dalga formu grafiği ve PDF sertifikası üretir.
- **Excel (`.xlsx`) & CSV + k-Anonimlik:** Sütun bazlı otomatik KVKK profilleme, yaş/maaş/şehir genelleştirme, gerçek `k` değeri hesabı ve hedef `k` altı gruplar için `*` bastırma (*suppression*).
- **Belge Arası Tutarlılık (Cross-Document) & PDF Sertifika:** Toplu işlemde tüm belgeler boyunca tutarlı `[PERSON_1]` kodlaması ve SHA-256 özetli **KVKK 6698 Denetim Sertifikası (.pdf)**.

### 3. Kurumsal RBAC, SQLite Denetim İzi, Watchfolder, Chrome Eklentisi & API
- **Rol Bazlı Yetkilendirme (RBAC) & Kalıcı SQLite Günlüğü (`core/audit_db.py`):** `admin` (*KVKK Yöneticisi — tam yetki*) ve `analyst` (*Veri Analisti — sadece maskeleme, geri çözüm kilitli*) rolleri, PBKDF2-HMAC-SHA256 parola doğrulaması ve kalıcı `kvkk_audit.db` denetim izi.
- **Otomatik Klasör İzleyici (`watchfolder.py`):** Gelen klasörüne düşen tüm belgeleri arka planda otomatik maskeler, PDF sertifikası üretir ve SQLite'a işler.
- **Chrome Tarayıcı Eklentisi (`chrome_extension/`):** Manifest V3 eklentisiyle ChatGPT, Gemini ve Claude ekranlarında tek tıkla yerel API üzerinden maskeleme ve geri çözüm.
- **Canlı LLM Gizlilik Vekili (`core/llm_proxy.py`) & FastAPI (`api.py`):** `/health`, `/auth/login`, `/audit/stats`, `/audit/logs`, `/risk-score`, `/anonymize`, `/deanonymize`, `/tabular/anonymize`, `/proxy/prepare`, `/proxy/chat`, `/proxy/restore`, `/feedback/summary`.

---

## Hızlı Başlangıç

```bash
pip install -r requirements.txt

# 1. Web Platformu (7 Sekmeli Streamlit)
streamlit run app.py

# 2. FastAPI REST API (Swagger: http://localhost:8000/docs)
uvicorn api:app --reload --port 8000

# 3. CLI Kullanım Örnekleri
python cli.py scan ./belgeler --out ./anonim --cross-doc --certificate
python cli.py tabular musteriler.xlsx --out temiz.xlsx --k 3
python cli.py risk ./belgeler

# 4. Akademik Değerlendirme ve Türkçe KVKK Fine-Tuning
python step3_evaluate.py
python step4_finetune_gliner.py

# 5. Birim & API Testleri
pytest -v

# 6. Docker Compose (Streamlit + FastAPI birlikte)
docker compose up --build
```
