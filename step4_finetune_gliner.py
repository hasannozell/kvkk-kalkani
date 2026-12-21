"""Türkçe KVKK GLiNER İnce Ayar (Fine-Tuning) ve Çıkarım Hız/ONNX Kıyaslama Hattı.

Amaç:
1. Test setlerinden (tr_realistic_benchmark.json) tamamen ayrık (data-leakage olmadan)
   sentetik Türkçe KVKK eğitim verisi üretmek (~280 örnek, 8 kategori + negatif örnekler).
2. `urchade/gliner_multi_pii-v1` modelini RTX GPU (veya CPU) üzerinde ince ayar yaparak
   `models/gliner_tr_kvkk_ft/` dizinine kaydetmek.
3. `tr_realistic_benchmark.json` üzerinde Zero-Shot GLiNER vs. Fine-Tuned GLiNER vs. Hibrit
   kıyaslamasını (Esnek + Katı F1) ölçmek.
4. Çıkarım hızı & donanım/ONNX kıyaslaması yapmak (PyTorch CPU vs. GPU FP32 vs. GPU FP16 vs. ONNX Runtime).
5. Sonuçları `evaluation_results.json` ve `hata_analizi_raporu.txt` dosyalarına eklemek.
"""

from __future__ import annotations

import json
import os
import random
import re
import time
from typing import Any

import numpy as np
import pandas as pd
import torch
from gliner import GLiNER
from gliner.data_processing.collator import SpanDataCollator
from gliner.training import Trainer, TrainingArguments

from core.config import GLINER_FINETUNED_DIR, GLINER_LABELS, GLINER_MODEL_NAME, GLINER_TO_STD
from core.detector import filter_gliner_raw, merge_entities, predict_gliner_raw, predict_regex
from core.validators import (
    make_invalid_luhn_card,
    make_invalid_tc,
    make_invalid_tr_iban,
    make_valid_luhn_card,
    make_valid_tc,
    make_valid_tr_iban,
)
from step3_evaluate import EIGHT_LABELS, score_predictions

# Standart etiket -> GLiNER eğitim etiket adı
STD_TO_GLINER_TRAIN = {
    "PERSON": "person",
    "PHONE": "phone number",
    "EMAIL": "email",
    "ID": "id card",
    "IBAN": "iban",
    "CREDIT_CARD": "credit card number",
    "LOCATION": "address",
    "DATE_OF_BIRTH": "date of birth",
}


def tokenize_with_spans(text: str) -> tuple[list[str], list[tuple[int, int]]]:
    """Metni GLiNER kelime tokenlarına ve karakter ofsetlerine böler."""
    tokens = []
    spans = []
    for m in re.finditer(r"\w+(?:[-_'.]\w+)*|\S", text):
        tokens.append(m.group())
        spans.append((m.start(), m.end()))
    return tokens, spans


def convert_to_gliner_sample(text: str, entities: list[dict[str, Any]]) -> dict[str, Any]:
    """Karakter tabanlı varlık listesini GLiNER'ın (tokenized_text, ner) formatına çevirir."""
    tokens, tok_spans = tokenize_with_spans(text)
    ner = []
    for ent in entities:
        g_lbl = STD_TO_GLINER_TRAIN.get(ent["label"])
        if not g_lbl:
            continue
        e_start, e_end = ent["start"], ent["end"]
        matched_idx = [
            i
            for i, (ts, te) in enumerate(tok_spans)
            if max(ts, e_start) < min(te, e_end)
        ]
        if matched_idx:
            ner.append([matched_idx[0], matched_idx[-1], g_lbl])
    return {"tokenized_text": tokens, "ner": ner}


