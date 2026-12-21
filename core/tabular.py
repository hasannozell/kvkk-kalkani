"""Excel (.xlsx) ve CSV tablo anonimleştirme, sütun PII profilleme ve k-Anonimlik motoru."""

from __future__ import annotations

import csv
import io
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from typing import Any, Callable
from xml.sax.saxutils import escape as xml_escape

import pandas as pd

from core.config import KVKK_ARTICLE6_CATEGORIES, tr_lower
from core.masker import mask_text

DIRECT_IDENTIFIER_HINTS = {
    "PERSON": ("ad", "isim", "soyad", "ad_soyad", "ad soyad", "musteri", "müşteri", "calisan", "çalışan", "hasta", "name", "fullname"),
    "ID": ("tc", "tckn", "kimlik", "tc_no", "tc no", "ssn", "passport", "pasaport"),
    "TAX_ID": ("vkn", "vergi", "vergi_no", "tax"),
    "PHONE": ("tel", "telefon", "gsm", "cep", "phone", "mobile"),
    "EMAIL": ("mail", "email", "e-posta", "eposta"),
    "IBAN": ("iban", "hesap_no", "hesap no"),
    "CREDIT_CARD": ("kart", "card", "kredi_karti", "credit"),
    "LICENSE_PLATE": ("plaka", "plate", "arac"),
    "IP_ADDRESS": ("ip", "ip_adresi", "mac"),
    "DATE_OF_BIRTH": ("dogum", "doğum", "dob", "birth"),
    "SENSITIVE_HEALTH": ("kan_grubu", "kan grubu", "tani", "tanı", "hastalik", "hastalık", "saglik", "sağlık", "engel", "diagnosis"),
}

QUASI_IDENTIFIER_HINTS = {
    "AGE": ("yas", "yaş", "age"),
    "SALARY": ("maas", "maaş", "gelir", "ucret", "ücret", "salary", "income"),
    "CITY": ("sehir", "şehir", "il", "ilce", "ilçe", "adres", "konum", "city", "district", "region"),
    "POSTAL": ("posta", "zip", "postal"),
    "GENDER": ("cinsiyet", "gender", "sex"),
    "BIRTH_YEAR": ("dogum_yili", "doğum yılı", "birth_year"),
}

TR_CITY_TO_REGION = {
    "istanbul": "Marmara", "bursa": "Marmara", "kocaeli": "Marmara", "tekirdağ": "Marmara",
    "edirne": "Marmara", "balıkesir": "Marmara", "sakarya": "Marmara", "çanakkale": "Marmara",
    "ankara": "İç Anadolu", "konya": "İç Anadolu", "eskişehir": "İç Anadolu", "kayseri": "İç Anadolu",
    "sivas": "İç Anadolu", "aksaray": "İç Anadolu", "nevşehir": "İç Anadolu",
    "izmir": "Ege", "aydın": "Ege", "muğla": "Ege", "denizli": "Ege", "manisa": "Ege", "afyonkarahisar": "Ege",
    "antalya": "Akdeniz", "adana": "Akdeniz", "mersin": "Akdeniz", "hatay": "Akdeniz", "ısparta": "Akdeniz",
    "trabzon": "Karadeniz", "samsun": "Karadeniz", "ordu": "Karadeniz", "rize": "Karadeniz", "zonguldak": "Karadeniz",
    "erzurum": "Doğu Anadolu", "van": "Doğu Anadolu", "malatya": "Doğu Anadolu", "elazığ": "Doğu Anadolu",
    "gaziantep": "Güneydoğu Anadolu", "diyarbakır": "Güneydoğu Anadolu", "şanlıurfa": "Güneydoğu Anadolu", "mardin": "Güneydoğu Anadolu",
}


# ---------------------------------------------------------------------------
# 1. Saf Python OOXML (.xlsx) Okuyucu / Yazıcı (openpyxl yoksa otomatik devreye girer)
# ---------------------------------------------------------------------------
def _col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)


def _index_to_col_letters(idx: int) -> str:
    letters = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(ord("A") + rem))
    return "".join(reversed(letters))


