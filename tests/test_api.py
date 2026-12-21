"""FastAPI REST API uç nokta testleri."""

from fastapi.testclient import TestClient

from api import app

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "PERSON" in data["categories"]


def test_anonymize_and_deanonymize_encrypted_flow():
    payload = {
        "text": "Müşteri TC: 10000000146, e-posta: ahmet@ornek.com, tel: 0532 555 44 33.",
        "method": "regex",
        "mask_style": "Geri Çözülebilir ([PERSON_1])",
        "encrypt_password": "TestPassword123!",
    }
    resp = client.post("/anonymize", json=payload)
    assert resp.status_code == 200
    body = resp.json()

    assert body["key_encrypted"] is True
    assert "10000000146" not in body["masked_text"]
    assert body["risk_score"] > 0

    # Parola olmadan reddedilmeli
    bad_resp = client.post(
        "/deanonymize",
        json={"masked_text": body["masked_text"], "key_map": body["key_map"]},
    )
    assert bad_resp.status_code == 400

    # Doğru parola ile geri çözülmeli
    ok_resp = client.post(
        "/deanonymize",
        json={
            "masked_text": body["masked_text"],
            "key_map": body["key_map"],
            "password": "TestPassword123!",
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["restored_text"] == payload["text"]


def test_proxy_prepare_and_restore():
    prep = client.post(
        "/proxy/prepare",
        json={
            "text": "Fatura ahmet@ornek.com adresine ve 10000000146 kimlik no ile kesilsin.",
            "method": "regex",
        },
    )
    assert prep.status_code == 200
    data = prep.json()
    assert "ahmet@ornek.com" not in data["safe_prompt"]
    assert "[EMAIL_1]" in data["safe_prompt"]

    fake_llm_reply = "Sayın yetkili, [EMAIL_1] adresine [ID_1] numaralı fatura iletildi."
    restored = client.post(
        "/proxy/restore",
        json={"masked_text": fake_llm_reply, "key_map": data["key_map"]},
    )
    assert restored.status_code == 200
    assert "ahmet@ornek.com" in restored.json()["restored_text"]
    assert "10000000146" in restored.json()["restored_text"]