def build_training_dataset(n_samples: int = 260, seed: int = 9999) -> list[dict[str, Any]]:
    """Test setinden tamamen bağımsız isimler, adresler ve şablonlarla Türkçe KVKK eğitim verisi üretir."""
    rng = random.Random(seed)

    # tr_realistic_benchmark.json ile sıfır çakışan eğitim isimleri
    train_names = [
        "Tarık Alkan", "Nihan Ergün", "Levent Soylu", "Sibel Uçar", "Furkan Başar",
        "Derya Karahan", "Cemil Tuna", "Ebru Bayrak", "Volkan Güler", "Meltem Sezer",
        "Uğur Taşkın", "Aylin Özer", "Rıza Çakır", "Şeyma Balcı", "Koray Özcan",
        "Gülşah Bilgin", "Okan Sönmez", "Funda Köse", "Sinan Demirci", "Duygu Işık",
        "Alper Kalkan", "Hatice Ünal", "Engin Kaplan", "Nurgül Şen", "Bora Tunç",
        "Melek Oral", "Cihan Avcı", "Yasemin Ekinci", "Tamer Güngör", "Sinem Dağ",
        "Kaan Toprak", "Elvan Sarı", "Halil Öz", "Betül Yüksel", "Serdar Mutlu",
        "Ece Çiçek", "Mert Durmaz", "Aslıhan Pek", "Ozan Yücel", "Kübra Akın",
    ]
    train_addresses = [
        "Fevzi Çakmak Caddesi No: 29 Kat: 2 Bahçelievler/İstanbul",
        "Mevlana Bulvarı No: 115 D: 8 Yenimahalle/Ankara",
        "Gazi Mustafa Kemal Bulvarı No: 54 Karşıyaka/İzmir",
        "Yıldız Mahallesi 305. Sokak No: 7 Bornova/İzmir",
        "Fatih Sultan Mehmet Bulvarı No: 91 Osmangazi/Bursa",
        "Atatürk Caddesi No: 18/5 İzmit/Kocaeli",
        "Adnan Menderes Bulvarı No: 42 Yenişehir/Mersin",
        "İnönü Caddesi Palmiye Apt. No: 14 İlkadım/Samsun",
        "Kurtuluş Mahallesi 88. Sokak No: 3 Tepebaşı/Eskişehir",
        "Vatan Caddesi No: 77 Fatih/İstanbul",
    ]
    train_dobs = [
        "09.03.1986", "21.07.1993", "15.10.1978", "04.02.1997", "18.06.1981",
        "29.11.1989", "12.01.1974", "07.08.1996", "25.04.1985", "10.12.1992",
    ]
    domains = ["posta.com.tr", "iletisim.org", "kurumsal.net", "mail.tr", "ofis.com"]

    def make_email(name: str) -> str:
        tr_map = str.maketrans("çğıöşüÇĞİÖŞÜ ", "cgiosucgiosu.")
        return f"{name.translate(tr_map).lower()}{rng.randint(1, 99)}@{rng.choice(domains)}"

    def make_phone() -> str:
        op = rng.choice(["530", "532", "533", "535", "541", "544", "552", "555"])
        p1, p2, p3 = rng.randint(100, 999), rng.randint(10, 99), rng.randint(10, 99)
        return rng.choice([
            f"0{op} {p1} {p2} {p3}",
            f"+90 {op} {p1} {p2} {p3}",
            f"0{op}{p1}{p2}{p3}",
            f"0({op}) {p1}-{p2}-{p3}",
        ])

    def make_tc() -> str:
        return make_valid_tc(f"{rng.randint(1,9)}{rng.randint(10000000,99999999)}")

    def make_bad_tc() -> str:
        return make_invalid_tc(f"{rng.randint(1,9)}{rng.randint(10000000,99999999)}")

    def make_iban() -> str:
        bban = "000100" + "".join(str(rng.randint(0, 9)) for _ in range(16))
        return make_valid_tr_iban(bban, grouped=rng.choice([True, False]))

    def make_bad_iban() -> str:
        bban = "000100" + "".join(str(rng.randint(0, 9)) for _ in range(16))
        return make_invalid_tr_iban(bban, grouped=True)

    def make_card() -> str:
        p15 = rng.choice(["4", "5", "6"]) + "".join(str(rng.randint(0, 9)) for _ in range(14))
        return make_valid_luhn_card(p15, grouped=rng.choice([True, False]))

    def make_bad_card() -> str:
        p15 = "4" + "".join(str(rng.randint(0, 9)) for _ in range(14))
        return make_invalid_luhn_card(p15, grouped=True)

    def build_raw(segments: list) -> dict[str, Any]:
        text = ""
        entities = []
        for seg in segments:
            if isinstance(seg, tuple):
                val, lbl = seg
                st = len(text)
                text += val
                entities.append({"value": val, "label": lbl, "start": st, "end": len(text)})
            else:
                text += seg
        return convert_to_gliner_sample(text, entities)

    dataset = []
    for i in range(n_samples):
        mode = i % 6
        p1, p2 = rng.sample(train_names, 2)
        if rng.random() < 0.25:
            p1 = p1.lower()

        if mode == 0:
            # Tam profil / İK kaydı
            dataset.append(build_raw([
                "Personel kaydı: ", (p1, "PERSON"), ", T.C. Kimlik: ", (make_tc(), "ID"),
                ", Doğum Tarihi: ", (rng.choice(train_dobs), "DATE_OF_BIRTH"),
                ", Maaş IBAN: ", (make_iban(), "IBAN"),
                ", İkamet: ", (rng.choice(train_addresses), "LOCATION"),
                ", Tel: ", (make_phone(), "PHONE"), ", E-posta: ", (make_email(p1), "EMAIL"),
                ". Dosya takip no: ", make_bad_tc(), "."
            ]))
        elif mode == 1:
            # Banka / Kart / İade
            dataset.append(build_raw([
                "Müşteri ", (p1, "PERSON"), " (TC: ", (make_tc(), "ID"), "), ",
                (make_card(), "CREDIT_CARD"), " nolu kredi kartı harcamasının ",
                (make_iban(), "IBAN"), " hesabına iadesini istedi. İletişim: ",
                (make_email(p1), "EMAIL"), " / ", (make_phone(), "PHONE"),
                ". Terminal barkod: ", make_bad_card(), "."
            ]))
        elif mode == 2:
            # Sağlık / Hasta kaydı
            dataset.append(build_raw([
                "Poliklinik kaydı: Hasta ", (p1, "PERSON"), " (TC ", (make_tc(), "ID"),
                ", D.T. ", (rng.choice(train_dobs), "DATE_OF_BIRTH"), "), hekim ",
                (p2, "PERSON"), " tarafından muayene edildi. Adres: ",
                (rng.choice(train_addresses), "LOCATION"), ", yakın tel: ", (make_phone(), "PHONE"), "."
            ]))
        elif mode == 3:
            # Ek almış isimler + finansal + aldatıcı IBAN
            dataset.append(build_raw([
                "Sözleşme ", (p1, "PERSON"), "'ın ve ", (p2, "PERSON"), "'in onayına sunuldu. ",
                "Ödeme IBAN: ", (make_iban(), "IBAN"), ", kart: ", (make_card(), "CREDIT_CARD"),
                " (eski geçersiz kod ", make_bad_iban(), " iptal edildi). ",
                "T.C.: ", (make_tc(), "ID"), "."
            ]))
        elif mode == 4:
            # Çağrı merkezi gürültülü not
            dataset.append(build_raw([
                "cagri notu: ", (p1, "PERSON"), " aradi dogum tarihi ", (rng.choice(train_dobs), "DATE_OF_BIRTH"),
                " yeni teslimat adresi ", (rng.choice(train_addresses), "LOCATION"),
                " cep ", (make_phone(), "PHONE"), " mail ", (make_email(p1), "EMAIL"),
                " siparis referans ", make_bad_tc()
            ]))
        else:
            # Negatif örnek (PII yok — sahte kodlar / kurumlar / normal tarihler)
            dataset.append(build_raw([
                f"Kurumsal Duyuru ({rng.choice(['11.05.2026', '20.09.2026', '03.11.2026'])}): ",
                f"Ankara ve İzmir şubeleri stok sayım raporu onaylandı. Evrak no: {make_bad_tc()}, ",
                f"barkod: {make_bad_card()}, iptal referans: {make_bad_iban()}."
            ]))

    return dataset