def _read_xlsx_pure_python(file_bytes: bytes) -> pd.DataFrame:
    ns_main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{ns_main}si"):
                texts = [t.text or "" for t in si.iter(f"{ns_main}t")]
                shared_strings.append("".join(texts))

        sheet_candidates = sorted(
            n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)
        )
        if not sheet_candidates:
            return pd.DataFrame()
        sheet_root = ET.fromstring(zf.read(sheet_candidates[0]))

        rows_data: list[list[Any]] = []
        max_cols = 0
        for row_el in sheet_root.iter(f"{ns_main}row"):
            row_map: dict[int, Any] = {}
            for c_el in row_el.findall(f"{ns_main}c"):
                ref = c_el.attrib.get("r", "")
                col_letters = "".join(ch for ch in ref if ch.isalpha())
                col_idx = _col_letters_to_index(col_letters) if col_letters else len(row_map)
                c_type = c_el.attrib.get("t", "")

                val: Any = ""
                if c_type == "inlineStr":
                    val = "".join(t.text or "" for t in c_el.iter(f"{ns_main}t"))
                else:
                    v_el = c_el.find(f"{ns_main}v")
                    raw_v = v_el.text if (v_el is not None and v_el.text is not None) else ""
                    if c_type == "s" and raw_v.isdigit():
                        s_idx = int(raw_v)
                        val = shared_strings[s_idx] if s_idx < len(shared_strings) else ""
                    elif c_type == "b":
                        val = raw_v == "1"
                    elif raw_v != "":
                        try:
                            f_val = float(raw_v)
                            val = int(f_val) if f_val.is_integer() and "." not in raw_v else f_val
                        except ValueError:
                            val = raw_v
                row_map[col_idx] = val
                max_cols = max(max_cols, col_idx + 1)

            if row_map:
                rows_data.append([row_map.get(i, "") for i in range(max_cols)])

        if not rows_data:
            return pd.DataFrame()
        headers = [str(h) if str(h).strip() else f"Sutun_{i+1}" for i, h in enumerate(rows_data[0])]
        body = [r + [""] * (len(headers) - len(r)) for r in rows_data[1:]]
        return pd.DataFrame(body, columns=headers)


def _write_xlsx_pure_python(df: pd.DataFrame, sheet_name: str = "Anonimlestirilmis") -> bytes:
    buf = io.BytesIO()
    cols = [str(c) for c in df.columns]

    sheet_rows_xml = []
    # Başlık satırı
    header_cells = []
    for ci, col_name in enumerate(cols):
        ref = f"{_index_to_col_letters(ci)}1"
        header_cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(col_name)}</t></is></c>')
    sheet_rows_xml.append(f'<row r="1">{"".join(header_cells)}</row>')

    # Veri satırları
    for ri, (_, row) in enumerate(df.iterrows(), start=2):
        row_cells = []
        for ci, val in enumerate(row):
            ref = f"{_index_to_col_letters(ci)}{ri}"
            if pd.isna(val):
                continue
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                row_cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                row_cells.append(
                    f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(str(val))}</t></is></c>'
                )
        sheet_rows_xml.append(f'<row r="{ri}">{"".join(row_cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows_xml)}</sheetData>'
        "</worksheet>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{xml_escape(sheet_name[:31])}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"))

    buf.seek(0)
    return buf.getvalue()


def read_tabular_bytes(file_name: str, file_bytes: bytes) -> pd.DataFrame:
    """CSV veya Excel (.xlsx) baytlarından DataFrame okur."""
    ext = file_name.lower().split(".")[-1]
    if ext == "csv":
        text = None
        for enc in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
            try:
                text = file_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = file_bytes.decode("utf-8", errors="ignore")
        try:
            dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t|")
            sep = dialect.delimiter
        except Exception:
            sep = ";" if text.count(";") > text.count(",") else ","
        return pd.read_csv(io.StringIO(text), sep=sep)
    elif ext == "xlsx":
        try:
            return pd.read_excel(io.BytesIO(file_bytes), engine="openpyxl")
        except Exception:
            return _read_xlsx_pure_python(file_bytes)
    raise ValueError(f"Desteklenmeyen tablo formatı: .{ext}")


def write_xlsx_bytes(df: pd.DataFrame) -> bytes:
    """DataFrame'i .xlsx baytlarına dönüştürür (openpyxl varsa onu, yoksa dahili OOXML yazıcıyı kullanır)."""
    try:
        buf = io.BytesIO()
        df.to_excel(buf, index=False, engine="openpyxl")
        buf.seek(0)
        return buf.getvalue()
    except Exception:
        return _write_xlsx_pure_python(df)


