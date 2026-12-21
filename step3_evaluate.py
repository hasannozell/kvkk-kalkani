"""Kapsamlı Akademik Değerlendirme ve Deney Hattı.

Kapsam:
1. 4 Değerlendirme Veri Seti:
   - Türkçe Sentetik KVKK (100 metin, 4 etiket)
   - Türkçe Zorlayıcı / Edge-Case (25 metin, 4 etiket)
   - Türkçe Gerçekçi Kurumsal Benchmark (60 metin, 8 etiket + negatif örnekler)
   - İngilizce AI4Privacy (100 metin, bitişik PERSON span birleştirmeli, 4 etiket)
2. Yöntemler:
   - Regex, GLiNER (Chunking), Hibrit (Regex + GLiNER)
   - Yerel önbellekte mevcutsa otomatik olarak: Türkçe BERT ve BERT + Regex
3. Metrikler:
   - Hem Esnek (Overlap) hem Katı (Exact Span Match) Precision, Recall, F1 ve hız (ms)
   - Güven Eşiği (Threshold) Hassasiyet Analizi (0.20 - 0.80)
4. Ablasyon & Dayanıklılık Deneyleri:
   - Uzun Belge Chunking Ablasyonu (Tek Geçiş vs. Örtüşmeli Parçalama)
   - OCR Gürültü Dayanıklılık Deneyi (Dijital vs. Temiz Tarama vs. Gürültülü/Bulanık Tarama)
"""

from __future__ import annotations

import io
import json
import os
import random
import re
import time
from typing import Any

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from core.config import GLINER_LABELS, GLINER_TO_STD, TURKISH_BERT_MODEL_NAME
from core.detector import (
    filter_gliner_raw,
    load_gliner_model,
    load_turkish_bert_pipeline,
    merge_entities,
    predict_gliner_raw,
    predict_regex,
    predict_turkish_bert,
)
from core.documents import load_ocr_reader, run_ocr_on_pil_image
from core.validators import (
    make_invalid_luhn_card,
    make_invalid_tc,
    make_invalid_tr_iban,
    make_valid_luhn_card,
    make_valid_tc,
    make_valid_tr_iban,
)

FOUR_LABELS = ["PERSON", "PHONE", "EMAIL", "ID"]
EIGHT_LABELS = [
    "PERSON",
    "PHONE",
    "EMAIL",
    "ID",
    "IBAN",
    "CREDIT_CARD",
    "LOCATION",
    "DATE_OF_BIRTH",
]

GLINER_4_LABELS = [
    "person",
    "phone number",
    "email",
    "id card",
    "passport number",
    "social security number",
    "driver license",
]
GLINER_4_MAP = {k: GLINER_TO_STD[k] for k in GLINER_4_LABELS}


# ---------------------------------------------------------------------------
# 1. Veri Seti Üreticileri
# ---------------------------------------------------------------------------
def build_sample(sample_id: str, category: str, segments: list) -> dict[str, Any]:
    text = ""
    entities = []
    for seg in segments:
        if isinstance(seg, tuple):
            val, label = seg
            start = len(text)
            text += val
            end = len(text)
            entities.append({"value": val, "label": label, "start": start, "end": end})
        else:
            text += seg
    return {"id": sample_id, "category": category, "text": text, "entities": entities}