def run_runtime_benchmark(model: GLiNER, sample_texts: list[str]) -> list[dict[str, Any]]:
    """PyTorch CPU vs. GPU FP32 vs. GPU FP16 (AMP) ve ONNX Runtime encoder çıkarım hızını kıyaslar."""
    results = []
    bench_texts = sample_texts[:12]

    # 1. PyTorch CPU (FP32)
    model_cpu = model.to("cpu")
    model_cpu.eval()
    _ = model_cpu.predict_entities(bench_texts[0], GLINER_LABELS, threshold=0.5)
    t0 = time.perf_counter()
    for txt in bench_texts:
        model_cpu.predict_entities(txt, GLINER_LABELS, threshold=0.5)
    cpu_ms = ((time.perf_counter() - t0) * 1000) / len(bench_texts)
    results.append({
        "Ortam": "PyTorch CPU (FP32)",
        "Ort_Sure_ms": round(cpu_ms, 2),
        "Metin_Saniye": round(1000.0 / max(cpu_ms, 0.01), 2),
        "Hizlanma_x": 1.0,
    })

    # 2. PyTorch CUDA (FP32) & AMP (FP16)
    if torch.cuda.is_available():
        model_gpu = model.to("cuda")
        model_gpu.eval()
        torch.cuda.synchronize()
        _ = model_gpu.predict_entities(bench_texts[0], GLINER_LABELS, threshold=0.5)
        torch.cuda.synchronize()

        t1 = time.perf_counter()
        for txt in bench_texts:
            model_gpu.predict_entities(txt, GLINER_LABELS, threshold=0.5)
        torch.cuda.synchronize()
        gpu_fp32_ms = ((time.perf_counter() - t1) * 1000) / len(bench_texts)
        results.append({
            "Ortam": f"PyTorch GPU FP32 ({torch.cuda.get_device_name(0)})",
            "Ort_Sure_ms": round(gpu_fp32_ms, 2),
            "Metin_Saniye": round(1000.0 / max(gpu_fp32_ms, 0.01), 2),
            "Hizlanma_x": round(cpu_ms / max(gpu_fp32_ms, 0.01), 2),
        })

        # AMP FP16
        with torch.amp.autocast("cuda", dtype=torch.float16):
            _ = model_gpu.predict_entities(bench_texts[0], GLINER_LABELS, threshold=0.5)
        torch.cuda.synchronize()
        t2 = time.perf_counter()
        with torch.amp.autocast("cuda", dtype=torch.float16):
            for txt in bench_texts:
                model_gpu.predict_entities(txt, GLINER_LABELS, threshold=0.5)
        torch.cuda.synchronize()
        gpu_fp16_ms = ((time.perf_counter() - t2) * 1000) / len(bench_texts)
        results.append({
            "Ortam": "PyTorch GPU AMP (FP16)",
            "Ort_Sure_ms": round(gpu_fp16_ms, 2),
            "Metin_Saniye": round(1000.0 / max(gpu_fp16_ms, 0.01), 2),
            "Hizlanma_x": round(cpu_ms / max(gpu_fp16_ms, 0.01), 2),
        })

    # 3. ONNX Runtime (Backbone Encoder CPU Kıyaslaması)
    try:
        import onnxruntime as ort

        backbone = model.model.token_rep_layer.bert_layer.model.to("cpu").eval()
        tok = model.data_processor.transformer_tokenizer
        enc_sample = tok(bench_texts[0], return_tensors="pt", truncation=True, max_length=128)
        onnx_path = os.path.join(GLINER_FINETUNED_DIR, "backbone_bench.onnx")
        os.makedirs(GLINER_FINETUNED_DIR, exist_ok=True)

        with torch.no_grad():
            torch.onnx.export(
                backbone,
                (enc_sample["input_ids"], enc_sample["attention_mask"]),
                onnx_path,
                input_names=["input_ids", "attention_mask"],
                output_names=["last_hidden_state"],
                dynamic_axes={
                    "input_ids": {0: "batch", 1: "seq"},
                    "attention_mask": {0: "batch", 1: "seq"},
                    "last_hidden_state": {0: "batch", 1: "seq"},
                },
                opset_version=17,
                dynamo=False,
            )

        sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
        # Warmup
        _ = sess.run(None, {
            "input_ids": enc_sample["input_ids"].numpy(),
            "attention_mask": enc_sample["attention_mask"].numpy(),
        })
        t_ort = time.perf_counter()
        for txt in bench_texts:
            enc = tok(txt, return_tensors="np", truncation=True, max_length=128)
            sess.run(None, {"input_ids": enc["input_ids"], "attention_mask": enc["attention_mask"]})
        ort_ms = ((time.perf_counter() - t_ort) * 1000) / len(bench_texts)
        results.append({
            "Ortam": "ONNX Runtime CPU (Backbone Encoder)",
            "Ort_Sure_ms": round(ort_ms, 2),
            "Metin_Saniye": round(1000.0 / max(ort_ms, 0.01), 2),
            "Hizlanma_x": round(cpu_ms / max(ort_ms, 0.01), 2),
        })
        if os.path.exists(onnx_path):
            os.remove(onnx_path)
    except Exception as exc:
        print(f"[Bilgi] ONNX Runtime export atlandı ({exc.__class__.__name__}: {exc})")

    if torch.cuda.is_available():
        model.to("cuda")
    return results