# ---------------------------------------------------------------------------
# 2. Sütun Profilleme, Genelleştirme ve k-Anonimlik
# ---------------------------------------------------------------------------
def _match_hint(col_name: str, hints_dict: dict[str, tuple[str, ...]]) -> str | None:
    norm = re.sub(r"[\s\-]+", "_", tr_lower(col_name).strip())
    for key, keywords in hints_dict.items():
        for kw in keywords:
            if norm == kw or norm.startswith(kw + "_") or norm.endswith("_" + kw) or (len(kw) >= 4 and kw in norm):
                return key
    return None


def profile_dataframe_pii(
    df: pd.DataFrame,
    detect_fn: Callable[[str], list[dict[str, Any]]] | None = None,
    sample_rows: int = 30,
) -> list[dict[str, Any]]:
    """Her sütunun KVKK rolünü (Direkt PII, Yarı Tanımlayıcı, Madde 6, Güvenli) ve önerilen eylemi çıkarır."""
    profiles = []
    sample_df = df.head(sample_rows)

    for col in df.columns:
        col_str = str(col)
        hint_direct = _match_hint(col_str, DIRECT_IDENTIFIER_HINTS)
        hint_quasi = _match_hint(col_str, QUASI_IDENTIFIER_HINTS)

        detected_counts: Counter = Counter()
        if detect_fn is not None:
            for val in sample_df[col].dropna().astype(str):
                if not val.strip():
                    continue
                for ent in detect_fn(val):
                    detected_counts[ent["label"]] += 1

        top_detected = detected_counts.most_common(1)[0][0] if detected_counts else None
        detected_hits = sum(detected_counts.values())

        if hint_direct == "SENSITIVE_HEALTH" or top_detected in KVKK_ARTICLE6_CATEGORIES:
            role = "Özel Nitelikli (KVKK Md.6)"
            pii_type = "SENSITIVE_HEALTH"
            action = "Maskele"
        elif hint_direct is not None:
            role = "Direkt Tanımlayıcı (PII)"
            pii_type = hint_direct
            action = "Maskele"
        elif hint_quasi is not None:
            role = "Yarı Tanımlayıcı (k-Anonimlik)"
            pii_type = hint_quasi
            action = "Genelleştir"
        elif top_detected is not None and detected_hits >= max(1, int(len(sample_df) * 0.2)):
            role = "Direkt Tanımlayıcı (PII)"
            pii_type = top_detected
            action = "Maskele"
        else:
            role = "Genel / Güvenli"
            pii_type = "-"
            action = "Koru"

        profiles.append({
            "Sütun": col_str,
            "KVKK Rolü": role,
            "Tespit Türü": pii_type,
            "Örnek Tespit": detected_hits,
            "Eylem": action,
        })
    return profiles


def generalize_value(val: Any, quasi_type: str | None = None, bin_size: int | None = None) -> Any:
    """Sayısal veya coğrafi yarı tanımlayıcı değeri aralığa/bölgeye genelleştirir."""
    if pd.isna(val) or str(val).strip() == "":
        return val

    if quasi_type == "CITY":
        city_key = tr_lower(str(val).strip())
        for city, region in TR_CITY_TO_REGION.items():
            if city in city_key:
                return region
        return "Diğer Bölge"

    if quasi_type == "POSTAL":
        digits = re.sub(r"\D", "", str(val))
        return digits[:2] + "***" if len(digits) >= 2 else "***"

    # Sayısal genelleştirme (Yaş -> 10'luk bant, Maaş -> 10.000'lik bant, Doğum Yılı -> 5'lik bant)
    try:
        num = float(str(val).replace(".", "").replace(",", ".")) if isinstance(val, str) and re.fullmatch(r"\d{1,3}(\.\d{3})+", val.strip()) else float(val)
    except (ValueError, TypeError):
        return val

    if bin_size is None:
        if quasi_type == "AGE":
            bin_size = 10
        elif quasi_type == "SALARY":
            bin_size = 10000
        elif quasi_type == "BIRTH_YEAR":
            bin_size = 5
        else:
            bin_size = 10 if abs(num) < 200 else 1000

    low = int(math.floor(num / bin_size) * bin_size)
    high = low + bin_size - 1
    return f"{low}-{high}"


