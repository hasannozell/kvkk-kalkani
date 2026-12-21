"""Çağrı Merkezi Ses Kaydı Anonimleştirme (Audio PII): Transkripsiyon + Bip/Sessiz Sansürleme."""

from __future__ import annotations

import io
import math
import re
import wave
from functools import lru_cache
from typing import Any

import numpy as np


def read_wav_bytes(wav_bytes: bytes) -> tuple[int, np.ndarray, int]:
    """PCM WAV baytlarını (sample_rate, float32_samples[-1..1], n_channels) olarak okur."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sampwidth == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Desteklenmeyen WAV örnek genişliği: {sampwidth} bayt")

    if n_channels > 1:
        data = data.reshape(-1, n_channels)
    return sr, data, n_channels


def write_wav_bytes(sample_rate: int, samples: np.ndarray) -> bytes:
    """float32 [-1..1] ses dizisini 16-bit PCM WAV baytlarına yazar."""
    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    n_channels = 1 if pcm16.ndim == 1 else pcm16.shape[1]

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(n_channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    buf.seek(0)
    return buf.getvalue()


def get_wav_duration_sec(wav_bytes: bytes) -> float:
    sr, samples, _ = read_wav_bytes(wav_bytes)
    n_frames = samples.shape[0]
    return float(n_frames) / float(max(1, sr))


def generate_demo_call_wav(sample_rate: int = 16000) -> tuple[bytes, str, list[dict[str, Any]]]:
    """Çağrı merkezi demo akışı için konuşma ritimli sentetik .wav kaydı ve zaman damgalı döküm üretir."""
    transcript = (
        "Merhaba ben Ahmet Yılmaz. Kimlik numaram 10000000146, "
        "telefon numaram 0532 555 44 33. İade tutarının "
        "TR33 0006 1005 1978 6457 8413 26 IBAN hesabıma yatırılmasını istiyorum. "
        "E-posta adresim ahmet.yilmaz@ornek.com ve kan grubum A Rh+."
    )
    duration_sec = 12.0
    n_samples = int(duration_sec * sample_rate)
    t = np.linspace(0.0, duration_sec, n_samples, endpoint=False, dtype=np.float32)

    # Doğal konuşma hecelerini andıran yumuşak harmonik zarf (bip sansürüyle farkı net duyulur)
    rng = np.random.default_rng(42)
    envelope = (
        0.5
        + 0.35 * np.sin(2 * np.pi * 3.2 * t)
        + 0.15 * np.sin(2 * np.pi * 7.1 * t)
    )
    envelope = np.clip(envelope, 0.05, 1.0)
    base_voice = (
        0.18 * np.sin(2 * np.pi * 165.0 * t)
        + 0.10 * np.sin(2 * np.pi * 330.0 * t)
        + 0.05 * np.sin(2 * np.pi * 495.0 * t)
        + 0.015 * rng.normal(0.0, 1.0, n_samples).astype(np.float32)
    )
    signal = (base_voice * envelope).astype(np.float32)

    wav_bytes = write_wav_bytes(sample_rate, signal)
    word_segments = align_transcript_to_duration(transcript, duration_sec)
    return wav_bytes, transcript, word_segments


def align_transcript_to_duration(transcript: str, duration_sec: float) -> list[dict[str, Any]]:
    """Metindeki her kelimeyi karakter uzunluğu oranıyla ses kaydının saniye aralığına hizalar."""
    matches = list(re.finditer(r"\S+", transcript))
    if not matches or duration_sec <= 0:
        return []

    total_weight = sum(max(1, len(m.group())) + 1 for m in matches)
    segments: list[dict[str, Any]] = []
    cursor_weight = 0

    for m in matches:
        w_len = max(1, len(m.group()))
        start_sec = (cursor_weight / total_weight) * duration_sec
        cursor_weight += w_len + 1
        end_sec = (cursor_weight / total_weight) * duration_sec
        segments.append(
            {
                "text": m.group(),
                "char_start": m.start(),
                "char_end": m.end(),
                "start_sec": round(start_sec, 3),
                "end_sec": round(end_sec, 3),
            }
        )
    return segments


@lru_cache(maxsize=1)
def _load_local_whisper_pipeline(model_name: str = "openai/whisper-small"):
    """Yerel önbellekte Whisper varsa HuggingFace ASR pipeline olarak yükler."""
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

    processor = AutoProcessor.from_pretrained(model_name, local_files_only=True)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(model_name, local_files_only=True)
    device = 0 if torch.cuda.is_available() else -1
    return pipeline(
        "automatic-speech-recognition",
        model=model,
        tokenizer=processor.tokenizer,
        feature_extractor=processor.feature_extractor,
        return_timestamps="word",
        device=device,
    )


def has_local_whisper(model_name: str = "openai/whisper-small") -> bool:
    try:
        _load_local_whisper_pipeline(model_name)
        return True
    except Exception:
        return False


def transcribe_audio_with_timestamps(
    wav_bytes: bytes,
    fallback_transcript: str = "",
    model_name: str = "openai/whisper-small",
) -> tuple[str, list[dict[str, Any]], str]:
    """Yerel Whisper ile zaman damgalı konuşma dökümü çıkarır; Whisper yoksa verilen dökümü sesle hizalar."""
    sr, samples, n_ch = read_wav_bytes(wav_bytes)
    duration_sec = float(samples.shape[0]) / float(max(1, sr))
    mono = samples.mean(axis=1) if n_ch > 1 else samples

    if not fallback_transcript.strip():
        try:
            asr = _load_local_whisper_pipeline(model_name)
            res = asr({"raw": mono, "sampling_rate": sr}, generate_kwargs={"language": "turkish"})
            text = str(res.get("text", "")).strip()
            chunks = res.get("chunks", [])
            word_segments = []
            cursor = 0
            for ch in chunks:
                w = str(ch.get("text", "")).strip()
                ts = ch.get("timestamp", (0.0, 0.0))
                if not w:
                    continue
                idx = text.find(w, cursor)
                if idx == -1:
                    idx = cursor
                end_idx = idx + len(w)
                cursor = end_idx
                s_sec = float(ts[0] or 0.0)
                e_sec = float(ts[1] if ts[1] is not None else min(duration_sec, s_sec + 0.35))
                word_segments.append(
                    {
                        "text": w,
                        "char_start": idx,
                        "char_end": end_idx,
                        "start_sec": round(s_sec, 3),
                        "end_sec": round(e_sec, 3),
                    }
                )
            if not word_segments and text:
                word_segments = align_transcript_to_duration(text, duration_sec)
            return text, word_segments, f"Whisper ({model_name})"
        except Exception:
            return "", [], "unavailable"

    aligned = align_transcript_to_duration(fallback_transcript.strip(), duration_sec)
    return fallback_transcript.strip(), aligned, "Zaman Hizalı Döküm"


def map_entities_to_time_intervals(
    entities: list[dict[str, Any]],
    word_segments: list[dict[str, Any]],
    duration_sec: float,
    pad_sec: float = 0.06,
) -> list[dict[str, Any]]:
    """Tespit edilen PII karakter aralıklarını ses kaydındaki saniye aralıklarına eşler."""
    intervals: list[dict[str, Any]] = []
    for ent in entities:
        e_start, e_end = ent["start"], ent["end"]
        overlapping = [
            seg
            for seg in word_segments
            if max(e_start, seg["char_start"]) < min(e_end, seg["char_end"])
        ]
        if not overlapping:
            continue
        t0 = max(0.0, min(s["start_sec"] for s in overlapping) - pad_sec)
        t1 = min(duration_sec, max(s["end_sec"] for s in overlapping) + pad_sec)
        intervals.append(
            {
                "label": ent["label"],
                "value": ent["value"],
                "start_sec": round(t0, 3),
                "end_sec": round(t1, 3),
            }
        )
    return sorted(intervals, key=lambda x: x["start_sec"])


def redact_audio_wav_bytes(
    wav_bytes: bytes,
    intervals: list[dict[str, Any]],
    mode: str = "beep",
    beep_freq: float = 1000.0,
    beep_amp: float = 0.35,
) -> bytes:
    """Ses kaydında kişisel verilerin geçtiği saniyeleri 1000 Hz bip tonu veya sessizlikle sansürler."""
    sr, samples, n_ch = read_wav_bytes(wav_bytes)
    out = samples.copy()
    n_frames = out.shape[0]
    fade_len = max(1, int(0.01 * sr))  # 10 ms yumuşak geçiş

    for iv in intervals:
        i0 = max(0, int(round(iv["start_sec"] * sr)))
        i1 = min(n_frames, int(round(iv["end_sec"] * sr)))
        seg_len = i1 - i0
        if seg_len <= 0:
            continue

        if mode == "mute":
            replacement = np.zeros(seg_len, dtype=np.float32)
        else:
            t = np.arange(seg_len, dtype=np.float32) / float(sr)
            tone = (beep_amp * np.sin(2.0 * math.pi * beep_freq * t)).astype(np.float32)
            fl = min(fade_len, seg_len // 2)
            if fl > 1:
                ramp = np.linspace(0.0, 1.0, fl, dtype=np.float32)
                tone[:fl] *= ramp
                tone[-fl:] *= ramp[::-1]
            replacement = tone

        if n_ch == 1:
            out[i0:i1] = replacement
        else:
            out[i0:i1, :] = replacement[:, None]

    return write_wav_bytes(sr, out)


def compute_waveform_envelope(
    wav_bytes: bytes,
    intervals: list[dict[str, Any]] | None = None,
    bins: int = 160,
) -> list[dict[str, Any]]:
    """Altair dalga formu grafiği için zaman-genlik ve sansür durumu noktaları üretir."""
    sr, samples, n_ch = read_wav_bytes(wav_bytes)
    mono = samples.mean(axis=1) if n_ch > 1 else samples
    n_frames = len(mono)
    if n_frames == 0:
        return []

    duration = n_frames / float(sr)
    step = max(1, n_frames // bins)
    iv_list = intervals or []
    rows = []
    for idx in range(0, n_frames, step):
        chunk = mono[idx : idx + step]
        t_sec = round((idx + len(chunk) / 2.0) / float(sr), 2)
        amp = round(float(np.max(np.abs(chunk))), 4)
        is_redacted = any(iv["start_sec"] <= t_sec <= iv["end_sec"] for iv in iv_list)
        rows.append(
            {
                "Saniye": min(round(duration, 2), t_sec),
                "Genlik": amp,
                "Durum": "Sansürlenen PII" if is_redacted else "Normal Konuşma",
            }
        )
    return rows