def create_edge_case_dataset(path: str = "tr_edge_cases.json") -> list[dict[str, Any]]:
    samples = [
        # A. Küçük harfle yazılmış isimler
        build_sample("edge_01", "Kucuk Harf Isim", [
            "müşteri ", ("ahmet kaya", "PERSON"), " ile ", ("0532 411 22 33", "PHONE"), " numarasından görüşüldü."
        ]),
        build_sample("edge_02", "Kucuk Harf Isim", [
            "lütfen ", ("zeynep demir", "PERSON"), " adına faturayı ", ("zeynep.demir@sirket.com.tr", "EMAIL"), " adresine atın."
        ]),
        build_sample("edge_03", "Kucuk Harf Isim", [
            "toplantıya ", ("murat çetin", "PERSON"), " ve ", ("elif aksoy", "PERSON"), " katılacak."
        ]),
        build_sample("edge_04", "Kucuk Harf Isim", [
            "kargo teslim alan kişi: ", ("burak şahin", "PERSON"), ", tel: ", ("05445556677", "PHONE")
        ]),
        # B. Aldatıcı 11 haneli kodlar
        build_sample("edge_05", "Aldatici Sayi", [
            "Sipariş numaranız ", make_invalid_tc("987654321"), " kargoya verildi. İletişim: ", ("destek@magaza.com", "EMAIL")
        ]),
        build_sample("edge_06", "Aldatici Sayi", [
            "Fatura takip kodu ", make_invalid_tc("812345678"), " olan işlem ", ("Mehmet Öztürk", "PERSON"), " tarafından onaylandı."
        ]),
        build_sample("edge_07", "Aldatici Sayi", [
            "Barkod: ", make_invalid_tc("741852963"), " | TC Kimlik: ", (make_valid_tc("234567891"), "ID"), " | Ad: ", ("Selin Arslan", "PERSON")
        ]),
        build_sample("edge_08", "Aldatici Sayi", [
            "Depo stok seri numarası ", make_invalid_tc("654321987"), " olarak güncellendi, herhangi bir müşteri verisi yoktur."
        ]),
        build_sample("edge_09", "Aldatici Sayi", [
            "Başvuru referans no ", make_invalid_tc("519283746"), " için ", ("Kemal Aydın", "PERSON"), " (", (make_valid_tc("314159265"), "ID"), ") arandı."
        ]),
        # C. Ek almış Türkçe isimler ve karmaşık noktalama
        build_sample("edge_10", "Ek Almis Isim", [
            ("Ayşe Yılmaz", "PERSON"), "'ın talebi üzerine ", ("ayse_yilmaz92@gmail.com", "EMAIL"), " adresi silindi."
        ]),
        build_sample("edge_11", "Ek Almis Isim", [
            "Belgeler ", ("Emre Kılıç", "PERSON"), "'a teslim edildi; acil hat: ", ("+90 533 888 77 66", "PHONE"), "."
        ]),
        build_sample("edge_12", "Ek Almis Isim", [
            ("Fatma Nur Koç", "PERSON"), "'un ", (make_valid_tc("456789123"), "ID"), " numaralı kimlik fotokopisi arşivlendi."
        ]),
        build_sample("edge_13", "Ek Almis Isim", [
            "Dosya sorumlusu ", ("Caner Özkan", "PERSON"), " ile ", ("0(505) 321-43-54", "PHONE"), " üzerinden irtibat kurun."
        ]),
        # D. Farklı / bozuk telefon formatları
        build_sample("edge_14", "Farkli Telefon", [
            "Çağrı merkezi kaydı: ", ("+905351234567", "PHONE"), " numaralı hattan ", ("Deniz Karaca", "PERSON"), " ulaştı."
        ]),
        build_sample("edge_15", "Farkli Telefon", [
            "Sabit hat ", ("0212.444.12.34", "PHONE"), " veya cep ", ("0552-901-23-45", "PHONE"), " aranabilir."
        ]),
        build_sample("edge_16", "Farkli Telefon", [
            "Yurtdışı irtibat: ", ("+49 151 2345 6789", "PHONE"), " - ", ("Hakan Polat", "PERSON"), "."
        ]),
        build_sample("edge_17", "Farkli Telefon", [
            "Bitişik yazılmış numara: ", ("05309876543", "PHONE"), ", mail: ", ("hakan.polat@firma.org", "EMAIL")
        ]),
        # E. Kurum / Şehir adları
        build_sample("edge_18", "Kurum ve Sehir", [
            "Ankara Üniversitesi Bilgisayar Mühendisliği bölümü toplantısı saat 14:00'te yapılacaktır."
        ]),
        build_sample("edge_19", "Kurum ve Sehir", [
            "Türkiye İş Bankası İstanbul şubesinden ", ("Oğuzhan Yıldız", "PERSON"), " adına dekont kesildi."
        ]),
        build_sample("edge_20", "Kurum ve Sehir", [
            "Türk Hava Yolları uçuş bileti ", ("esra.dogan@kurum.gov.tr", "EMAIL"), " adresine gönderildi."
        ]),
        build_sample("edge_21", "Kurum ve Sehir", [
            "Afyonkarahisar Belediyesi ihale evraklarında kişisel veri bulunmamaktadır."
        ]),
        # F. Yoğun çoklu kişisel veri
        build_sample("edge_22", "Coklu Veri", [
            "İmza: ", ("Prof. Dr. İsmail Korkmaz", "PERSON"), " | TC: ", (make_valid_tc("192837465"), "ID"),
            " | Tel: ", ("+90 532 100 20 30", "PHONE"), " | Mail: ", ("ikorkmaz@uni.edu.tr", "EMAIL")
        ]),
        build_sample("edge_23", "Coklu Veri", [
            "Kefil ", ("Gökhan Şimşek", "PERSON"), " (", (make_valid_tc("564738291"), "ID"),
            ") ve borçlu ", ("Merve Bulut", "PERSON"), " (", ("0541 222 33 44", "PHONE"), ") sözleşmeyi onayladı."
        ]),
        build_sample("edge_24", "Coklu Veri", [
            "Hasta ", ("Yusuf Tekin", "PERSON"), " (TC:", (make_valid_tc("675849302"), "ID"),
            ") sonuçlarını ", ("yusuf.tekin@hotmail.com", "EMAIL"), " üzerinden talep etti."
        ]),
        build_sample("edge_25", "Coklu Veri", [
            "İnsan Kaynakları: ", ("Seda Acar", "PERSON"), ", tel ", ("0554 765 43 21", "PHONE"),
            ", referans kodu ", make_invalid_tc("908172635"), ", e-posta ", ("ik@teknoloji.com.tr", "EMAIL"), "."
        ]),
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(samples, f, ensure_ascii=False, indent=2)
    return samples


def create_realistic_benchmark(path: str = "tr_realistic_benchmark.json") -> list[dict[str, Any]]:
    """Tavan etkisini (F1=1.000) kıran 8 kategorili, çok alanlı gerçekçi Türkçe benchmark (60 metin)."""
    rng = random.Random(2026)

    names = [
        "Ahmet Yılmaz", "Ayşe Kaya", "Mehmet Demir", "Fatma Çelik", "Mustafa Şahin",
        "Zeynep Aydın", "Emre Özdemir", "Elif Arslan", "Burak Doğan", "Merve Kılıç",
        "Hakan Polat", "Selin Koç", "Gökhan Kurt", "Seda Özkan", "Yusuf Şimşek",
        "Deniz Yıldız", "Caner Bulut", "Esra Tekin", "Oğuzhan Acar", "Büşra Yalçın",
        "Kadir Öztürk", "İrem Güneş", "Serkan Aksoy", "Pınar Yavuz", "Tolga Erdem",
        "Gamze Aslan", "Onur Karaca", "Ceren Korkmaz", "Barış Çetin", "Tuğba Keskin",
    ]
    addresses = [
        "Bağdat Caddesi No: 142 Daire: 6 Kadıköy/İstanbul",
        "Atatürk Bulvarı No: 88 Kat: 3 Çankaya/Ankara",
        "Kıbrıs Şehitleri Caddesi No: 45 Alsancak/İzmir",
        "Cumhuriyet Mahallesi 1420. Sokak No: 12 Muratpaşa/Antalya",
        "Nilüfer Caddesi Çamlık Sitesi B Blok D:9 Nilüfer/Bursa",
        "İstiklal Mahallesi Gazi Caddesi No: 71 Odunpazarı/Eskişehir",
        "Mithatpaşa Caddesi No: 210 Konak/İzmir",
        "Tunalı Hilmi Caddesi No: 63/4 Kavaklıdere/Ankara",
        "Barbaros Bulvarı No: 34 Beşiktaş/İstanbul",
        "Ziyapaşa Bulvarı No: 19 Seyhan/Adana",
    ]
    dobs = [
        "14.05.1988", "03.11.1992", "27.01.1979", "19.08.1995", "08.04.1984",
        "22.12.1990", "11.07.1975", "30.09.1998", "05.02.1982", "16.06.1991",
    ]
    domains = ["gmail.com", "hotmail.com", "kurum.com.tr", "firma.org", "hastane.gov.tr", "sirket.net"]
    phones_fn = lambda: rng.choice([
        f"05{rng.randint(30,55)} {rng.randint(100,999)} {rng.randint(10,99)} {rng.randint(10,99)}",
        f"+90 5{rng.randint(30,55)} {rng.randint(100,999)} {rng.randint(10,99)} {rng.randint(10,99)}",
        f"05{rng.randint(30,55)}{rng.randint(100,999)}{rng.randint(10,99)}{rng.randint(10,99)}",
        f"0(212) {rng.randint(200,799)}-{rng.randint(10,99)}-{rng.randint(10,99)}",
    ])

    def email_from_name(name: str) -> str:
        tr_map = str.maketrans("çğıöşüÇĞİÖŞÜ ", "cgiosucgiosu.")
        local = name.translate(tr_map).lower()
        return f"{local}{rng.randint(10, 99)}@{rng.choice(domains)}"

    def rand_tc() -> str:
        p9 = f"{rng.randint(1,9)}{rng.randint(10000000, 99999999)}"
        return make_valid_tc(p9)

    def rand_bad_tc() -> str:
        p9 = f"{rng.randint(1,9)}{rng.randint(10000000, 99999999)}"
        return make_invalid_tc(p9)

    def rand_iban(grouped: bool = True) -> str:
        bban = "000610" + "".join(str(rng.randint(0, 9)) for _ in range(16))
        return make_valid_tr_iban(bban, grouped=grouped)

    def rand_bad_iban() -> str:
        bban = "000610" + "".join(str(rng.randint(0, 9)) for _ in range(16))
        return make_invalid_tr_iban(bban, grouped=True)

    def rand_card(grouped: bool = True) -> str:
        p15 = rng.choice(["4", "5"]) + "".join(str(rng.randint(0, 9)) for _ in range(14))
        return make_valid_luhn_card(p15, grouped=grouped)

    def rand_bad_card() -> str:
        p15 = "4" + "".join(str(rng.randint(0, 9)) for _ in range(14))
        return make_invalid_luhn_card(p15, grouped=True)

    samples: list[dict[str, Any]] = []
    idx = 1

    # 1. İK & İş Sözleşmesi Paragrafları (12 örnek)
    for _ in range(12):
        p1, p2 = rng.sample(names, 2)
        tc = rand_tc()
        dob = rng.choice(dobs)
        addr = rng.choice(addresses)
        iban = rand_iban(grouped=rng.choice([True, False]))
        tel = phones_fn()
        mail = email_from_name(p1)
        samples.append(build_sample(f"real_{idx:02d}", "IK_Sozlesme", [
            "BELİRSİZ SÜRELİ İŞ SÖZLEŞMESİ ÖZETİ: İşveren temsilcisi ", (p2, "PERSON"),
            " ile çalışan ", (p1, "PERSON"), " (T.C. Kimlik No: ", (tc, "ID"),
            ", Doğum Tarihi: ", (dob, "DATE_OF_BIRTH"), ") arasında 01.03.2026 tarihinde akdedilmiştir. ",
            "Çalışanın ikamet adresi ", (addr, "LOCATION"), " olup maaş ödemesi ",
            (iban, "IBAN"), " hesabına yapılacaktır. Acil iletişim: ", (tel, "PHONE"),
            " / ", (mail, "EMAIL"), ". Evrak takip no: ", rand_bad_tc(), "."
        ]))
        idx += 1

    # 2. Finans / İade / Kredi Kartı Dekontları (12 örnek - geçerli + aldatıcı kart/IBAN)
    for _ in range(12):
        p1 = rng.choice(names)
        card = rand_card(grouped=True)
        iban = rand_iban(grouped=True)
        bad_iban = rand_bad_iban()
        bad_card = rand_bad_card()
        mail = email_from_name(p1)
        tel = phones_fn()
        samples.append(build_sample(f"real_{idx:02d}", "Finans_Odeme", [
            "Ödeme İtiraz Formu — İşlem Tarihi: 18.11.2026. Kart hamili ", (p1, "PERSON"),
            ", ", (card, "CREDIT_CARD"), " numaralı kartından yapılan 4.250 TL tutarlı çekimin ",
            (iban, "IBAN"), " hesabına iadesini talep etmektedir. (Not: eski hatalı referans ",
            bad_iban, " ve geçersiz terminal kodu ", bad_card, " dikkate alınmamalıdır.) ",
            "Bilgilendirme: ", (mail, "EMAIL"), " veya ", (tel, "PHONE"), "."
        ]))
        idx += 1

    # 3. Sağlık / Epikriz Kayıtları (10 örnek)
    for _ in range(10):
        patient, doctor = rng.sample(names, 2)
        tc = rand_tc()
        dob = rng.choice(dobs)
        addr = rng.choice(addresses)
        tel = phones_fn()
        samples.append(build_sample(f"real_{idx:02d}", "Saglik_Epikriz", [
            "HASTA EPİKRİZ RAPORU: Muayene tarihi 12.10.2026. Hasta ", (patient, "PERSON"),
            " (TC: ", (tc, "ID"), ", D.T.: ", (dob, "DATE_OF_BIRTH"), "), ",
            "Dr. ", (doctor, "PERSON"), " tarafından değerlendirilmiştir. ",
            "Hasta yakını iletişim: ", (tel, "PHONE"), ". Ev adresi: ", (addr, "LOCATION"),
            ". Protokol no: ", rand_bad_tc(), "."
        ]))
        idx += 1

    # 4. Gürültülü / Günlük Dil / Küçük Harf / Eksik Noktalama Çağrı Merkezi Kayıtları (12 örnek)
    for _ in range(12):
        p1 = rng.choice(names)
        p1_noisy = p1.lower() if rng.random() < 0.6 else p1
        tel = phones_fn()
        mail = email_from_name(p1)
        addr = rng.choice(addresses)
        dob = rng.choice(dobs)
        samples.append(build_sample(f"real_{idx:02d}", "Cagri_Merkezi_Gurultulu", [
            "müşteri notu: ", (p1_noisy, "PERSON"), " bugun aradi kargo yanlis gitmis ",
            "yeni adres olarak ", (addr, "LOCATION"), " bilgisini verdi dogum tarihi ",
            (dob, "DATE_OF_BIRTH"), " teyit edildi geri donus icin ", (tel, "PHONE"),
            " yada ", (mail, "EMAIL"), " uzerinden ulasilacak siparis no ", rand_bad_tc()
        ]))
        idx += 1

    # 5. Hukuk / İcra / Çoklu Kişi ve Ek Almış İsimler (8 örnek)
    for _ in range(8):
        p1, p2 = rng.sample(names, 2)
        tc1, tc2 = rand_tc(), rand_tc()
        iban = rand_iban(grouped=True)
        card = rand_card(grouped=False)
        samples.append(build_sample(f"real_{idx:02d}", "Hukuk_Sozlesme", [
            "İhtarname: ", (p1, "PERSON"), "'ın (TC: ", (tc1, "ID"), ") kefili olan ",
            (p2, "PERSON"), "'e (TC: ", (tc2, "ID"), ") yapılan tebligat gereğince, ",
            "borcun 7 gün içinde ", (iban, "IBAN"), " hesabına veya ", (card, "CREDIT_CARD"),
            " nolu sanal POS kart hesabına yatırılması ihtar olunur."
        ]))
        idx += 1

    # 6. Negatif Örnekler — Hiç Kişisel Veri Yok (False Positive Stres Testi, 6 örnek)
    negative_texts = [
        f"Yönetim Kurulu 15.04.2026 tarihli toplantısında Ankara ve İstanbul bölge müdürlüklerinin 2027 bütçesini onayladı. Evrak No: {rand_bad_tc()}.",
        f"Türkiye Cumhuriyeti Merkez Bankası faiz kararı 24.09.2026 tarihinde açıklanacaktır. Referans: {rand_bad_iban()}.",
        f"Bilgisayar Mühendisliği Bölümü güz dönemi final sınavları 10.01.2027 tarihinde başlayacaktır. Ders kodu: BLM-4021, Barkod: {rand_bad_card()}.",
        "KVKK 6698 sayılı kanun uyarınca anonimleştirme süreçleri Bilgi Güvenliği Birimi tarafından yılda iki kez denetlenmektedir.",
        f"Lojistik deposuna 450 adet yeni sunucu teslim edildi. İrsaliye numarası {rand_bad_tc()}, fatura tarihi 02.08.2026.",
        "Türk Hava Yolları ve Türkiye İş Bankası ortak kampanyası 31.12.2026 tarihine kadar geçerlidir.",
    ]
    for neg in negative_texts:
        samples.append({"id": f"real_{idx:02d}", "category": "Negatif_PII_Yok", "text": neg, "entities": []})
        idx += 1

    with open(path, "w", encoding="utf-8") as f:
        json.dump(samples, f, ensure_ascii=False, indent=2)
    return samples


def merge_adjacent_person_spans(dataset: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """AI4Privacy'de ayrı etiketlenen bitişik FIRSTNAME + LASTNAME span'larını tek PERSON olarak birleştirir."""
    merged_dataset = []
    total_merges = 0
    for item in dataset:
        text = item["text"]
        ents = sorted(item["entities"], key=lambda x: (x["start"], x["end"]))
        out_ents: list[dict[str, Any]] = []
        for ent in ents:
            if (
                out_ents
                and out_ents[-1]["label"] == "PERSON"
                and ent["label"] == "PERSON"
                and ent["start"] >= out_ents[-1]["end"]
                and re.fullmatch(r"[\s.-]{0,2}", text[out_ents[-1]["end"] : ent["start"]])
            ):
                new_start = out_ents[-1]["start"]
                new_end = ent["end"]
                out_ents[-1] = {
                    "value": text[new_start:new_end],
                    "label": "PERSON",
                    "start": new_start,
                    "end": new_end,
                }
                total_merges += 1
            else:
                out_ents.append(dict(ent))
        merged_dataset.append({**item, "entities": out_ents})
    return merged_dataset, total_merges


# ---------------------------------------------------------------------------
# 2. Hem Esnek (Overlap) Hem Katı (Exact Span) Skorlama
# ---------------------------------------------------------------------------
def is_overlap(e1: dict[str, Any], e2: dict[str, Any]) -> bool:
    return e1["label"] == e2["label"] and max(e1["start"], e2["start"]) < min(e1["end"], e2["end"])


def is_exact(e1: dict[str, Any], e2: dict[str, Any]) -> bool:
    return e1["label"] == e2["label"] and e1["start"] == e2["start"] and e1["end"] == e2["end"]


def _match_counts(truths: list[dict], preds: list[dict], match_fn):
    matched_preds = set()
    matched_truths = set()
    for ti, t in enumerate(truths):
        for pi, p in enumerate(preds):
            if pi in matched_preds:
                continue
            if match_fn(t, p):
                matched_truths.add(ti)
                matched_preds.add(pi)
                break
    return matched_truths, matched_preds


def score_predictions(
    dataset: list[dict[str, Any]],
    all_preds: list[list[dict[str, Any]]],
    method_name: str,
    avg_ms: float,
    labels: list[str],
):
    label_set = set(labels)
    rel_stats = {lbl: {"TP": 0, "FP": 0, "FN": 0} for lbl in labels}
    str_stats = {lbl: {"TP": 0, "FP": 0, "FN": 0} for lbl in labels}
    errors = {"FP": [], "FN": []}

    for item, raw_preds in zip(dataset, all_preds):
        text = item["text"]
        truths = [t for t in item["entities"] if t["label"] in label_set]
        preds = [p for p in raw_preds if p["label"] in label_set]

        # Esnek (Overlap) eşleşme
        mt_rel, mp_rel = _match_counts(truths, preds, is_overlap)
        for ti, t in enumerate(truths):
            if ti in mt_rel:
                rel_stats[t["label"]]["TP"] += 1
            else:
                rel_stats[t["label"]]["FN"] += 1
                errors["FN"].append({
                    "id": item["id"], "label": t["label"], "value": t["value"],
                    "text": text, "category": item.get("category", "-")
                })
        for pi, p in enumerate(preds):
            if pi not in mp_rel:
                rel_stats[p["label"]]["FP"] += 1
                errors["FP"].append({
                    "id": item["id"], "label": p["label"], "value": p["value"],
                    "text": text, "category": item.get("category", "-")
                })

        # Katı (Exact Span) eşleşme
        mt_str, mp_str = _match_counts(truths, preds, is_exact)
        for ti, t in enumerate(truths):
            if ti in mt_str:
                str_stats[t["label"]]["TP"] += 1
            else:
                str_stats[t["label"]]["FN"] += 1
        for pi, p in enumerate(preds):
            if pi not in mp_str:
                str_stats[p["label"]]["FP"] += 1

    def _prf(tp: int, fp: int, fn: int):
        p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f = 2 * p * r / (p + r) if (p + r) > 0 else 0.0
        return round(p, 3), round(r, 3), round(f, 3)

    rows = []
    tot_r = [0, 0, 0]
    tot_s = [0, 0, 0]
    for lbl in labels:
        tp, fp, fn = rel_stats[lbl]["TP"], rel_stats[lbl]["FP"], rel_stats[lbl]["FN"]
        stp, sfp, sfn = str_stats[lbl]["TP"], str_stats[lbl]["FP"], str_stats[lbl]["FN"]
        tot_r[0] += tp; tot_r[1] += fp; tot_r[2] += fn
        tot_s[0] += stp; tot_s[1] += sfp; tot_s[2] += sfn

        prec, rec, f1 = _prf(tp, fp, fn)
        sprec, srec, sf1 = _prf(stp, sfp, sfn)
        rows.append({
            "Yöntem": method_name,
            "Etiket": lbl,
            "TP": tp, "FP": fp, "FN": fn,
            "Precision": prec, "Recall": rec, "F1": f1,
            "Strict_Precision": sprec, "Strict_Recall": srec, "Strict_F1": sf1,
            "Ort_Sure_ms": round(avg_ms, 2),
        })

    m_prec, m_rec, m_f1 = _prf(*tot_r)
    sm_prec, sm_rec, sm_f1 = _prf(*tot_s)
    rows.append({
        "Yöntem": method_name,
        "Etiket": "GENEL",
        "TP": tot_r[0], "FP": tot_r[1], "FN": tot_r[2],
        "Precision": m_prec, "Recall": m_rec, "F1": m_f1,
        "Strict_Precision": sm_prec, "Strict_Recall": sm_rec, "Strict_F1": sm_f1,
        "Ort_Sure_ms": round(avg_ms, 2),
    })
    return rows, errors


# ---------------------------------------------------------------------------
# 3. Uzun Belge Chunking Ablasyon Deneyi
# ---------------------------------------------------------------------------
def run_chunking_ablation(gliner_model) -> list[dict[str, Any]]:
    """~3.000 karakterlik uzun Türkçe sözleşmelerde Tek Geçiş vs. Chunking başarısını kıyaslar."""
    rng = random.Random(77)
    filler_clauses = [
        "MADDE: Taraflar işbu sözleşme kapsamında yürütülen operasyonel süreçlerde kalite standartlarına tam uyum göstereceğini, aylık performans raporlarını düzenli paylaşacağını ve teknik dokümantasyonu güncel tutacağını kabul eder. ",
        "MADDE: Bilgi sistemleri altyapısının yedeklenmesi, erişim kayıtlarının saklanması ve periyodik güvenlik taramalarının icrası ilgili teknik ekiplerin sorumluluğundadır. ",
        "MADDE: Teslimat takvimi, kabul kriterleri ve bakım hizmet düzeyleri ek protokolde belirtilen esaslara göre yürütülür ve yazılı onay olmaksızın devredilemez. ",
    ]
    names = [
        ("Ahmet Yılmaz", "Ayşe Demir", "Mehmet Kaya"),
        ("Zeynep Çelik", "Mustafa Şahin", "Elif Arslan"),
        ("Burak Doğan", "Merve Kılıç", "Hakan Polat"),
        ("Selin Koç", "Gökhan Kurt", "Seda Özkan"),
        ("Yusuf Şimşek", "Deniz Yıldız", "Caner Bulut"),
        ("Esra Tekin", "Oğuzhan Acar", "Büşra Yalçın"),
        ("Kadir Öztürk", "İrem Güneş", "Serkan Aksoy"),
        ("Pınar Yavuz", "Tolga Erdem", "Gamze Aslan"),
    ]

    long_docs = []
    for i, (n1, n2, n3) in enumerate(names, start=1):
        tc_mid = make_valid_tc(f"{i}23456789")
        tc_end = make_valid_tc(f"{i}87654321")
        tel_end = f"053{i % 9} {rng.randint(100,999)} {rng.randint(10,99)} {rng.randint(10,99)}"
        mid_filler = "".join(rng.choices(filler_clauses, k=12))
        end_filler = "".join(rng.choices(filler_clauses, k=12))
        long_docs.append(build_sample(f"long_{i:02d}", "Uzun_Belge", [
            "SÖZLEŞME BAŞLANGICI: Yetkili ", (n1, "PERSON"), " tarafından onaylanmıştır. ",
            mid_filler,
            "ORTA BÖLÜM: Proje koordinatörü ", (n2, "PERSON"), " (TC: ", (tc_mid, "ID"), ") atanmıştır. ",
            end_filler,
            "İMZA BÖLÜMÜ: Son onay mercii ", (n3, "PERSON"), ", TC: ", (tc_end, "ID"),
            ", İletişim: ", (tel_end, "PHONE"), "."
        ]))

    avg_len = round(sum(len(d["text"]) for d in long_docs) / len(long_docs))
    results = []

    # A. GLiNER Tek Geçiş (Chunking Kapalı — token sınırında kırpılır)
    t0 = time.perf_counter()
    preds_no_chunk = [
        filter_gliner_raw(
            predict_gliner_raw(d["text"], gliner_model, threshold=0.5, labels=GLINER_4_LABELS, max_chunk_chars=100_000),
            threshold=0.5,
            label_map=GLINER_4_MAP,
        )
        for d in long_docs
    ]
    ms_no_chunk = ((time.perf_counter() - t0) * 1000) / len(long_docs)

    # B. GLiNER Chunking (1200 karakter, 200 örtüşme)
    t1 = time.perf_counter()
    preds_chunk = [
        filter_gliner_raw(
            predict_gliner_raw(d["text"], gliner_model, threshold=0.5, labels=GLINER_4_LABELS, max_chunk_chars=1200, overlap_chars=200),
            threshold=0.5,
            label_map=GLINER_4_MAP,
        )
        for d in long_docs
    ]
    ms_chunk = ((time.perf_counter() - t1) * 1000) / len(long_docs)

    # C. Hibrit (Regex + GLiNER Chunking)
    t2 = time.perf_counter()
    regex_long = [predict_regex(d["text"], strict_tc=True, strict_iban=True, include_dob=False) for d in long_docs]
    ms_regex = ((time.perf_counter() - t2) * 1000) / len(long_docs)
    preds_hybrid = [merge_entities(r, g) for r, g in zip(regex_long, preds_chunk)]

    for label_name, preds, ms in [
        ("GLiNER (Tek Geçiş - Chunking Yok)", preds_no_chunk, ms_no_chunk),
        ("GLiNER (Örtüşmeli Chunking)", preds_chunk, ms_chunk),
        ("Hibrit (Regex + Chunking)", preds_hybrid, ms_chunk + ms_regex),
    ]:
        rows, _ = score_predictions(long_docs, preds, label_name, ms, FOUR_LABELS)
        genel = [r for r in rows if r["Etiket"] == "GENEL"][0]
        person_row = [r for r in rows if r["Etiket"] == "PERSON"][0]
        results.append({
            "Yöntem": label_name,
            "Belge_Sayisi": len(long_docs),
            "Ort_Karakter": avg_len,
            "PERSON_Recall": person_row["Recall"],
            "Precision": genel["Precision"],
            "Recall": genel["Recall"],
            "F1": genel["F1"],
            "FN": genel["FN"],
            "Ort_Sure_ms": round(ms, 2),
        })
    return results


# ---------------------------------------------------------------------------
# 4. OCR Gürültü Altında PII Dayanıklılık Deneyi
# ---------------------------------------------------------------------------
def _load_tr_font(size: int = 24):
    candidates = [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _render_text_to_image(lines: list[str], noisy: bool = False, seed: int = 42) -> Image.Image:
    font = _load_tr_font(26)
    img = Image.new("RGB", (1100, 70 + 48 * len(lines)), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 32
    for line in lines:
        draw.text((36, y), line, fill=(20, 20, 20), font=font)
        y += 48

    if noisy:
        rng = np.random.default_rng(seed)
        img = img.rotate(1.1, resample=Image.BICUBIC, expand=True, fillcolor=(245, 245, 245))
        img = img.filter(ImageFilter.GaussianBlur(radius=0.85))
        arr = np.array(img, dtype=np.float32)
        noise = rng.normal(0, 10.0, arr.shape)
        arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr)
    return img


def _norm_val(s: str) -> str:
    return re.sub(r"[\s\-._]+", "", s).lower()


def _score_value_level(truth_items: list[dict], pred_lists: list[list[dict]], labels: list[str]):
    """OCR sonrası metin indeksleri kayacağı için değer tabanlı (value-level) eşleşme ile P/R/F1 ölçer."""
    label_set = set(labels)
    tp = fp = fn = 0
    for item, preds in zip(truth_items, pred_lists):
        truths = [(t["label"], _norm_val(t["value"])) for t in item["entities"] if t["label"] in label_set]
        p_norm = [(p["label"], _norm_val(p["value"])) for p in preds if p["label"] in label_set]

        used_p = set()
        for tl, tv in truths:
            matched = False
            for pi, (pl, pv) in enumerate(p_norm):
                if pi in used_p or pl != tl:
                    continue
                if tv == pv or (len(tv) >= 5 and (tv in pv or pv in tv)):
                    used_p.add(pi)
                    matched = True
                    break
            if matched:
                tp += 1
            else:
                fn += 1
        fp += len(p_norm) - len(used_p)

    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0
    return {
        "TP": tp, "FP": fp, "FN": fn,
        "Precision": round(prec, 3),
        "Recall": round(rec, 3),
        "F1": round(f1, 3),
    }


def _inject_ocr_noise(text: str, error_rate: float, seed: int) -> str:
    """Gerçekçi Türkçe OCR karakter karışıklıklarını (0↔O, 1↔l, ğ↔g, ş↔s, 5↔S vb.) enjekte eder."""
    rng = random.Random(seed)
    confusions = {
        "0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "8": "B",
        "ğ": "g", "ş": "s", "ı": "i", "İ": "I", "ç": "c", "ö": "o", "ü": "u",
        "@": "a", ".": ",",
    }
    chars = list(text)
    for idx, ch in enumerate(chars):
        if ch in confusions and rng.random() < error_rate:
            chars[idx] = confusions[ch]
    return "".join(chars)


def run_ocr_robustness_experiment(gliner_model) -> tuple[list[dict[str, Any]], str]:
    """Dijital metin vs. Temiz Tarama (OCR) vs. Gürültülü/Bulanık Tarama (OCR) PII başarısını ölçer."""
    docs = [
        build_sample("ocr_01", "OCR_Test", [
            "Ad Soyad: ", ("Ahmet Yılmaz", "PERSON"), "\nTC Kimlik: ", (make_valid_tc("123456789"), "ID"),
            "\nTelefon: ", ("0532 411 22 33", "PHONE"), "\nE-posta: ", ("ahmet.yilmaz@ornek.com", "EMAIL")
        ]),
        build_sample("ocr_02", "OCR_Test", [
            "Hasta: ", ("Ayşe Kaya", "PERSON"), "\nKimlik No: ", (make_valid_tc("234567891"), "ID"),
            "\nIletisim: ", ("0544 555 66 77", "PHONE"), "\nMail: ", ("ayse.kaya@hastane.org", "EMAIL")
        ]),
        build_sample("ocr_03", "OCR_Test", [
            "Müşteri: ", ("Mehmet Demir", "PERSON"), "\nTC: ", (make_valid_tc("345678912"), "ID"),
            "\nTel: ", ("0535 123 45 67", "PHONE"), "\nMail: ", ("mdemir@sirket.com.tr", "EMAIL")
        ]),
        build_sample("ocr_04", "OCR_Test", [
            "Başvuru Sahibi: ", ("Zeynep Arslan", "PERSON"), "\nTC: ", (make_valid_tc("456789123"), "ID"),
            "\nTelefon: ", ("0553 888 99 00", "PHONE"), "\nE-posta: ", ("zeynep@kurum.net", "EMAIL")
        ]),
        build_sample("ocr_05", "OCR_Test", [
            "Personel: ", ("Burak Şahin", "PERSON"), "\nTC No: ", (make_valid_tc("567891234"), "ID"),
            "\nCep: ", ("0542 750 56 30", "PHONE"), "\nE-posta: ", ("burak.sahin@firma.com", "EMAIL")
        ]),
        build_sample("ocr_06", "OCR_Test", [
            "Kefil: ", ("Selin Koç", "PERSON"), "\nKimlik: ", (make_valid_tc("678912345"), "ID"),
            "\nTel: ", ("0530 987 65 43", "PHONE"), "\nMail: ", ("selin.koc@ornek.org", "EMAIL")
        ]),
        build_sample("ocr_07", "OCR_Test", [
            "Yetkili: ", ("Emre Kılıç", "PERSON"), "\nTC: ", (make_valid_tc("789123456"), "ID"),
            "\nTel: ", ("0533 222 33 44", "PHONE"), "\nMail: ", ("emre.kilic@teknoloji.com", "EMAIL")
        ]),
        build_sample("ocr_08", "OCR_Test", [
            "İmza: ", ("Merve Bulut", "PERSON"), "\nTC Kimlik: ", (make_valid_tc("891234567"), "ID"),
            "\nTelefon: ", ("0541 654 32 10", "PHONE"), "\nMail: ", ("merve.bulut@gmail.com", "EMAIL")
        ]),
    ]

    def detect_hybrid(txt: str):
        r = predict_regex(txt, strict_tc=True, strict_iban=True, include_dob=False)
        g = filter_gliner_raw(
            predict_gliner_raw(txt, gliner_model, threshold=0.5, labels=GLINER_4_LABELS),
            threshold=0.5,
            label_map=GLINER_4_MAP,
        )
        return merge_entities(r, g)

    # 1. Dijital Metin (Üst Sınır)
    t0 = time.perf_counter()
    digital_preds = [detect_hybrid(d["text"]) for d in docs]
    digital_ms = ((time.perf_counter() - t0) * 1000) / len(docs)
    digital_metrics = _score_value_level(docs, digital_preds, FOUR_LABELS)

    try:
        ocr_reader = load_ocr_reader()
        # 2. Temiz Taranmış Görsel (EasyOCR)
        t1 = time.perf_counter()
        clean_preds = []
        for idx, d in enumerate(docs):
            img = _render_text_to_image(d["text"].split("\n"), noisy=False, seed=100 + idx)
            ocr_txt, _, _ = run_ocr_on_pil_image(img, ocr_reader=ocr_reader)
            clean_preds.append(detect_hybrid(ocr_txt))
        clean_ms = ((time.perf_counter() - t1) * 1000) / len(docs)
        clean_metrics = _score_value_level(docs, clean_preds, FOUR_LABELS)

        # 3. Gürültülü / Bulanık / Eğik Tarama (EasyOCR)
        t2 = time.perf_counter()
        noisy_preds = []
        for idx, d in enumerate(docs):
            img = _render_text_to_image(d["text"].split("\n"), noisy=True, seed=200 + idx)
            ocr_txt, _, _ = run_ocr_on_pil_image(img, ocr_reader=ocr_reader)
            noisy_preds.append(detect_hybrid(ocr_txt))
        noisy_ms = ((time.perf_counter() - t2) * 1000) / len(docs)
        noisy_metrics = _score_value_level(docs, noisy_preds, FOUR_LABELS)

        return [
            {"Kosul": "Dijital Metin (OCR Yok)", "Belge_Sayisi": len(docs), **digital_metrics, "Ort_Sure_ms": round(digital_ms, 1)},
            {"Kosul": "Temiz Tarama (EasyOCR)", "Belge_Sayisi": len(docs), **clean_metrics, "Ort_Sure_ms": round(clean_ms, 1)},
            {"Kosul": "Gürültülü / Bulanık Tarama (EasyOCR)", "Belge_Sayisi": len(docs), **noisy_metrics, "Ort_Sure_ms": round(noisy_ms, 1)},
        ], "easyocr"
    except Exception as exc:
        print(f"[Bilgi] EasyOCR ağırlıklarına erişilemedi ({exc.__class__.__name__}); Türkçe OCR karakter gürültüsü simülasyonu çalıştırılıyor.")
        t1 = time.perf_counter()
        mild_preds = [detect_hybrid(_inject_ocr_noise(d["text"], 0.08, seed=100 + i)) for i, d in enumerate(docs)]
        mild_ms = ((time.perf_counter() - t1) * 1000) / len(docs)
        mild_metrics = _score_value_level(docs, mild_preds, FOUR_LABELS)

        t2 = time.perf_counter()
        heavy_preds = [detect_hybrid(_inject_ocr_noise(d["text"], 0.22, seed=200 + i)) for i, d in enumerate(docs)]
        heavy_ms = ((time.perf_counter() - t2) * 1000) / len(docs)
        heavy_metrics = _score_value_level(docs, heavy_preds, FOUR_LABELS)

        return [
            {"Kosul": "Dijital Metin (0% Gürültü)", "Belge_Sayisi": len(docs), **digital_metrics, "Ort_Sure_ms": round(digital_ms, 1)},
            {"Kosul": "Hafif OCR Gürültüsü (Simülasyon)", "Belge_Sayisi": len(docs), **mild_metrics, "Ort_Sure_ms": round(mild_ms, 1)},
            {"Kosul": "Yüksek OCR Gürültüsü (Simülasyon)", "Belge_Sayisi": len(docs), **heavy_metrics, "Ort_Sure_ms": round(heavy_ms, 1)},
        ], "simulated_ocr_noise"


# ---------------------------------------------------------------------------
# 5. Ana Çalıştırıcı
# ---------------------------------------------------------------------------
def try_load_local_turkish_bert():
    """Türkçe BERT NER modeli yerel HF önbellekte varsa yükler, yoksa None döner."""
    try:
        from transformers import AutoModelForTokenClassification, AutoTokenizer, pipeline
        import torch

        tok = AutoTokenizer.from_pretrained(TURKISH_BERT_MODEL_NAME, local_files_only=True)
        mdl = AutoModelForTokenClassification.from_pretrained(TURKISH_BERT_MODEL_NAME, local_files_only=True)
        device = 0 if torch.cuda.is_available() else -1
        print(f"Türkçe BERT NER yerel önbellekten yüklendi ({TURKISH_BERT_MODEL_NAME}).")
        return pipeline("token-classification", model=mdl, tokenizer=tok, aggregation_strategy="simple", device=device)
    except Exception:
        print(
            f"[Bilgi] '{TURKISH_BERT_MODEL_NAME}' yerel önbellekte bulunamadı — "
            "Regex, GLiNER ve Hibrit ile devam ediliyor (model indirildiğinde otomatik dahil edilir)."
        )
        return None


def run_all():
    print("GLiNER modeli yükleniyor...")
    gliner_model = load_gliner_model(local_files_only=True)
    bert_pipe = try_load_local_turkish_bert()

    edge_data = create_edge_case_dataset("tr_edge_cases.json")
    realistic_data = create_realistic_benchmark("tr_realistic_benchmark.json")

    with open("tr_kvkk_test.json", "r", encoding="utf-8") as f:
        tr_data = json.load(f)
    with open("en_ai4privacy_test.json", "r", encoding="utf-8") as f:
        en_raw_data = json.load(f)

    en_merged_data, merged_span_count = merge_adjacent_person_spans(en_raw_data)
    print(f"AI4Privacy bitişik PERSON span birleştirmesi tamamlandı: {merged_span_count} birleştirme.")

    datasets = [
        ("Türkçe Sentetik KVKK", tr_data, FOUR_LABELS, GLINER_4_LABELS, GLINER_4_MAP, False),
        ("Türkçe Zorlayıcı (Edge-Case)", edge_data, FOUR_LABELS, GLINER_4_LABELS, GLINER_4_MAP, False),
        ("Türkçe Gerçekçi Kurumsal (8 Kategori)", realistic_data, EIGHT_LABELS, GLINER_LABELS, GLINER_TO_STD, True),
        ("İngilizce AI4Privacy (Birleştirilmiş)", en_merged_data, FOUR_LABELS, GLINER_4_LABELS, GLINER_4_MAP, False),
    ]

    results_json: dict[str, Any] = {
        "meta": {
            "turkish_bert_included": bert_pipe is not None,
            "ai4privacy_merged_person_spans": merged_span_count,
        },
        "datasets": {},
        "threshold_analysis": [],
        "chunking_ablation": [],
        "ocr_experiment": [],
    }
    report_lines: list[str] = []

    for ds_name, data, labels, g_labels, g_map, include_dob in datasets:
        print(f"\n{'='*78}\nDEĞERLENDİRME: {ds_name} ({len(data)} metin | {len(labels)} kategori)\n{'='*78}")

        # 1. Regex
        t0 = time.perf_counter()
        regex_all = [
            predict_regex(item["text"], strict_tc=True, strict_iban=True, include_dob=include_dob)
            for item in data
        ]
        regex_ms = ((time.perf_counter() - t0) * 1000) / max(1, len(data))

        # 2. GLiNER (ham tahminleri threshold=0.15 ile tek seferde al)
        t1 = time.perf_counter()
        gliner_raw_all = [
            predict_gliner_raw(item["text"], gliner_model, threshold=0.15, labels=g_labels)
            for item in data
        ]
        gliner_ms = ((time.perf_counter() - t1) * 1000) / max(1, len(data))

        gliner_05 = [filter_gliner_raw(raw, 0.5, label_map=g_map) for raw in gliner_raw_all]
        hybrid_05 = [merge_entities(r, g) for r, g in zip(regex_all, gliner_05)]
        hybrid_ms = regex_ms + gliner_ms

        method_runs = [
            ("Regex", regex_all, regex_ms),
        ]

        # Opsiyonel Türkçe BERT NER
        if bert_pipe is not None:
            t_b = time.perf_counter()
            include_loc = "LOCATION" in labels
            bert_all = [
                predict_turkish_bert(item["text"], ner_pipeline=bert_pipe, threshold=0.5, include_location=include_loc)
                for item in data
            ]
            bert_ms = ((time.perf_counter() - t_b) * 1000) / max(1, len(data))
            bert_hybrid = [merge_entities(r, b) for r, b in zip(regex_all, bert_all)]
            method_runs.append(("Türkçe BERT", bert_all, bert_ms))
            method_runs.append(("BERT + Regex", bert_hybrid, bert_ms + regex_ms))

        method_runs.extend([
            ("GLiNER", gliner_05, gliner_ms),
            ("Hibrit", hybrid_05, hybrid_ms),
        ])

        all_rows = []
        errors_by_method = {}
        for m_name, m_preds, m_ms in method_runs:
            rows_m, err_m = score_predictions(data, m_preds, m_name, m_ms, labels)
            all_rows.extend(rows_m)
            errors_by_method[m_name] = {
                "FP": err_m["FP"][:30],
                "FN": err_m["FN"][:30],
            }

        df = pd.DataFrame(all_rows)
        print(df.to_string(index=False))

        results_json["datasets"][ds_name] = {
            "count": len(data),
            "labels": labels,
            "metrics": all_rows,
            "errors": errors_by_method,
        }

        report_lines.append(f"\n{'='*78}\n{ds_name} ({len(data)} metin | {len(labels)} kategori)\n{'='*78}")
        report_lines.append(df.to_string(index=False))
        for m_name, errs in errors_by_method.items():
            report_lines.append(f"\n--- {m_name} | Kaçırılan Bilgiler (FN - İlk 5) ---")
            for e in errs["FN"][:5]:
                report_lines.append(f"  [{e['id']}] ({e['label']}) Kaçırılan: '{e['value']}' | Metin: {e['text'][:160]}")
            report_lines.append(f"\n--- {m_name} | Gereksiz Maskeleme (FP - İlk 5) ---")
            for e in errs["FP"][:5]:
                report_lines.append(f"  [{e['id']}] ({e['label']}) Yanlış: '{e['value']}' | Metin: {e['text'][:160]}")

        # Güven Eşiği Hassasiyet Analizi
        for th in [0.20, 0.35, 0.50, 0.65, 0.80]:
            g_th = [filter_gliner_raw(raw, th, label_map=g_map) for raw in gliner_raw_all]
            h_th = [merge_entities(r, g) for r, g in zip(regex_all, g_th)]
            for m_name, preds_th in [("GLiNER", g_th), ("Hibrit", h_th)]:
                m_rows, _ = score_predictions(data, preds_th, m_name, 0.0, labels)
                genel = [r for r in m_rows if r["Etiket"] == "GENEL"][0]
                results_json["threshold_analysis"].append({
                    "Veri_Seti": ds_name,
                    "Yöntem": m_name,
                    "Eşik": th,
                    "Precision": genel["Precision"],
                    "Recall": genel["Recall"],
                    "F1": genel["F1"],
                    "Strict_F1": genel["Strict_F1"],
                    "FP": genel["FP"],
                    "FN": genel["FN"],
                })

    # Uzun Belge Chunking Ablasyonu
    print(f"\n{'='*78}\nUZUN BELGE CHUNKING ABLASYON DENEYİ\n{'='*78}")
    chunk_rows = run_chunking_ablation(gliner_model)
    results_json["chunking_ablation"] = chunk_rows
    df_chunk = pd.DataFrame(chunk_rows)
    print(df_chunk.to_string(index=False))
    report_lines.append(f"\n{'='*78}\nUZUN BELGE CHUNKING ABLASYON DENEYİ\n{'='*78}")
    report_lines.append(df_chunk.to_string(index=False))

    # OCR Gürültü Dayanıklılık Deneyi
    print(f"\n{'='*78}\nOCR GÜRÜLTÜ DAYANIKLILIK DENEYİ\n{'='*78}")
    ocr_rows, ocr_mode = run_ocr_robustness_experiment(gliner_model)
    results_json["ocr_experiment"] = ocr_rows
    results_json["meta"]["ocr_experiment_mode"] = ocr_mode
    df_ocr = pd.DataFrame(ocr_rows)
    print(df_ocr.to_string(index=False))
    report_lines.append(f"\n{'='*78}\nOCR GÜRÜLTÜ DAYANIKLILIK DENEYİ ({ocr_mode})\n{'='*78}")
    report_lines.append(df_ocr.to_string(index=False))

    # Eşik Analizi Özeti
    df_th = pd.DataFrame(results_json["threshold_analysis"])
    report_lines.append(f"\n{'='*78}\nGÜVEN EŞİĞİ (THRESHOLD) HASSASİYET ANALİZİ\n{'='*78}")
    report_lines.append(df_th.to_string(index=False))

    # Önceki step4 fine-tuning / runtime sonuçları varsa koru
    eval_path = "evaluation_results.json"
    if os.path.exists(eval_path):
        try:
            with open(eval_path, "r", encoding="utf-8") as f:
                prev_eval = json.load(f)
            for keep_key in ("finetuning_comparison", "finetuning_per_label", "runtime_benchmark"):
                if keep_key in prev_eval:
                    results_json[keep_key] = prev_eval[keep_key]
            for meta_key in ("finetuned_gliner_available", "finetune_train_samples", "finetune_seconds"):
                if meta_key in prev_eval.get("meta", {}):
                    results_json["meta"][meta_key] = prev_eval["meta"][meta_key]
        except Exception:
            pass

    with open(eval_path, "w", encoding="utf-8") as f:
        json.dump(results_json, f, ensure_ascii=False, indent=2)

    with open("hata_analizi_raporu.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))

    print("\nTüm sonuçlar 'evaluation_results.json' ve 'hata_analizi_raporu.txt' dosyalarına kaydedildi.")


if __name__ == "__main__":
    run_all()