def compute_k_anonymity(df: pd.DataFrame, quasi_cols: list[str]) -> dict[str, Any]:
    """Verilen yarı tanımlayıcı sütunlar için gerçek k-Anonimlik değerini hesaplar."""
    valid_cols = [c for c in quasi_cols if c in df.columns]
    if df.empty or not valid_cols:
        return {
            "k_value": len(df) if not df.empty else 0,
            "equivalence_classes": 1 if not df.empty else 0,
            "unique_records": 0,
            "unique_ratio": 0.0,
        }

    group_sizes = df.fillna("<BOS>").astype(str).groupby(valid_cols, dropna=False).size()
    k_val = int(group_sizes.min())
    unique_cnt = int((group_sizes == 1).sum())
    return {
        "k_value": k_val,
        "equivalence_classes": int(len(group_sizes)),
        "unique_records": unique_cnt,
        "unique_ratio": round(unique_cnt / max(1, len(df)), 3),
    }


def anonymize_dataframe(
    df: pd.DataFrame,
    column_actions: dict[str, str],
    column_types: dict[str, str] | None = None,
    mask_style: str = "Geri Çözülebilir ([PERSON_1])",
    target_k: int = 3,
    suppress_below_k: bool = True,
    detect_fn: Callable[[str], list[dict[str, Any]]] | None = None,
    shared_state: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, dict[str, str], dict[str, Any]]:
    """DataFrame'i sütun bazlı maskeleme, genelleştirme ve k-Anonimlik bastırmasıyla anonimleştirir."""
    out = df.copy()
    col_types = column_types or {}
    state = shared_state if shared_state is not None else {}

    quasi_cols = [c for c, act in column_actions.items() if act == "Genelleştir" and c in out.columns]
    k_before = compute_k_anonymity(out, quasi_cols)

    # 1. Direkt tanımlayıcı sütunları maskele veya sil
    for col, action in column_actions.items():
        if col not in out.columns:
            continue
        if action == "Sil":
            out = out.drop(columns=[col])
        elif action == "Maskele":
            pii_lbl = col_types.get(col, "CUSTOM")
            if pii_lbl in ("-", "", None):
                pii_lbl = "CUSTOM"
            new_vals = []
            for val in out[col]:
                if pd.isna(val) or not str(val).strip():
                    new_vals.append(val)
                    continue
                txt = str(val)
                if detect_fn is not None and pii_lbl == "CUSTOM":
                    ents = detect_fn(txt)
                    if not ents:
                        ents = [{"value": txt, "label": pii_lbl, "start": 0, "end": len(txt)}]
                else:
                    ents = [{"value": txt, "label": pii_lbl, "start": 0, "end": len(txt)}]
                masked_val, _ = mask_text(txt, ents, style=mask_style, shared_state=state)
                new_vals.append(masked_val)
            out[col] = new_vals
        elif action == "Genelleştir":
            q_type = col_types.get(col)
            out[col] = [generalize_value(v, quasi_type=q_type) for v in out[col]]

    # 2. Hedef k-Anonimlik sağlanmıyorsa küçük eşdeğerlik sınıflarını bastır (suppression)
    suppressed_rows = 0
    if suppress_below_k and quasi_cols and target_k > 1 and not out.empty:
        keys = out[quasi_cols].fillna("<BOS>").astype(str).agg("||".join, axis=1)
        counts = keys.map(keys.value_counts())
        rare_mask = counts < target_k
        suppressed_rows = int(rare_mask.sum())
        if suppressed_rows > 0:
            for qc in quasi_cols:
                out.loc[rare_mask, qc] = "*"

    k_after = compute_k_anonymity(out, quasi_cols)
    report = {
        "rows": int(len(out)),
        "quasi_identifiers": quasi_cols,
        "target_k": int(target_k),
        "k_before": k_before,
        "k_after": k_after,
        "suppressed_rows": suppressed_rows,
        "k_satisfied": bool(k_after["k_value"] >= target_k) if quasi_cols else True,
    }
    return out, dict(state.get("key_map", {})), report