def main():
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Cihaz: {device} ({torch.cuda.get_device_name(0) if device == 'cuda' else 'CPU'})")

    # 1. Test setini yükle (8 kategorili gerçekçi benchmark)
    with open("tr_realistic_benchmark.json", "r", encoding="utf-8") as f:
        test_data = json.load(f)

    # 2. Zero-Shot GLiNER taban ölçümü
    print("Zero-Shot GLiNER yükleniyor ve değerlendiriliyor...")
    zs_model = GLiNER.from_pretrained(GLINER_MODEL_NAME, local_files_only=True).to(device)
    t0 = time.perf_counter()
    zs_preds = [
        filter_gliner_raw(
            predict_gliner_raw(item["text"], zs_model, threshold=0.5, labels=GLINER_LABELS),
            threshold=0.5,
            label_map=GLINER_TO_STD,
        )
        for item in test_data
    ]
    zs_ms = ((time.perf_counter() - t0) * 1000) / len(test_data)

    regex_preds = [
        predict_regex(item["text"], strict_tc=True, strict_iban=True, include_dob=True, include_extended=False)
        for item in test_data
    ]
    zs_hybrid_preds = [merge_entities(r, g) for r, g in zip(regex_preds, zs_preds)]

    # 3. Eğitim verisi oluştur ve Fine-Tuning çalıştır
    print("Türkçe KVKK eğitim verisi üretiliyor (240 eğitim + 40 doğrulama)...")
    all_train = build_training_dataset(n_samples=280, seed=9999)
    train_split = all_train[:240]
    eval_split = all_train[240:]

    print("GLiNER Türkçe KVKK Fine-Tuning başlatılıyor (3 epoch)...")
    os.makedirs(GLINER_FINETUNED_DIR, exist_ok=True)
    ft_model = GLiNER.from_pretrained(GLINER_MODEL_NAME, local_files_only=True)
    data_collator = SpanDataCollator(
        ft_model.config,
        data_processor=ft_model.data_processor,
        prepare_labels=True,
    )

    training_args = TrainingArguments(
        output_dir=os.path.join(GLINER_FINETUNED_DIR, "tmp_ckpt"),
        learning_rate=1.5e-5,
        weight_decay=0.01,
        others_lr=5e-5,
        others_weight_decay=0.01,
        lr_scheduler_type="linear",
        warmup_ratio=0.1,
        per_device_train_batch_size=4,
        per_device_eval_batch_size=4,
        num_train_epochs=3,
        eval_strategy="no",
        save_strategy="no",
        logging_steps=20,
        dataloader_num_workers=0,
        use_cpu=(device == "cpu"),
        fp16=(device == "cuda"),
        report_to="none",
        seed=42,
    )

    t_train_start = time.perf_counter()
    trainer = Trainer(
        model=ft_model,
        args=training_args,
        train_dataset=train_split,
        eval_dataset=eval_split,
        data_collator=data_collator,
    )
    trainer.train()
    train_seconds = round(time.perf_counter() - t_train_start, 1)
    print(f"Fine-Tuning tamamlandı ({train_seconds} sn). Model kaydediliyor: {GLINER_FINETUNED_DIR}")

    ft_model.save_pretrained(GLINER_FINETUNED_DIR)
    ft_model = ft_model.to(device)
    ft_model.eval()

    # 4. Fine-Tuned GLiNER değerlendirmesi
    t1 = time.perf_counter()
    ft_preds = [
        filter_gliner_raw(
            predict_gliner_raw(item["text"], ft_model, threshold=0.5, labels=GLINER_LABELS),
            threshold=0.5,
            label_map=GLINER_TO_STD,
            source_name="GLiNER-FT",
        )
        for item in test_data
    ]
    ft_ms = ((time.perf_counter() - t1) * 1000) / len(test_data)
    ft_hybrid_preds = [merge_entities(r, g) for r, g in zip(regex_preds, ft_preds)]

    # 5. Kıyaslama tabloları
    rows_zs, _ = score_predictions(test_data, zs_preds, "GLiNER (Zero-Shot)", zs_ms, EIGHT_LABELS)
    rows_ft, _ = score_predictions(test_data, ft_preds, "GLiNER (Fine-Tuned TR)", ft_ms, EIGHT_LABELS)
    rows_h_zs, _ = score_predictions(test_data, zs_hybrid_preds, "Hibrit (Zero-Shot)", zs_ms, EIGHT_LABELS)
    rows_h_ft, _ = score_predictions(test_data, ft_hybrid_preds, "Hibrit (Fine-Tuned TR)", ft_ms, EIGHT_LABELS)

    all_ft_rows = rows_zs + rows_ft + rows_h_zs + rows_h_ft
    summary_rows = [r for r in all_ft_rows if r["Etiket"] == "GENEL"]
    per_label_compare = [
        r for r in (rows_zs + rows_ft) if r["Etiket"] != "GENEL"
    ]

    print(f"\n{'='*78}\nZERO-SHOT vs FINE-TUNED GLiNER KIYASLAMASI (8 KATEGORİ — 60 METİN)\n{'='*78}")
    print(pd.DataFrame(summary_rows).to_string(index=False))
    print("\n--- Kategori Bazlı Zero-Shot vs Fine-Tuned ---")
    print(pd.DataFrame(per_label_compare)[["Yöntem", "Etiket", "Precision", "Recall", "F1", "Strict_F1", "FP", "FN"]].to_string(index=False))

    # 6. Runtime / ONNX hız kıyaslaması
    print(f"\n{'='*78}\nÇIKARIM HIZI & ONNX RUNTIME KIYASLAMASI\n{'='*78}")
    runtime_rows = run_runtime_benchmark(ft_model, [d["text"] for d in test_data])
    print(pd.DataFrame(runtime_rows).to_string(index=False))

    # 7. evaluation_results.json ve hata_analizi_raporu.txt güncelle
    eval_path = "evaluation_results.json"
    if os.path.exists(eval_path):
        with open(eval_path, "r", encoding="utf-8") as f:
            eval_data = json.load(f)
    else:
        eval_data = {"meta": {}, "datasets": {}}

    eval_data.setdefault("meta", {})["finetuned_gliner_available"] = True
    eval_data["meta"]["finetune_train_samples"] = len(train_split)
    eval_data["meta"]["finetune_seconds"] = train_seconds
    eval_data["finetuning_comparison"] = summary_rows
    eval_data["finetuning_per_label"] = per_label_compare
    eval_data["runtime_benchmark"] = runtime_rows

    with open(eval_path, "w", encoding="utf-8") as f:
        json.dump(eval_data, f, ensure_ascii=False, indent=2)

    with open("hata_analizi_raporu.txt", "a", encoding="utf-8") as f:
        f.write(f"\n\n{'='*78}\nZERO-SHOT vs FINE-TUNED GLiNER (Eğitim: {len(train_split)} örnek, {train_seconds} sn)\n{'='*78}\n")
        f.write(pd.DataFrame(summary_rows).to_string(index=False))
        f.write("\n\n--- Kategori Bazlı Zero-Shot vs Fine-Tuned ---\n")
        f.write(pd.DataFrame(per_label_compare)[["Yöntem", "Etiket", "Precision", "Recall", "F1", "Strict_F1", "FP", "FN"]].to_string(index=False))
        f.write(f"\n\n{'='*78}\nÇIKARIM HIZI & ONNX RUNTIME KIYASLAMASI\n{'='*78}\n")
        f.write(pd.DataFrame(runtime_rows).to_string(index=False))

    print("\nFine-tuning ve runtime sonuçları 'evaluation_results.json' içine kaydedildi.")


if __name__ == "__main__":
    main()
