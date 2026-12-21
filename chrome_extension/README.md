# KVKK Kalkanı — Chrome Tarayıcı Eklentisi (Manifest V3)

ChatGPT, Gemini, Claude ve diğer yapay zeka araçlarına yazmadan önce kişisel verilerinizi **yerel FastAPI servisiniz (`http://localhost:8000`)** üzerinden otomatik gizler ve gelen yanıtı tek tıkla geri çözer.

## 3 Adımda Kurulum
1. Proje klasöründe yerel API'yi başlatın:
   ```bash
   uvicorn api:app --port 8000
   ```
2. Chrome'da adres çubuğuna `chrome://extensions` yazın ve sağ üstten **Geliştirici Modu (Developer Mode)** seçeneğini açın.
3. **Paketlenmemiş öğe yükle (Load unpacked)** butonuna tıklayıp bu `chrome_extension` klasörünü seçin.

## Kullanım
- **ChatGPT / Gemini / Claude üzerinde:** Sağ altta beliren **`🛡️ KVKK Maskele`** butonuna basarak yazdığınız istemi göndermeden önce tek tıkla maskeleyin; gelen yanıtı seçip **`🔓 Seçileni Çöz`** butonuyla panoya orijinal haliyle kopyalayın.
- **Herhangi bir web sitesinde:** Tarayıcı üst çubuğundaki KVKK Kalkanı simgesine tıklayarak açılır pencereden maskeleme ve geri çözüm yapabilirsiniz.
