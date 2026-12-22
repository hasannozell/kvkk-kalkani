"""Resmî TÜBİTAK 2209-A Sonuç Raporu Formatında PDF Üreteci (PyMuPDF).

Referans alınan 2209-A formunun birebir görsel şablonunu (TÜBİTAK logosu,
Arial 9 pt siyah gövde metni, üstte mavi şeritli başlık, sağ altta yalın
sayfa numarası, ince siyah çerçeveli form kutuları ve gri başlıklı resmî
tablolar) kullanarak evaluation_results.json verileri ve canlı arayüz
ekran görüntüleriyle A4 PDF raporu üretir.
"""

from __future__ import annotations

import json
import os
import re
from typing import List, Optional, Sequence, Tuple

import pymupdf as fitz
from PIL import Image

OUTPUT_PDF = "TUBITAK_2209A_Sonuc_Raporu_Hasan_Ozel.pdf"
ASSETS_DIR = "report_assets"
TUBITAK_LOGO = os.path.join(ASSETS_DIR, "tubitak_logo_0.png")

# A4 sayfa ve kenar boşlukları (resmî Word 2209-A şablonu ile uyumlu)
PAGE_W = 595.28
PAGE_H = 841.89
MARGIN_L = 54.0
MARGIN_R = 54.0
MARGIN_T = 66.0   # Üstte resmî başlık + mavi şerit için alan
MARGIN_B = 50.0
CONTENT_W = PAGE_W - MARGIN_L - MARGIN_R  # 487.28 pt

# Resmî TÜBİTAK 2209-A renk paleti (sade, kurumsal Word formu)
C_BLACK = (0.0, 0.0, 0.0)
C_TEXT = (0.08, 0.08, 0.08)
C_HEADER_TXT = (0.12, 0.18, 0.28)
C_HEADER_BAR = (0.48, 0.63, 0.83)       # Resmî açık çelik mavisi üst çizgi
C_HEADER_BAR_EDGE = (0.32, 0.48, 0.72)
C_RED_NOTE = (0.78, 0.06, 0.06)         # Kapak kırmızı açıklama notu
C_GRAY_HDR = (0.85, 0.85, 0.85)         # Resmî gri tablo başlığı (#D9D9D9)
C_GRAY_SUB = (0.95, 0.95, 0.95)         # Hafif vurgu satırı (#F2F2F2)
C_BORDER = (0.15, 0.15, 0.15)           # İnce siyah form çerçevesi
C_BORDER_LIGHT = (0.72, 0.72, 0.72)
C_WHITE = (1.0, 1.0, 1.0)
C_CAPTION = (0.18, 0.18, 0.18)


def _find_font(*candidates: str) -> str:
    for path in candidates:
        if os.path.exists(path):
            return path
    raise FileNotFoundError(f"Türkçe TrueType font bulunamadı: {candidates}")


class OfficialTubitakPDF:
    """Resmî TÜBİTAK 2209-A form yapısını birebir uygulayan PyMuPDF belge üreteci."""

    def __init__(self) -> None:
        self.doc = fitz.open()
        self.f_reg = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            )
        )
        self.f_bold = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\arialbd.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            )
        )
        self.f_ital = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\ariali.ttf",
                r"C:\Windows\Fonts\arial.ttf",
            )
        )
        self.f_mono = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\cour.ttf",
                r"C:\Windows\Fonts\consola.ttf",
                r"C:\Windows\Fonts\arial.ttf",
            )
        )
        self.page: fitz.Page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y: float = MARGIN_T

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = MARGIN_T

    def remaining(self) -> float:
        return (PAGE_H - MARGIN_B) - self.y

    def ensure_space(self, needed: float) -> None:
        if self.remaining() < needed and self.y > MARGIN_T + 2:
            self.new_page()

    # -------------------- METİN SARMA VE ÇİZİM --------------------

    def _font_for(self, style: str) -> fitz.Font:
        if style == "bold":
            return self.f_bold
        if style == "italic":
            return self.f_ital
        if style == "code":
            return self.f_mono
        return self.f_reg

    @staticmethod
    def _parse_rich(text: str) -> List[Tuple[str, str]]:
        pattern = re.compile(r"(\*\*[^*\s][^*]*?\*\*|\*[^*\s][^*]*?\*)")
        tokens: List[Tuple[str, str]] = []
        pos = 0
        for m in pattern.finditer(text):
            if m.start() > pos:
                tokens.append((text[pos : m.start()], "regular"))
            raw = m.group(0)
            if raw.startswith("**") and raw.endswith("**"):
                tokens.append((raw[2:-2], "bold"))
            elif raw.startswith("*") and raw.endswith("*"):
                tokens.append((raw[1:-1], "italic"))
            pos = m.end()
        if pos < len(text):
            tokens.append((text[pos:], "regular"))
        return tokens

    def _wrap_lines(
        self,
        text: str,
        max_width: float,
        fontsize: float,
        base_style: str = "regular",
    ) -> List[List[Tuple[str, str, float]]]:
        raw_segments = [(text, base_style)] if base_style != "regular" else self._parse_rich(text)
        paragraphs: List[List[Tuple[str, str]]] = [[]]
        for seg_txt, seg_style in raw_segments:
            parts = seg_txt.split("\n")
            for idx, part in enumerate(parts):
                if idx > 0:
                    paragraphs.append([])
                if part:
                    paragraphs[-1].append((part, seg_style))

        all_lines: List[List[Tuple[str, str, float]]] = []
        for para in paragraphs:
            if not para:
                all_lines.append([])
                continue
            clusters: List[List[Tuple[str, str, float]]] = []
            cur_cluster: List[Tuple[str, str, float]] = []
            for seg_txt, seg_style in para:
                fnt = self._font_for(seg_style)
                fs = fontsize - 0.5 if seg_style == "code" else fontsize
                for chunk in re.findall(r"\S+|\s+", seg_txt):
                    w = fnt.text_length(chunk, fontsize=fs)
                    if chunk.isspace():
                        if cur_cluster:
                            clusters.append(cur_cluster)
                            cur_cluster = []
                        clusters.append([(chunk, seg_style, w)])
                    else:
                        cur_cluster.append((chunk, seg_style, w))
            if cur_cluster:
                clusters.append(cur_cluster)

            cur_line: List[Tuple[str, str, float]] = []
            cur_w = 0.0
            for cluster in clusters:
                is_space = len(cluster) == 1 and cluster[0][0].isspace()
                if is_space and not cur_line:
                    continue
                cw = sum(item[2] for item in cluster)

                if not is_space and cw > max_width:
                    if cur_line:
                        while cur_line and cur_line[-1][0].isspace():
                            cur_line.pop()
                        all_lines.append(cur_line)
                        cur_line = []
                        cur_w = 0.0
                    for chunk, st, _ in cluster:
                        fnt = self._font_for(st)
                        fs = fontsize - 0.5 if st == "code" else fontsize
                        buf = ""
                        for ch in chunk:
                            if fnt.text_length(buf + ch, fontsize=fs) > max_width and buf:
                                bw = fnt.text_length(buf, fontsize=fs)
                                all_lines.append([(buf, st, bw)])
                                buf = ch
                            else:
                                buf += ch
                        if buf:
                            bw = fnt.text_length(buf, fontsize=fs)
                            if cur_line and cur_w + bw > max_width:
                                all_lines.append(cur_line)
                                cur_line = [(buf, st, bw)]
                                cur_w = bw
                            else:
                                cur_line.append((buf, st, bw))
                                cur_w += bw
                    continue

                if cur_line and cur_w + cw > max_width + 0.1:
                    while cur_line and cur_line[-1][0].isspace():
                        cur_line.pop()
                    all_lines.append(cur_line)
                    if is_space:
                        cur_line = []
                        cur_w = 0.0
                    else:
                        cur_line = list(cluster)
                        cur_w = cw
                else:
                    cur_line.extend(cluster)
                    cur_w += cw

            while cur_line and cur_line[-1][0].isspace():
                cur_line.pop()
            if cur_line:
                all_lines.append(cur_line)
        return all_lines

    def _draw_lines(
        self,
        lines: List[List[Tuple[str, str, float]]],
        x: float,
        y_top: float,
        max_width: float,
        fontsize: float,
        line_height: float,
        color: Tuple[float, float, float] = C_TEXT,
        align: str = "left",
        justify_last: bool = False,
    ) -> float:
        tw = fitz.TextWriter(self.page.rect)
        cur_y = y_top
        total = len(lines)
        for idx, line in enumerate(lines):
            if not line:
                cur_y += line_height * 0.5
                continue
            line_w = sum(item[2] for item in line)
            baseline = cur_y + fontsize * 0.88

            extra_space = 0.0
            space_indices = [i for i, item in enumerate(line) if item[0].isspace()]
            can_justify = (idx < total - 1) or justify_last
            if (
                align == "justify"
                and can_justify
                and space_indices
                and line_w > max_width * 0.62
                and line_w < max_width
            ):
                extra_space = min((max_width - line_w) / len(space_indices), 4.0)

            if align == "center":
                cx = x + max(0.0, (max_width - line_w) / 2.0)
            elif align == "right":
                cx = x + max(0.0, max_width - line_w)
            else:
                cx = x

            for txt, st, w in line:
                fnt = self._font_for(st)
                fs = fontsize - 0.5 if st == "code" else fontsize
                if not txt.isspace():
                    tw.append((cx, baseline), txt, font=fnt, fontsize=fs)
                cx += w + (extra_space if txt.isspace() else 0.0)

            cur_y += line_height

        tw.write_text(self.page, color=color)
        return cur_y - y_top

    # -------------------- RESMÎ 2209-A BİLEŞENLERİ --------------------

    def add_cover_page(self) -> None:
        """Referans PDF'deki Sayfa 1'in birebir TÜBİTAK 2209-A kapak sayfası."""
        if os.path.exists(TUBITAK_LOGO):
            with Image.open(TUBITAK_LOGO) as im:
                lw, lh = im.size
            target_h = 112.0
            target_w = target_h * (lw / lh)
            lx = (PAGE_W - target_w) / 2.0
            self.page.insert_image(fitz.Rect(lx, 108.0, lx + target_w, 108.0 + target_h), filename=TUBITAK_LOGO)

        cy = 415.0
        t1 = self._wrap_lines(
            "TÜBİTAK 2209-A ÜNİVERSİTE ÖĞRENCİLERİ ARAŞTIRMA\nPROJELERİ DESTEKLEME PROGRAMI",
            CONTENT_W,
            12.2,
            base_style="bold",
        )
        cy += self._draw_lines(t1, MARGIN_L, cy, CONTENT_W, 12.2, 16.5, color=C_BLACK, align="center")
        cy += 16.0

        note = self._wrap_lines(
            "Sonuç raporunun Arial 9 yazı tipinde, her bir konu başlığı altında verilen açıklamalar göz önünde "
            "bulundurularak hazırlanması beklenir. Değerlendirme projenin bilimsel niteliği, yöntemi, elde "
            "edilen deneysel bulgular, hata analizi, proje yönetimi ve yaygın etkisi başlıkları üzerinden yapılacaktır.",
            CONTENT_W - 44.0,
            8.4,
            base_style="bold",
        )
        cy += self._draw_lines(note, MARGIN_L + 22.0, cy, CONTENT_W - 44.0, 8.4, 11.4, color=C_RED_NOTE, align="center")
        cy += 18.0

        t2 = self._wrap_lines("SONUÇ RAPORU FORMU", CONTENT_W, 12.2, base_style="bold")
        self._draw_lines(t2, MARGIN_L, cy, CONTENT_W, 12.2, 16.0, color=C_BLACK, align="center")

        # Alt kısım: dönem ve ders bilgisi
        b1 = self._wrap_lines(
            "2026 Yılı\nDoğal Dil İşleme Dersi — Dönem Projesi\nAfyon Kocatepe Üniversitesi, Bilgisayar Mühendisliği Bölümü",
            CONTENT_W,
            10.2,
            base_style="regular",
        )
        self._draw_lines(b1, MARGIN_L, PAGE_H - 135.0, CONTENT_W, 10.2, 15.0, color=C_BLACK, align="center")
        self.new_page()

    def add_section_heading(self, title: str, level: int = 1, page_break_before: bool = False) -> None:
        if page_break_before and self.y > MARGIN_T + 4:
            self.new_page()
        fs = 9.5 if level == 1 else 9.0
        lh = 13.0
        lines = self._wrap_lines(title, CONTENT_W, fs, base_style="bold")
        self.ensure_space(len(lines) * lh + 52.0)
        if self.y > MARGIN_T + 2:
            self.y += 9.0 if level == 1 else 6.0
        self._draw_lines(lines, MARGIN_L, self.y, CONTENT_W, fs, lh, color=C_BLACK, align="left")
        self.y += len(lines) * lh + 4.0

    def add_helper_note(self, text: str) -> None:
        """TÜBİTAK formunda başlıkların altında yer alan kısa rehber cümlesi."""
        lines = self._wrap_lines(text, CONTENT_W, 8.5, base_style="regular")
        h = len(lines) * 11.2
        self.ensure_space(h + 24.0)
        self._draw_lines(lines, MARGIN_L, self.y, CONTENT_W, 8.5, 11.2, color=C_TEXT, align="justify")
        self.y += h + 5.5

    def add_form_box(
        self,
        blocks: Sequence[Tuple[str, str]],
        bottom_bar: Optional[str] = None,
    ) -> None:
        """Resmî 2209-A ince siyah çerçeveli çok-sayfalı form kutusu.

        blocks: liste elemanları (tip, metin) şeklindedir:
          - ("p", "paragraf metni")
          - ("h", "alt başlık")
          - ("b", "madde metni")
          - ("n", "1. numaralı madde")
          - ("code", "tek boşluklu örnek blok")
        Sayfa sınırında kutu çerçevesi temiz biçimde kapanır ve sonraki sayfada devam eder.
        """
        pad_x = 8.0
        pad_y = 7.0
        inner_w = CONTENT_W - 2 * pad_x
        fs = 9.0
        lh = 11.8

        # Tüm blokları (satırlar, tip, ekstra_boşluk, hizalama) birimine çevir
        rendered_units: List[Tuple[str, List[List[Tuple[str, str, float]]], float, str, Optional[str]]] = []
        for btype, txt in blocks:
            if btype == "h":
                lines = self._wrap_lines(txt, inner_w, 9.0, base_style="bold")
                rendered_units.append(("h", lines, 3.0, "left", None))
            elif btype == "b":
                lines = self._wrap_lines(txt, inner_w - 14.0, fs)
                rendered_units.append(("b", lines, 2.5, "justify", "•"))
            elif btype == "n":
                m = re.match(r"^(\d+\.)\s+(.*)$", txt, re.S)
                marker = m.group(1) if m else "•"
                body = m.group(2) if m else txt
                lines = self._wrap_lines(body, inner_w - 18.0, fs)
                rendered_units.append(("n", lines, 2.5, "justify", marker))
            elif btype == "code":
                lines = self._wrap_lines(txt, inner_w - 10.0, 8.1, base_style="code")
                rendered_units.append(("code", lines, 4.0, "left", None))
            else:
                lines = self._wrap_lines(txt, inner_w, fs)
                rendered_units.append(("p", lines, 4.8, "justify", None))

        # En az ilk 3 satır mevcut sayfaya sığsın
        self.ensure_space(56.0)
        box_top = self.y
        cur_y = self.y + pad_y

        def _close_and_break() -> None:
            nonlocal box_top, cur_y
            box_bottom = cur_y + pad_y - 2.0
            self.page.draw_rect(
                fitz.Rect(MARGIN_L, box_top, MARGIN_L + CONTENT_W, box_bottom),
                color=C_BORDER,
                width=0.7,
            )
            self.new_page()
            box_top = self.y
            cur_y = self.y + pad_y

        for u_idx, (utype, lines, gap, align, marker) in enumerate(rendered_units):
            u_lh = 10.6 if utype == "code" else lh
            u_fs = 8.1 if utype == "code" else fs
            if utype == "h":
                if (PAGE_H - MARGIN_B - pad_y) - cur_y < len(lines) * u_lh + 28.0:
                    _close_and_break()
                if cur_y > box_top + pad_y + 1.0:
                    cur_y += 3.5

            if utype == "code":
                code_h = len(lines) * u_lh + 8.0
                if (PAGE_H - MARGIN_B - pad_y) - cur_y < code_h:
                    _close_and_break()
                self.page.draw_rect(
                    fitz.Rect(MARGIN_L + pad_x, cur_y, MARGIN_L + CONTENT_W - pad_x, cur_y + code_h),
                    color=C_BORDER_LIGHT,
                    fill=C_GRAY_SUB,
                    width=0.5,
                )
                self._draw_lines(lines, MARGIN_L + pad_x + 5.0, cur_y + 4.0, inner_w - 10.0, u_fs, u_lh, align="left")
                cur_y += code_h + gap
                continue

            indent = 14.0 if utype == "b" else (18.0 if utype == "n" else 0.0)
            avail_w = inner_w - indent

            li = 0
            first_chunk = True
            while li < len(lines):
                space_left = (PAGE_H - MARGIN_B - pad_y) - cur_y
                max_fit = int(space_left // u_lh)
                if max_fit < 1 or (first_chunk and max_fit < 2 and len(lines) >= 2):
                    _close_and_break()
                    space_left = (PAGE_H - MARGIN_B - pad_y) - cur_y
                    max_fit = max(1, int(space_left // u_lh))

                chunk = lines[li : li + max_fit]
                if len(lines) - (li + len(chunk)) == 1 and len(chunk) > 2:
                    chunk = chunk[:-1]
                is_last = (li + len(chunk)) >= len(lines)

                if first_chunk and marker:
                    tw = fitz.TextWriter(self.page.rect)
                    tw.append((MARGIN_L + pad_x + 2.0, cur_y + u_fs * 0.88), marker, font=self.f_bold, fontsize=u_fs)
                    tw.write_text(self.page, color=C_TEXT)

                drawn = self._draw_lines(
                    chunk,
                    MARGIN_L + pad_x + indent,
                    cur_y,
                    avail_w,
                    u_fs,
                    u_lh,
                    color=C_TEXT,
                    align=align,
                    justify_last=(not is_last and align == "justify"),
                )
                cur_y += drawn
                li += len(chunk)
                first_chunk = False
                if li < len(lines):
                    _close_and_break()

            if u_idx < len(rendered_units) - 1:
                cur_y += gap

        box_bottom = cur_y + pad_y
        self.page.draw_rect(
            fitz.Rect(MARGIN_L, box_top, MARGIN_L + CONTENT_W, box_bottom),
            color=C_BORDER,
            width=0.7,
        )
        self.y = box_bottom

        # Özet kutusu altındaki Anahtar Kelimeler bitişik satırı
        if bottom_bar:
            blines = self._wrap_lines(bottom_bar, inner_w, 8.8)
            bh = len(blines) * 11.6 + 2 * 5.0
            if self.remaining() < bh:
                self.new_page()
            self.page.draw_rect(
                fitz.Rect(MARGIN_L, self.y, MARGIN_L + CONTENT_W, self.y + bh),
                color=C_BORDER,
                width=0.7,
            )
            self._draw_lines(blines, MARGIN_L + pad_x, self.y + 5.0, inner_w, 8.8, 11.6, align="left")
            self.y += bh

        self.y += 8.0

    def add_keyval_table(self, rows: Sequence[str]) -> None:
        """A. GENEL BİLGİLER için tek sütunlu resmî 2209-A kutu tablosu."""
        pad_x = 7.0
        pad_y = 4.5
        fs = 9.0
        lh = 11.8
        for txt in rows:
            lines = self._wrap_lines(txt, CONTENT_W - 2 * pad_x, fs)
            rh = len(lines) * lh + 2 * pad_y
            self.ensure_space(rh)
            self.page.draw_rect(
                fitz.Rect(MARGIN_L, self.y, MARGIN_L + CONTENT_W, self.y + rh),
                color=C_BORDER,
                width=0.7,
            )
            self._draw_lines(lines, MARGIN_L + pad_x, self.y + pad_y, CONTENT_W - 2 * pad_x, fs, lh, align="left")
            self.y += rh
        self.y += 10.0

    def add_official_table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        col_widths: Sequence[float],
        col_aligns: Optional[Sequence[str]] = None,
        table_title: Optional[str] = None,
        caption: Optional[str] = None,
        footnotes: Optional[Sequence[str]] = None,
        highlight_rows: Optional[set[int]] = None,
        fontsize: float = 8.0,
        line_height: float = 10.6,
    ) -> None:
        """Gri başlıklı (#D9D9D9), ince siyah çerçeveli resmî TÜBİTAK tablosu."""
        scale = CONTENT_W / sum(col_widths)
        widths = [w * scale for w in col_widths]
        aligns = list(col_aligns) if col_aligns else ["left"] * len(headers)
        highlight_rows = highlight_rows or set()
        pad_x = 4.5
        pad_y = 4.0

        if table_title:
            tlines = self._wrap_lines(table_title, CONTENT_W, 9.0, base_style="bold")
            self.ensure_space(len(tlines) * 12.0 + 48.0)
            self._draw_lines(tlines, MARGIN_L, self.y, CONTENT_W, 9.0, 12.0, color=C_BLACK, align="center")
            self.y += len(tlines) * 12.0 + 4.0

        hdr_wrapped = [
            self._wrap_lines(h, widths[i] - 2 * pad_x, fontsize, base_style="bold")
            for i, h in enumerate(headers)
        ]
        hdr_h = max(len(x) for x in hdr_wrapped) * line_height + 2 * pad_y

        def _draw_hdr() -> None:
            cx = MARGIN_L
            for i, wrapped in enumerate(hdr_wrapped):
                r = fitz.Rect(cx, self.y, cx + widths[i], self.y + hdr_h)
                self.page.draw_rect(r, color=C_BORDER, fill=C_GRAY_HDR, width=0.65)
                vy = self.y + (hdr_h - len(wrapped) * line_height) / 2.0
                self._draw_lines(wrapped, cx + pad_x, vy, widths[i] - 2 * pad_x, fontsize, line_height, color=C_BLACK, align=aligns[i])
                cx += widths[i]
            self.y += hdr_h

        first_h = 22.0
        if rows:
            fw = [self._wrap_lines(str(rows[0][i]), widths[i] - 2 * pad_x, fontsize) for i in range(len(headers))]
            first_h = max(1, max(len(x) for x in fw)) * line_height + 2 * pad_y
        self.ensure_space(hdr_h + first_h + 6.0)
        _draw_hdr()

        for r_idx, row in enumerate(rows):
            wrapped_cells = [
                self._wrap_lines(str(row[i]), widths[i] - 2 * pad_x, fontsize)
                for i in range(len(headers))
            ]
            row_h = max(1, max(len(x) for x in wrapped_cells)) * line_height + 2 * pad_y

            if self.remaining() < row_h + 2.0:
                self.new_page()
                _draw_hdr()

            bg = C_GRAY_SUB if r_idx in highlight_rows else C_WHITE
            cx = MARGIN_L
            for i, wrapped in enumerate(wrapped_cells):
                r = fitz.Rect(cx, self.y, cx + widths[i], self.y + row_h)
                self.page.draw_rect(r, color=C_BORDER, fill=bg, width=0.6)
                self._draw_lines(wrapped, cx + pad_x, self.y + pad_y, widths[i] - 2 * pad_x, fontsize, line_height, color=C_TEXT, align=aligns[i])
                cx += widths[i]
            self.y += row_h

        self.y += 3.5
        if caption:
            clines = self._wrap_lines(caption, CONTENT_W, 8.2)
            ch = len(clines) * 11.0
            self.ensure_space(ch + 2.0)
            self._draw_lines(clines, MARGIN_L, self.y, CONTENT_W, 8.2, 11.0, color=C_CAPTION, align="center")
            self.y += ch + 5.0
        if footnotes:
            for fn in footnotes:
                flines = self._wrap_lines(fn, CONTENT_W, 7.6)
                fh = len(flines) * 10.0
                self.ensure_space(fh + 1.0)
                self._draw_lines(flines, MARGIN_L, self.y, CONTENT_W, 7.6, 10.0, color=C_TEXT, align="left")
                self.y += fh + 1.2
            self.y += 4.0
        if not caption and not footnotes:
            self.y += 4.5

    def add_paragraph(self, text: str, fontsize: float = 9.0, line_height: float = 11.8, space_after: float = 5.0) -> None:
        lines = self._wrap_lines(text, CONTENT_W, fontsize)
        idx = 0
        while idx < len(lines):
            max_fit = int(self.remaining() // line_height)
            if max_fit < 2:
                self.new_page()
                max_fit = int(self.remaining() // line_height)
            chunk = lines[idx : idx + max_fit]
            if len(lines) - (idx + len(chunk)) == 1 and len(chunk) > 2:
                chunk = chunk[:-1]
            is_last = (idx + len(chunk)) >= len(lines)
            drawn = self._draw_lines(
                chunk,
                MARGIN_L,
                self.y,
                CONTENT_W,
                fontsize,
                line_height,
                color=C_TEXT,
                align="justify",
                justify_last=(not is_last),
            )
            self.y += drawn
            idx += len(chunk)
            if idx < len(lines):
                self.new_page()
        self.y += space_after

    def add_figure(self, img_path: str, caption: str, max_height: float = 230.0, width_ratio: float = 0.98) -> None:
        if not os.path.exists(img_path):
            return
        with Image.open(img_path) as im:
            pw, ph = im.size
        target_w = CONTENT_W * width_ratio
        target_h = target_w * (ph / pw)
        if target_h > max_height:
            target_h = max_height
            target_w = target_h * (pw / ph)

        cap_lines = self._wrap_lines(caption, CONTENT_W - 8.0, 8.2)
        cap_h = len(cap_lines) * 11.0
        total_h = target_h + 6.0 + cap_h + 7.0
        self.ensure_space(total_h)

        ix = MARGIN_L + (CONTENT_W - target_w) / 2.0
        rect = fitz.Rect(ix, self.y, ix + target_w, self.y + target_h)
        self.page.draw_rect(
            fitz.Rect(ix - 1.5, self.y - 1.5, ix + target_w + 1.5, self.y + target_h + 1.5),
            color=C_BORDER,
            fill=C_WHITE,
            width=0.6,
        )
        self.page.insert_image(rect, filename=img_path, keep_proportion=True)
        self.y += target_h + 5.5
        self._draw_lines(cap_lines, MARGIN_L + 4.0, self.y, CONTENT_W - 8.0, 8.2, 11.0, color=C_CAPTION, align="center")
        self.y += cap_h + 8.0

    def add_references(self, refs: Sequence[str]) -> None:
        fs = 8.6
        lh = 11.4
        indent = 20.0
        for idx, ref in enumerate(refs, start=1):
            lines = self._wrap_lines(ref, CONTENT_W - indent, fs)
            self.ensure_space(min(len(lines) * lh + 3.0, 36.0))
            tw = fitz.TextWriter(self.page.rect)
            tw.append((MARGIN_L, self.y + fs * 0.88), f"{idx}.", font=self.f_reg, fontsize=fs)
            tw.write_text(self.page, color=C_TEXT)
            drawn = self._draw_lines(lines, MARGIN_L + indent, self.y, CONTENT_W - indent, fs, lh, color=C_TEXT, align="justify")
            self.y += drawn + 3.0

    def finalize_and_save(self, out_path: str) -> int:
        total = len(self.doc)
        for idx, page in enumerate(self.doc):
            pnum = idx + 1
            if pnum == 1:
                continue

            # Resmî TÜBİTAK üst başlığı + çelik mavisi şerit (Sayfa 2+)
            l1 = "2209-A ÜNİVERSİTE ÖĞRENCİLERİ ARAŞTIRMA PROJELERİ DESTEKLEME PROGRAMI"
            l2 = "SONUÇ RAPORU FORMU"
            tw = fitz.TextWriter(page.rect)
            w1 = self.f_bold.text_length(l1, fontsize=9.2)
            w2 = self.f_bold.text_length(l2, fontsize=9.2)
            tw.append(((PAGE_W - w1) / 2.0, 31.0), l1, font=self.f_bold, fontsize=9.2)
            tw.append(((PAGE_W - w2) / 2.0, 42.5), l2, font=self.f_bold, fontsize=9.2)
            tw.write_text(page, color=C_HEADER_TXT)

            # Resmî açık mavi yatay şerit
            bar_rect = fitz.Rect(MARGIN_L, 48.0, PAGE_W - MARGIN_R, 51.0)
            page.draw_rect(bar_rect, color=C_HEADER_BAR_EDGE, fill=C_HEADER_BAR, width=0.4)

            # Sağ altta yalın sayfa numarası (referans PDF ile birebir)
            p_str = str(pnum)
            pw = self.f_reg.text_length(p_str, fontsize=9.0)
            tw_p = fitz.TextWriter(page.rect)
            tw_p.append((PAGE_W - 28.0 - pw, PAGE_H - 26.0), p_str, font=self.f_reg, fontsize=9.0)
            tw_p.write_text(page, color=C_TEXT)

        self.doc.save(out_path, garbage=4, deflate=True)
        self.doc.close()
        return total


def _load_eval() -> dict:
    with open("evaluation_results.json", "r", encoding="utf-8") as f:
        return json.load(f)


def _mrow(data: dict, ds_name: str, method: str, label: str = "GENEL") -> dict:
    rows = data["datasets"][ds_name]["metrics"]
    return [r for r in rows if r["Yöntem"] == method and r["Etiket"] == label][0]


def _f3(val: float) -> str:
    return f"{val:.3f}"


def generate_pdf() -> None:
    data = _load_eval()
    pdf = OfficialTubitakPDF()

    # ==================== SAYFA 1: RESMÎ KAPAK ====================
    pdf.add_cover_page()

    # ==================== SAYFA 2: A. GENEL BİLGİLER & ÖZET ====================
    pdf.add_section_heading("A. GENEL BİLGİLER")
    pdf.add_keyval_table(
        [
            "**Proje Yürütücüsünün Adı Soyadı:** Hasan ÖZEL (Öğrenci No: 232923039)",
            "**Projenin Başlığı:** Paylaşım Öncesi Kişisel Verilerin Hibrit Doğal Dil İşleme Yöntemleriyle Tespiti ve Çoklu Ortam Anonimleştirme Platformu (KVKK Kalkanı)",
            "**Danışmanın / Ders Öğretim Üyesinin Adı Soyadı:** Dr. Öğr. Üyesi Özkan ASLAN",
            "**Araştırmanın Yürütüldüğü Kurum/Kuruluş:** Afyon Kocatepe Üniversitesi, Mühendislik Fakültesi, Bilgisayar Mühendisliği Bölümü",
            "**GitHub Deposu ve Canlı Uygulama:** https://github.com/hasanozell/kvkk-kalkani  |  https://kvkk-kalkani.streamlit.app/",
        ]
    )

    pdf.add_section_heading("ÖZET")
    pdf.add_helper_note(
        "Sonuç raporu özetinin (1) bilimsel nitelik; (2) veri ve yöntem; (3) elde edilen deneysel bulgular ve "
        "(4) yaygın etki hakkında bilgileri kapsaması beklenir."
    )
    pdf.add_form_box(
        blocks=[
            ("h", "Özet"),
            (
                "p",
                "Günümüzde kurumların yürüttüğü yazışmalar, sözleşmeler, hasta epikrizleri, fatura kayıtları, müşteri tabloları ve çağrı merkezi ses kayıtları sıkça kurum içi veya dışı paydaşlarla paylaşılmakta; ayrıca özetleme ve analiz amacıyla bulut tabanlı büyük dil modellerine (LLM) aktarılmaktadır. Bu belgelerde bulunan ad-soyad, telefon numarası, e-posta adresi, T.C. Kimlik Numarası (TCKN), IBAN, kredi kartı veya özel nitelikli sağlık verilerinin paylaşım öncesinde maskelenmemesi, 6698 sayılı Kişisel Verilerin Korunması Kanunu (KVKK) kapsamında ciddi hukuki ve teknik riskler doğurmaktadır.",
            ),
            (
                "p",
                "Bu çalışmanın amacı, paylaşım öncesi kişisel bilgi maskeleme problemini hem Türkçe hem İngilizce metinlerde ele almak, kural tabanlı düzenli ifadeler (Regex) ile hazır ve ince ayarlı varlık ismi tanıma (NER) modellerini nesnel ölçütlerle karşılaştırmak ve bu bulgulara dayanan çalışan bir anonimleştirme platformu (KVKK Kalkanı) geliştirmektir. Değerlendirme sürecinde açık erişimli İngilizce AI4Privacy veri kümesi (100 metin, bitişik kişi span birleştirmesi ile) ile birlikte üç farklı Türkçe veri kümesi kullanılmıştır: 100 metinlik sentetik KVKK seti, 25 metinlik zorlayıcı uç durum (edge-case) seti ve 6 negatif örnek içeren 60 metinlik 8 kategorili gerçekçi kurumsal kıyaslama seti.",
            ),
            (
                "p",
                "Deneylerde Regex, Türkçe BERT NER, BERT + Regex, Zero-Shot GLiNER, Türkçe KVKK Fine-Tuned GLiNER ve Hibrit (Regex + GLiNER) yöntemleri esnek (overlap) ve katı (exact span) Precision, Recall, F1 skorları ile kaçırılan bilgi (FN) ve gereksiz maskeleme (FP) sayıları üzerinden ölçülmüştür. Sonuçlar, tek başına Regex yönteminin kişi adı ve serbest metin adreslerini kaçırdığını (AI4Privacy F1=0,429; Türkçe Gerçekçi F1=0,777), Türkçe BERT modelinin adresleri parçalayarak 76 yanlış pozitif ürettiğini ve İngilizce veride F1=0,381 düzeyinde kaldığını, Zero-Shot GLiNER modelinin ise Türk TCKN ve IBAN biçimlerini tanıyamadığını (ID ve IBAN F1=0,000) göstermiştir. Buna karşılık matematiksel doğrulamalarla desteklenen Hibrit yaklaşım Türkçe Gerçekçi sette 1,000 esnek / 0,969 katı F1 (0 FP, 0 FN), İngilizce AI4Privacy setinde ise 0,910 esnek / 0,781 katı F1 elde etmiştir. Ayrıca uzun belgelerde uygulanan örtüşmeli parçalama (chunking) yöntemi F1 skorunu 0,500'den 0,923'e yükseltmiş, 240 ayrık Türkçe belgeyle yapılan GLiNER ince ayarı ise tekil nöral modelin katı F1 skorunu 0,804'ten 0,925'e çıkarmıştır.",
            ),
            (
                "p",
                "Çalışma sonunda metin, Word (.docx), PDF, görsel (OCR, yüz ve QR bulanıklaştırma), ses (.wav) ve tablo (.xlsx/.csv k-Anonimlik) dosyalarını işleyebilen canlı web uygulaması (https://kvkk-kalkani.streamlit.app/), FastAPI REST servisi, Chrome eklentisi, komut satırı araçları ve 32 otomatik birim testinden oluşan açık kaynaklı yazılım paketi geliştirilerek GitHub üzerinde paylaşılmıştır.",
            ),
        ],
        bottom_bar="**Anahtar Kelimeler:** Kişisel Veri Maskeleme, KVKK 6698, Varlık İsmi Tanıma (NER), GLiNER, Düzenli İfadeler, Hibrit Doğal Dil İşleme, k-Anonimlik",
    )

    # ==================== 1. PROJENİN BİLİMSEL NİTELİĞİ ====================
    pdf.add_section_heading("1. PROJENİN BİLİMSEL NİTELİĞİ", page_break_before=True)
    pdf.add_section_heading("1.1. Konunun Önemi, Kapsamı ve Bilimsel Niteliği", level=2)
    pdf.add_helper_note(
        "Ele alınan konunun kapsamı, sınırları ve önemi; literatürdeki hangi soruna nasıl bir çözüm getirildiği, "
        "araştırma soruları ve ulusal strateji belgeleriyle ilişkisi ilgili literatüre atıfla açıklanır."
    )
    pdf.add_form_box(
        blocks=[
            (
                "p",
                "6698 sayılı Kişisel Verilerin Korunması Kanunu'nun (KVKK) 3. maddesi kişisel veriyi kimliği belirli veya belirlenebilir gerçek kişiye ilişkin her türlü bilgi olarak tanımlamakta; 6. maddesi sağlık, biyometrik veri ve kan grubu gibi alanları özel nitelikli kişisel veri sınıfına ayırmakta, 7. ve 12. maddeleri ise veri sorumlularına bu bilgilerin hukuka aykırı erişimini önleme ve gerektiğinde anonimleştirme yükümlülüğü getirmektedir (Resmî Gazete, 2016). Günlük işleyişte çalışanlar ve kurumlar sözleşmeleri, fatura dekontlarını, hasta raporlarını, destek kayıtlarını veya müşteri listelerini e-posta, mesajlaşma araçları ya da bulut tabanlı yapay zekâ servisleriyle paylaşmadan önce elle sansürlemeye çalışmaktadır. Elle yapılan gizleme işlemleri hem zaman alıcıdır hem de insan dikkatsizliğine bağlı olarak yüksek oranda bilgi kaçırma riski taşır.",
            ),
            (
                "p",
                "Doğal Dil İşleme (DDİ) literatüründe kişisel verilerin otomatik tespiti (PII Detection) temelde iki ana yaklaşıma dayanmaktadır. Birinci yaklaşım olan kural tabanlı düzenli ifadeler (Regex) ve sağlama toplamı doğrulayıcıları, biçimi önceden tanımlı sayısal alanlarda milisaniyenin altında çalışma süresi ve yüksek kesinlik sunar. Ancak kişi adları, şirket dışı serbest adresler, küçük harfle yazılmış veya çekim eki almış Türkçe özel isimler sabit kalıplarla tanımlanamaz. İkinci yaklaşım olan sinirsel Varlık İsmi Tanıma (NER) modelleri, özellikle BERT mimarisi (Devlin vd., 2019) ve Türkçe için eğitilmiş BERTurk tabanlı modeller (Schweter, 2020; Yıldırım, 2020) bağlamdan kişi ve yer adı çıkarabilmekte; buna karşın sabit etiket kümesine (PER, LOC, ORG) bağlı kalmakta ve çok dilli veya yeni tanımlanan KVKK kategorilerinde esnekliğini yitirmektedir.",
            ),
            (
                "p",
                "Son dönemde Zaratiana vd. (2024) tarafından önerilen GLiNER (Generalist Model for NER), çift yönlü kodlayıcı mimarisi sayesinde ek eğitim gerektirmeden istenen varlık etiketlerini sıfır atışlı (zero-shot) biçimde tanıyabilmektedir. Bununla birlikte ön denemelerimizde çok dilli hazır GLiNER modelinin (urchade/gliner_multi_pii-v1) Türkiye'ye özgü 11 haneli T.C. Kimlik Numarası ve 26 haneli TR IBAN biçimlerini tanımada yetersiz kaldığı, ayrıca ~384 tokenlik girdi penceresi nedeniyle çok sayfalı sözleşmelerin ikinci yarısındaki verileri sessizce kaçırdığı görülmüştür. Yapılandırılmış Excel ve CSV tablolarında ise yalnızca ad-soyad ve kimlik numarasının silinmesi tek başına yeterli olmamakta; yaş, maaş ve şehir gibi yarı tanımlayıcı sütunların birleşimi üzerinden kişilerin yeniden teşhis edilmesini önlemek için Sweeney (2002) tarafından önerilen k-Anonimlik ilkesinin uygulanması gerekmektedir.",
            ),
            (
                "p",
                "Bu projede yukarıda özetlenen boşlukları kapatmak amacıyla kural tabanlı matematiksel doğrulayıcılar (TCKN modüler kontrolü, VKN, ISO 13616 TR IBAN MOD-97 ve Luhn kart doğrulaması) ile örtüşmeli parçalama (sliding-window chunking) destekli GLiNER modelini birleştiren hibrit bir tespit mimarisi tasarlanmıştır. Projenin temel kapsamı, ders yönergesindeki Konu 05 (Paylaşım Öncesi Kişisel Bilgi Maskeleme) doğrultusunda AI4Privacy ve sentetik/gerçekçi Türkçe veri kümeleri üzerinde kural tabanlı başlangıç yöntemi ile hazır ve ince ayarlı NER modellerinin karşılaştırılması, kaçırılan bilgiler (False Negative) ile gereksiz maskelemelerin (False Positive) ölçülmesi ve belirgin hata örneklerinin incelenmesidir. Bu bilimsel çekirdek tamamlandıktan sonra sistemin gerçek belgelerde doğrudan kullanılabilir olması için Word, PDF, taranmış görsel (OCR, yüz ve QR bulanıklaştırma), ses kaydı ve Excel/CSV tablo anonimleştirme modülleri eklenmiştir.",
            ),
            ("h", "On İkinci Kalkınma Planı ve 2030 Sanayi ve Teknoloji Stratejisi ile İlişkisi"),
            (
                "p",
                "Çalışma, On İkinci Kalkınma Planı (2024–2028) ve 2030 Sanayi ve Teknoloji Stratejisi kapsamında önceliklendirilen yerli yapay zekâ yazılımları, veri güvenliği ve dijital dönüşüm başlıklarıyla doğrudan örtüşmektedir. Kurumsal belgelerin bulut tabanlı büyük dil modellerine gönderilmeden önce yerel ortamda anonimleştirilmesini sağlayan güvenli vekil (LLM Proxy) katmanı ve açık kaynaklı Türkçe KVKK tespit motoru, kurumların veri egemenliğini koruyarak yapay zekâ araçlarından yararlanmasına somut teknik altyapı sunmaktadır.",
            ),
        ]
    )

    pdf.add_section_heading("1.2. Amaç ve Hedefler", level=2)
    pdf.add_helper_note(
        "Çalışmanın temel amacı, araştırma soruları ve ölçülebilir teknik hedefleri aşağıda özetlenmiştir."
    )
    pdf.add_form_box(
        blocks=[
            (
                "p",
                "Bu projenin temel amacı, paylaşım öncesi metin ve belge anonimleştirme probleminde kural tabanlı düzenli ifadeler ile derin öğrenme tabanlı varlık tanıyıcıların güçlü ve zayıf yönlerini Türkçe ve İngilizce veri kümeleri üzerinde nesnel olarak karşılaştırmak; kaçırılan kişisel verileri (FN) ve gereksiz maskelemeleri (FP) aynı anda en aza indiren hibrit bir KVKK anonimleştirme platformu geliştirmektir.",
            ),
            ("h", "Araştırma Soruları"),
            ("n", "1. Türkçe ve İngilizce metinlerde kural tabanlı Regex yöntemi, Türkçe BERT NER, Zero-Shot GLiNER ve Hibrit (Regex + GLiNER) mimarisi Esnek ve Katı F1 skorları ile FN/FP dengesi bakımından nasıl bir performans sergilemektedir?"),
            ("n", "2. Hazır çok dilli GLiNER modelinin Türkiye'ye özgü kimlik ve finansal veri biçimlerindeki (TCKN, IBAN) eksikliği, ayrık sentetik Türkçe veri seti ile yapılan ince ayar (fine-tuning) sonucunda ne ölçüde giderilebilmekte ve bu ince ayar hibrit kural doğrulamasıyla karşılaştırıldığında hangi FP risklerini doğurmaktadır?"),
            ("n", "3. Uzun kurumsal sözleşmelerde örtüşmeli parçalama (sliding-window chunking) yöntemi ile taranmış belgelerdeki OCR karakter gürültüsü tespit başarısını nasıl etkilemektedir?"),
            ("h", "Gerçekleştirilen Teknik Hedefler"),
            ("b", "AI4Privacy İngilizce veri kümesi ile üç farklı zorluk düzeyindeki Türkçe kıyaslama veri kümesinin (toplam 285 test metni) oluşturulması ve standartlaştırılması."),
            ("b", "TCKN, VKN, TR IBAN (MOD-97), Luhn kredi kartı ve IPv4 doğrulayıcılarını içeren kural motorunun, örtüşmeli chunking destekli GLiNER ve Türkçe BERT modelleriyle modüler core/ paketi altında birleştirilmesi."),
            ("b", "Beş farklı tespit yönteminin, ince ayar deneyinin, güven eşiği (threshold) taramasının, uzun belge chunking ablasyonunun, OCR gürültü testinin ve CPU/GPU hız kıyaslamasının yerel donanımda çalıştırılarak kaydedilmesi."),
            ("b", "Metin, DOCX (paragraf, tablo, üstbilgi ve altbilgi), PDF (redaksiyon + metadata silme), görsel (EasyOCR + yüz/QR bulanıklaştırma), ses (.wav bip/sessiz sansürü) ve Excel/CSV (k-Anonimlik) desteği sunan canlı web arayüzü, FastAPI servisi ve Chrome eklentisinin geliştirilmesi."),
        ]
    )

    # ==================== 2. YÖNTEM VE UYGULAMA SÜRECİ ====================
    pdf.add_section_heading("2. YÖNTEM VE UYGULAMA SÜRECİ")
    pdf.add_helper_note(
        "Uygulanan deney tasarımı, veri kümeleri, doğrulama algoritmaları, yazılım mimarisi ve değerlendirme ölçütleri aşağıda detaylandırılmıştır."
    )
    pdf.add_form_box(
        blocks=[
            ("h", "1. Araştırma Tasarımı ve Karşılaştırılan Yöntemler"),
            (
                "p",
                "Çalışma, aynı veri kümeleri üzerinde beş temel tespit yönteminin kontrollü biçimde karşılaştırıldığı deneysel bir kıyaslama ve sistem geliştirme çalışması olarak yürütülmüştür. Karşılaştırılan yaklaşımlar şunlardır: (i) Yalnızca Regex (matematiksel sağlama toplamları dahil kural tabanlı başlangıç yöntemi), (ii) Türkçe BERT NER (savasy/bert-base-turkish-ner-cased), (iii) BERT + Regex bileşimi, (iv) Zero-Shot GLiNER (urchade/gliner_multi_pii-v1) ve (v) Hibrit (Regex + GLiNER). Bu beş ana yönteme ek olarak, Zero-Shot GLiNER'ın yerel Türk kimlik ve IBAN biçimlerindeki eksikliğini ölçmek amacıyla 240 eğitim ve 40 doğrulama örneğiyle ince ayar yapılan Türkçe KVKK Fine-Tuned GLiNER modeli de aynı 60 belgelik gerçekçi kıyaslama seti üzerinde test edilmiştir.",
            ),
            ("h", "2. Veri Kümeleri, Gizlilik ve Standartlaştırma"),
            (
                "p",
                "Kişisel verilerin korunması ilkesi gereği projede hiçbir gerçek vatandaşa ait veri kullanılmamıştır. Değerlendirme dört ayrı veri kümesi üzerinde gerçekleştirilmiştir (step2_prepare_data.py ve step3_evaluate.py):",
            ),
            ("b", "Türkçe Sentetik KVKK (tr_kvkk_test.json, 100 metin, 247 varlık, 4 kategori): Faker (tr_TR) kütüphanesi, geçerli TCKN algoritması ve dört farklı Türk telefon biçimi kullanılarak oluşturulmuş temel kıyaslama kümesidir (PERSON, PHONE, EMAIL, ID)."),
            ("b", "Türkçe Zorlayıcı / Edge-Case (tr_edge_cases.json, 25 metin, 46 varlık, 4 kategori): Küçük harfle yazılmış kişi adları (ör. ahmet kaya), kesme işaretiyle ek almış isimler (Ayşe Yılmaz'ın), geçersiz 11 haneli aldatıcı sipariş ve barkod numaraları, bozuk telefon yazımları ve kurum/şehir adlarından oluşan FP tuzaklarını barındırır."),
            ("b", "Türkçe Gerçekçi Kurumsal Benchmark (tr_realistic_benchmark.json, 60 metin, 324 varlık, 8 kategori): Sentetik setlerdeki tavan etkisini ortadan kaldırmak için İK sözleşmesi, finans dekontu, sağlık epikrizi, gürültülü çağrı merkezi notu, hukuk ihtarnamesi ve hiç kişisel veri içermeyen 6 negatif belge içermektedir (PERSON, PHONE, EMAIL, ID, IBAN, CREDIT_CARD, LOCATION, DATE_OF_BIRTH)."),
            ("b", "İngilizce AI4Privacy (en_ai4privacy_test.json, 100 metin, 132 varlık, 4 kategori): HuggingFace üzerindeki açık erişimli ai4privacy/pii-masking-200k setinden çekilmiştir. Ham veri kümesinde ad ve soyadın ayrı FIRSTNAME ve LASTNAME etiketleriyle tutulmasından doğan yapay FN hatasını önlemek amacıyla 16 adet bitişik kişi aralığı tek PERSON varlığı olarak birleştirilmiştir."),
            ("h", "3. Matematiksel Doğrulayıcılar, Örtüşmeli Parçalama ve Hibrit Birleştirme"),
            (
                "p",
                "Gereksiz maskelemeyi (FP) azaltmak amacıyla core/validators.py modülünde kural eşleşmelerine matematiksel doğrulama katmanı eklenmiştir. 11 haneli sayı dizileri yalnızca TCKN mod-10 ve 10./11. hane kuralını sağladığında kimlik olarak etiketlenir; 10 haneli vergi kimlik numaraları VKN sağlama toplamıyla, 26 karakterlik TR hesap numaraları ISO 13616 MOD-97 algoritmasıyla, 16 haneli kart numaraları ise Luhn (Mod-10) ve geçerli IIN/BIN başlangıç haneleriyle ([3-6] veya Troy 9792) sınanır. Bu sayede fatura, kargo ve sipariş numaralarının yanlışlıkla maskelenmesi engellenmiştir.",
            ),
            (
                "p",
                "GLiNER modellerinin ~384 tokenlik bağlam sınırı, iki sayfayı aşan sözleşmelerde metnin ikinci yarısındaki kişisel verilerin kaçırılmasına yol açmaktadır. Bu sorunu çözmek için core/detector.py içinde cümle ve kelime sınırlarına hizalı 1200 karakterlik pencere ve 200 karakterlik örtüşme (overlap) kullanan kayan pencere (sliding-window chunking) mekanizması geliştirilmiştir. Her parçada bulunan varlıklar küresel karakter ofsetine dönüştürülerek tekilleştirilir. Hibrit birleştirme aşamasında ise matematiksel olarak doğrulanmış Regex sonuçlarına öncelik verilir; bunlarla çakışmayan bağlamsal varlıklar (kişi adı, adres, doğum tarihi vb.) sinirsel NER çıktısından eklenir.",
            ),
            ("h", "4. Çoklu Ortam Anonimleştirme ve Yazılım Mimarisi"),
            (
                "p",
                "Kod tabanı tekrarlı mantığı önlemek amacıyla core/ paketi altında config, validators, detector, masker, documents, vision, audio, tabular, reports, audit_db, feedback, llm_proxy ve ui_theme modüllerine ayrılmıştır. Maskeleme aşamasında kullanıcıya beş farklı gizleme stili sunulmakta olup, okunabilirliği koruduğu için varsayılan stil Kısmi Maskeleme (A**** Y*****) olarak ayarlanmıştır; gerektiğinde geri çözülebilir takma adlandırma ([PERSON_1]) ile PBKDF2-HMAC-SHA256 + Fernet (AES) şifreli anahtar kasası oluşturulabilmektedir.",
            ),
            (
                "p",
                "Word (.docx) dosyalarında yalnızca gövde paragrafları değil, tablolar, üstbilgi ve altbilgiler de kalın/italik biçimlendirme korunarak maskelenir. PDF belgelerinde PyMuPDF ile satır taşmalarına uyumlu gerçek siyah redaksiyon uygulanır ve belge üstverisi (Metadata/XMP) temizlenir. Taranmış görsellerde EasyOCR ile metin karartmasına ek olarak OpenCV Haar Cascade yüz tespiti ve QRCodeDetector ile görsel bulanıklaştırma yapılır. Ses kayıtlarında (.wav) zaman hizalı 1000 Hz bip veya sessizlik sansürü, Excel/CSV listelerinde ise doğrudan tanımlayıcı maskeleme yanında yaş/maaş/şehir genelleştirmesi ve hedef k değerinin altındaki aykırı satırları * ile bastıran k-Anonimlik algoritması çalıştırılır.",
            ),
            ("h", "5. Değerlendirme Ölçütleri ve Test Altyapısı"),
            (
                "p",
                "Tüm yöntemler hem Esnek (Overlap — aynı etiket ve karakter kesişimi) hem de Katı (Exact Span — birebir aynı başlangıç ve bitiş indeksi) eşleşme kriterleriyle değerlendirilmiştir. Ders yönergesindeki kaçırılan bilgiler (False Negative, FN) ve gereksiz maskeleme (False Positive, FP) ölçütleri doğrudan Precision = TP / (TP + FP), Recall = TP / (TP + FN) ve F1 = 2 × Precision × Recall / (Precision + Recall) formülleriyle raporlanmıştır. Ayrıca yazılım bileşenlerinin doğruluğu tests/ dizininde 6 dosyaya yayılan 32 otomatik pytest birim ve API testiyle doğrulanmış, GitHub Actions CI iş akışına bağlanmıştır.",
            ),
        ]
    )

    pdf.add_official_table(
        table_title="Tablo 1. Projede Kullanılan Veri Kümeleri, Açık Kaynak Modeller ve Temel Kütüphaneler",
        headers=["Bileşen Türü", "Kaynak / Model Kimliği", "Erişim / Lisans ve Kullanım Amacı"],
        col_widths=[95, 165, 227],
        rows=[
            ["Veri Kümesi (EN)", "ai4privacy/pii-masking-200k", "HuggingFace açık erişimli sentetik PII verisi; 100 metin standartlaştırıldı (en_ai4privacy_test.json)."],
            ["Veri Kümeleri (TR)", "Faker (tr_TR) + Algoritmik Üreteç", "Gerçek kişi verisi içermez; sentetik TCKN, IBAN, Luhn kart ve kurumsal şablonlarla oluşturuldu."],
            ["Hazır Model 1", "urchade/gliner_multi_pii-v1", "Apache-2.0; çok dilli sıfır atışlı PII tespiti ve Türkçe KVKK ince ayar taban modeli."],
            ["Hazır Model 2", "savasy/bert-base-turkish-ner-cased", "MIT / BERTurk tabanlı Türkçe NER; Türkçe baz karşılaştırma modeli (PER/LOC)."],
            ["Belge ve Görsel", "PyMuPDF, python-docx, EasyOCR, OpenCV", "Format korumalı DOCX, metadata temizlemeli PDF redaksiyonu, OCR ve yüz/QR bulanıklaştırma."],
            ["Güvenlik ve Arayüz", "cryptography, FastAPI, Streamlit, SQLite", "PBKDF2+Fernet anahtar kasası, REST API, RBAC denetim izi ve 9 sayfalık canlı web platformu."],
        ],
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig0_architecture.png"),
        "**Şekil 1.** KVKK Kalkanı platformunun çoklu ortam girdi, hibrit tespit, insan onayı (HITL) ve güvenli çıktı mimarisi.",
        max_height=198.0,
    )

    # ==================== 3. DENEYSEL BULGULAR VE HATA ANALİZİ ====================
    pdf.add_section_heading("3. DENEYSEL BULGULAR, DEĞERLENDİRME VE HATA ANALİZİ")
    pdf.add_section_heading("3.1. Beş Yöntemin Dört Veri Seti Üzerindeki Karşılaştırması", level=2)
    pdf.add_paragraph(
        "Tüm kıyaslama deneyleri yerel donanımda (NVIDIA GeForce RTX 4070 Laptop GPU, GLiNER güven eşiği 0,50) çalıştırılarak evaluation_results.json dosyasına kaydedilmiştir. Tablo 2 ve Şekil 2, beş tespit yönteminin dört veri kümesindeki TP, FP (gereksiz maskeleme), FN (kaçırılan bilgi), Precision, Recall, Esnek F1, Katı (Exact Span) F1 ve ortalama gecikme (ms/metin) değerlerini göstermektedir."
    )

    ds_short = [
        ("Türkçe Sentetik KVKK", "TR Sentetik (100)"),
        ("Türkçe Zorlayıcı (Edge-Case)", "TR Edge-Case (25)"),
        ("Türkçe Gerçekçi Kurumsal (8 Kategori)", "TR Gerçekçi 8-Etk. (60)"),
        ("İngilizce AI4Privacy (Birleştirilmiş)", "EN AI4Privacy (100)"),
    ]
    methods = ["Regex", "Türkçe BERT", "BERT + Regex", "GLiNER", "Hibrit"]
    t2_rows = []
    t2_hl: set[int] = set()
    for ds_full, ds_lbl in ds_short:
        for idx, m in enumerate(methods):
            r = _mrow(data, ds_full, m, "GENEL")
            if m == "Hibrit":
                t2_hl.add(len(t2_rows))
            t2_rows.append(
                [
                    f"**{ds_lbl}**" if idx == 0 else "",
                    f"**{m}**" if m == "Hibrit" else m,
                    str(r["TP"]),
                    str(r["FP"]),
                    str(r["FN"]),
                    _f3(r["Precision"]),
                    _f3(r["Recall"]),
                    f"**{_f3(r['F1'])}**" if m == "Hibrit" else _f3(r["F1"]),
                    _f3(r["Strict_F1"]),
                    f"{r['Ort_Sure_ms']:.2f}",
                ]
            )

    pdf.add_official_table(
        table_title="Tablo 2. Beş Tespit Yönteminin Dört Veri Kümesi Üzerindeki Performans Karşılaştırması",
        headers=["Veri Seti", "Yöntem", "TP", "FP", "FN", "Prec.", "Rec.", "Esnek F1", "Katı F1", "Süre (ms)"],
        col_widths=[98, 66, 30, 32, 32, 42, 42, 48, 46, 51],
        col_aligns=["left", "left", "center", "center", "center", "center", "center", "center", "center", "center"],
        rows=t2_rows,
        highlight_rows=t2_hl,
        fontsize=7.6,
        line_height=9.8,
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig1_methods_comparison.png"),
        "**Şekil 2.** Beş tespit yönteminin dört veri kümesindeki Esnek (sol) ve Katı (sağ) F1-Skoru karşılaştırması.",
        max_height=205.0,
    )

    pdf.add_paragraph(
        "Tablo 2 incelendiğinde her yaklaşımın karakteristiği net biçimde ayrışmaktadır. Yalnızca Regex yöntemi metin başına 0,03–0,13 ms gibi çok düşük bir gecikme ile 0 FP üretse de kişi adları ve serbest metin adreslerini hiç yakalayamadığı için İngilizce AI4Privacy setinde 96 FN (F1=0,429), Türkçe Gerçekçi sette ise 118 FN (F1=0,777) vermiştir. Türkçe BERT NER yaklaşık 8 ms ile GLiNER'dan üç kat hızlı çalışmasına karşın yalnızca PER ve LOC etiketleri üretebildiği, Türkçe adresleri parçalayarak 76 adet yanlış pozitif oluşturduğu ve tek dilli olduğu için AI4Privacy setinde F1=0,381 seviyesine gerilemiştir. Zero-Shot GLiNER bağlamsal isim ve adreslerde yüksek başarı yakalamış ancak Türk T.C. Kimlik ve IBAN biçimlerinde 0,000 F1 almış ve IBAN numaralarını kredi kartı sanarak 19 FP üretmiştir. Hibrit (Regex + GLiNER) yaklaşımı ise bu iki katmanı tamamlayıcı biçimde birleştirerek Türkçe Gerçekçi sette 1,000 esnek / 0,969 katı F1 (0 FP, 0 FN) ve AI4Privacy setinde 0,910 esnek / 0,781 katı F1 ile tüm veri kümelerinde en yüksek başarıya ulaşmıştır."
    )

    pdf.add_section_heading("3.2. Temel Kişisel Bilgi Türleri Bazında FN ve FP Dağılımı", level=2)
    pdf.add_paragraph(
        "Ad (PERSON), telefon (PHONE), e-posta (EMAIL) ve kimlik numarası (ID) kategorilerinde yöntemlerin kaçırdığı (FN) ve gereksiz maskelediği (FP) örnek sayıları Tablo 3'te özetlenmiştir."
    )

    t3_rows = []
    for ds_full, ds_lbl in [
        ("İngilizce AI4Privacy (Birleştirilmiş)", "AI4Privacy (EN)"),
        ("Türkçe Zorlayıcı (Edge-Case)", "TR Edge-Case"),
        ("Türkçe Gerçekçi Kurumsal (8 Kategori)", "TR Gerçekçi"),
    ]:
        for lbl in ["PERSON", "PHONE", "EMAIL", "ID"]:
            rr = _mrow(data, ds_full, "Regex", lbl)
            rg = _mrow(data, ds_full, "GLiNER", lbl)
            rh = _mrow(data, ds_full, "Hibrit", lbl)
            t3_rows.append(
                [
                    ds_lbl,
                    lbl,
                    f"{_f3(rr['F1'])} (FN:{rr['FN']}, FP:{rr['FP']})",
                    f"{_f3(rg['F1'])} (FN:{rg['FN']}, FP:{rg['FP']})",
                    f"**{_f3(rh['F1'])}** (FN:{rh['FN']}, FP:{rh['FP']})",
                ]
            )

    pdf.add_official_table(
        table_title="Tablo 3. Temel Kişisel Bilgi Türlerinde Regex, GLiNER ve Hibrit Karşılaştırması",
        headers=["Veri Seti", "Bilgi Türü", "Regex F1 (FN / FP)", "GLiNER F1 (FN / FP)", "Hibrit F1 (FN / FP)"],
        col_widths=[94, 62, 110, 110, 111],
        col_aligns=["left", "center", "center", "center", "center"],
        rows=t3_rows,
        fontsize=7.8,
        line_height=10.2,
    )

    pdf.add_section_heading("3.3. Türkçe KVKK İçin GLiNER İnce Ayar (Fine-Tuning) Deneyi", level=2)
    pdf.add_paragraph(
        "Zero-Shot GLiNER modelinin Türk TCKN ve IBAN biçimlerindeki eksikliğini incelemek amacıyla, 60 belgelik test kümesinden tamamen ayrık isim, adres ve cümle şablonlarıyla 240 eğitim ve 40 doğrulama belgesi üretilerek urchade/gliner_multi_pii-v1 modeli RTX 4070 GPU üzerinde 3 epoch (388 sn, öğrenme oranı 1,5e-5, FP16) ince ayar yapılmıştır (step4_finetune_gliner.py). Elde edilen sonuçlar Tablo 4 ve Şekil 3'te sunulmuştur."
    )

    t4_rows = []
    t4_hl: set[int] = set()
    for idx, r in enumerate(data.get("finetuning_comparison", [])):
        if "Fine-Tuned TR" in r["Yöntem"] and "GLiNER" in r["Yöntem"]:
            t4_hl.add(idx)
        t4_rows.append(
            [
                r["Yöntem"],
                str(r["TP"]),
                str(r["FP"]),
                str(r["FN"]),
                _f3(r["Precision"]),
                _f3(r["Recall"]),
                _f3(r["F1"]),
                _f3(r["Strict_F1"]),
                f"{r['Ort_Sure_ms']:.2f}",
            ]
        )

    pdf.add_official_table(
        table_title="Tablo 4. Türkçe Gerçekçi Veri Kümesinde Zero-Shot ve Fine-Tuned GLiNER Karşılaştırması",
        headers=["Model (60 Gerçekçi Türkçe Belge, 8 Kategori)", "TP", "FP", "FN", "Prec.", "Rec.", "Esnek F1", "Katı F1", "Süre (ms)"],
        col_widths=[173, 32, 32, 32, 42, 42, 46, 44, 44],
        col_aligns=["left", "center", "center", "center", "center", "center", "center", "center", "center"],
        rows=t4_rows,
        highlight_rows=t4_hl,
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig2_finetuning_comparison.png"),
        "**Şekil 3.** 8 kategoride Zero-Shot GLiNER, Türkçe KVKK Fine-Tuned GLiNER ve Hibrit yaklaşımların F1 karşılaştırması.",
        max_height=205.0,
    )

    pdf.add_paragraph(
        "İnce ayar sonucunda tekil GLiNER modelinin genel Esnek F1 skoru 0,841'den 0,925'e, Katı F1 skoru ise 0,804'ten 0,925'e (+12,1 puan) yükselmiştir. Kategori bazında ID (0,000 → 0,864), IBAN (0,000 → 0,935), CREDIT_CARD (0,678 ve 19 FP → 0,788 ve 0 FP) ile PERSON Katı F1 (0,881 → 1,000) alanlarında belirgin iyileşme kaydedilmiştir. Buna karşılık yalnızca nöral ağırlıklara dayanan ince ayarlı model, TCKN modüler kontrolünü bilmediği için aldatıcı 11 haneli sipariş numaralarında 12 FP, sıradan sözleşme tarihlerinde ise 28 FP üretmiştir. Bu deney, matematiksel doğrulamalı Hibrit yaklaşımın (0 FP) saf nöral ince ayardan dahi daha kontrollü sonuç verdiğini göstermiştir."
    )

    pdf.add_section_heading("3.4. Güven Eşiği, Uzun Belge Chunking, OCR ve Donanım Hızı Analizleri", level=2)
    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig3_threshold_analysis.png"),
        "**Şekil 4.** GLiNER güven eşiği (0,20–0,80) değişiminin AI4Privacy ve Türkçe Gerçekçi sette Precision, Recall, F1 ve FP/FN sayısına etkisi.",
        max_height=195.0,
    )
    pdf.add_paragraph(
        "Şekil 4'te görüldüğü üzere güven eşiği 0,20'den 0,80'e yükseltildiğinde AI4Privacy veri kümesinde gereksiz maskeleme (FP) 28'den 14'e inerken kaçırılan bilgi (FN) yalnızca 4'ten 6'ya çıkmaktadır. Türkçe Gerçekçi sette 0,50 eşik noktasında hem 0 FP hem 0 FN elde edildiği için uygulamada varsayılan 'Dengeli' profil eşiği 0,50 olarak sabitlenmiştir."
    )

    t5_rows = []
    t5_hl: set[int] = set()
    for idx, r in enumerate(data.get("chunking_ablation", [])):
        if "Hibrit" in r["Yöntem"]:
            t5_hl.add(idx)
        t5_rows.append(
            [
                r["Yöntem"],
                str(r["Ort_Karakter"]),
                _f3(r["PERSON_Recall"]),
                _f3(r["Precision"]),
                _f3(r["Recall"]),
                f"**{_f3(r['F1'])}**" if "Hibrit" in r["Yöntem"] else _f3(r["F1"]),
                str(r["FN"]),
                f"{r['Ort_Sure_ms']:.1f}",
            ]
        )

    pdf.add_official_table(
        table_title="Tablo 5. Uzun Türkçe Sözleşmelerde (Ort. 4.610 Karakter) Örtüşmeli Parçalama Ablasyonu",
        headers=["Strateji (8 Uzun Sözleşme)", "Ort. Kar.", "PERSON Rec.", "Prec.", "Genel Rec.", "Genel F1", "FN", "Süre (ms)"],
        col_widths=[175, 45, 52, 42, 46, 46, 35, 46],
        col_aligns=["left", "center", "center", "center", "center", "center", "center", "center"],
        rows=t5_rows,
        highlight_rows=t5_hl,
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig4_chunking_and_ocr.png"),
        "**Şekil 5.** Uzun belge chunking ablasyonu (sol) ve simüle Türkçe OCR karakter gürültüsü altında PII dayanıklılığı (sağ).",
        max_height=195.0,
    )
    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig5_runtime_speed.png"),
        "**Şekil 6.** PyTorch CPU (FP32) ile RTX 4070 GPU çıkarım hızlanması (sol — 9,82x) ve yöntem bazlı ortalama gecikme (sağ).",
        max_height=190.0,
    )
    pdf.add_paragraph(
        "Uzun sözleşme ablasyonunda (Tablo 5, Şekil 5-sol) tek geçişli GLiNER 384 token sınırında kesildiği için belgenin ikinci yarısındaki yetkili adlarını ve iletişim bilgilerini kaçırarak 32 FN (F1=0,500) üretirken, örtüşmeli chunking + Hibrit yaklaşım 0 FN ve 0,923 F1 sağlamıştır. OCR gürültü testinde (Şekil 5-sağ) 0↔O, 1↔l ve Türkçe karakter bozulmaları arttıkça F1 skorunun 1,000'den hafif gürültüde 0,806'ya, yoğun gürültüde 0,464'e gerilediği görülmüş; bu bulgu taranmış belgelerde kullanıcı onay tablosunun (HITL) neden gerekli olduğunu göstermiştir. Donanım hız testinde (Şekil 6) RTX 4070 GPU (FP32) 24,30 ms ortalama süre ile CPU'ya (238,66 ms) göre 9,82 kat hızlanma sağlamıştır."
    )

    pdf.add_section_heading("3.5. Belirgin Hata Örnekleri Analizi (FN ve FP)", level=2)
    pdf.add_paragraph(
        "Deneyler sırasında hata_analizi_raporu.txt çıktısından derlenen temsili kaçırılan bilgi (FN) ve gereksiz maskeleme (FP) örnekleri ile kök nedenleri Tablo 6'da sunulmuştur."
    )
    pdf.add_official_table(
        table_title="Tablo 6. Yöntemlere Göre Belirgin Hata Örnekleri (FN ve FP) ve Kök Neden Analizi",
        headers=["Yöntem", "Hata Türü", "Örnek ID / Etiket", "Hatalı veya Kaçırılan İfade", "Kök Neden ve Çözüm"],
        col_widths=[62, 60, 74, 145, 146],
        rows=[
            ["Regex", "FN (Kaçırılan)", "edge_01 / PERSON", "ahmet kaya (\"müşteri ahmet kaya ile...\")", "Düzenli ifadeler serbest ve küçük harfli kişi adlarını yakalayamaz; Hibrit modda GLiNER ile çözüldü."],
            ["Türkçe BERT", "FP (Gereksiz)", "edge_18, real_01", "Mühendisliği, ep demir, Muratpaşa, Antalya", "Alt-kelime parçalama ve adres/kurum parçalarını ayrı varlık döndürme sorunu (76 adres FP)."],
            ["Türkçe BERT", "FN (Kaçırılan)", "en_03, en_05", "Carleton, Garrick Murray, Leuschke", "Tek dilli Türkçe model İngilizce kişi adlarında Recall=0,420'ye düştü; GLiNER Recall=0,977 verdi."],
            ["GLiNER (ZS)", "FN ve FP", "real_01, real_13", "Kaçırılan: 97869568154 (TC); Yanlış: TR85... (Kart)", "Yerel Türk TCKN ve IBAN biçimlerini bilmiyor; Hibrit modda Regex + MOD-97 ile 0 hata sağlandı."],
            ["Hibrit", "FN (Kaçırılan)", "en_33, en_95", "Lincoln, Charity (\"Charity's renowned...\")", "Hem şehir/genel sözcük hem özel ad olabilen tek kelimelik İngilizce isimlerde bağlam belirsizliği."],
            ["Hibrit", "FP (Gereksiz)", "en_02, en_04", "Intersex person, Customer, Coordinator", "Genel rol tanımlarının kişi sanılması; güven eşiği 0,65–0,80'e çekilince FP %30 azalmaktadır."],
        ],
        fontsize=7.6,
        line_height=10.2,
    )

    # ==================== 4. PROJE YÖNETİMİ ====================
    pdf.add_section_heading("4. PROJE YÖNETİMİ")
    pdf.add_section_heading("4.1. Çalışma Takvimi (Planlanan ve Gerçekleştirilen İşler)", level=2)
    pdf.add_helper_note(
        "Proje kapsamında yürütülen başlıca faaliyetler, planlanan hedefler ile fiilen tamamlanan işlerin ayrımı, "
        "başarı ölçütleri ve projenin başarısına katkıları Çalışma Takvimi tablosunda sunulmuştur."
    )
    pdf.add_official_table(
        table_title="ÇALIŞMA TAKVİMİ (*)",
        headers=["Dönem / Süre", "Faaliyetler**", "Sorumlu ve Durum", "Başarı Ölçütü ve Araştırmanın Başarısına Katkısı***"],
        col_widths=[64, 158, 92, 173],
        col_aligns=["center", "left", "center", "left"],
        rows=[
            [
                "Hafta 1–3",
                "Veri kümelerinin hazırlanması ve standartlaştırılması:\n• AI4Privacy (100 metin) çekimi ve bitişik PERSON span birleştirmesi,\n• Türkçe Sentetik (100), Edge-Case (25) ve 8 kategorili Gerçekçi Kurumsal (60) veri setlerinin oluşturulması.",
                "Hasan Özel\n(Tamamlandı)",
                "4 kıyaslama veri setinde toplam 285 test metni (749 etiketli varlık) ve 6 negatif kontrol belgesinin eksiksiz hazırlanması. Katkı: %20.",
            ],
            [
                "Hafta 4–7",
                "Tespit motorları ve deneysel kıyaslama:\n• TCKN, VKN, IBAN MOD-97 ve Luhn doğrulayıcıları,\n• 5 yöntemin (Regex, TR BERT, BERT+Regex, GLiNER, Hibrit) değerlendirilmesi,\n• Örtüşmeli chunking, GLiNER Türkçe fine-tuning (240+40), eşik ve CPU/GPU hız testleri.",
                "Hasan Özel\n(Tamamlandı;\nONNX export atlandı)",
                "Tüm yöntemlerin Esnek/Katı F1, FN ve FP metrikleriyle evaluation_results.json çıktısına kaydedilmesi; Hibrit modelin TR Gerçekçi sette 1,000 F1 (0 FP, 0 FN), AI4Privacy'de 0,910 F1 elde etmesi. Katkı: %35.",
            ],
            [
                "Hafta 8–10",
                "Çoklu ortam anonimleştirme ve güvenlik katmanı:\n• Format korumalı DOCX ve metadata temizlemeli PDF redaksiyonu,\n• OpenCV yüz/QR bulanıklaştırma, EasyOCR, .wav ses bip sansürü,\n• Excel/CSV k-Anonimlik, PBKDF2+Fernet anahtar kasası ve SQLite RBAC.",
                "Hasan Özel\n(Tamamlandı;\nWhisper önbelleğe bağlı)",
                "7 farklı dosya/ortam türünün uçtan uca anonimleştirilebilmesi, otomatik SHA-256 KVKK PDF sertifikasının üretilmesi ve 32 pytest testinin tamamının geçmesi. Katkı: %25.",
            ],
            [
                "Hafta 11–12",
                "Ürünleştirme, hata analizi ve canlı yayım:\n• 9 sayfalık Streamlit web arayüzü, FastAPI (11 uç nokta), Chrome eklentisi (MV3), CLI ve Watchfolder,\n• GitHub Actions CI kurulumu ve Streamlit Cloud canlı yayımı.",
                "Hasan Özel\n(Tamamlandı)",
                "GitHub deposunun README ve bağımlılık dosyalarıyla yayımlanması, kvkk-kalkani.streamlit.app adresinin canlı erişime açılması ve hata raporunun tamamlanması. Katkı: %20.",
            ],
        ],
        footnotes=[
            "(*) Çizelgedeki satırlar ve sütunlar gerektiği kadar genişletilmiştir.",
            "(**) Literatür taraması ve sonuç raporu yazımı ayrı birer iş adımı olarak gösterilmemiştir.",
            "(***) Başarı ölçütleri ölçülebilir nicel değerlerle belirtilmiş olup katkı yüzdelerinin toplamı 100'dür.",
        ],
        fontsize=7.8,
        line_height=10.3,
    )

    pdf.add_paragraph(
        "Katkı ve Araç Kullanımı Notu: Proje Hasan Özel (232923039) tarafından bireysel olarak tasarlanmış, kodlanmış ve tüm deneyler yerel RTX 4070 donanımında bizzat çalıştırılarak doğrulanmıştır. Geliştirme sürecinde arayüz CSS düzenlemeleri, birim test şablonları ve tekrarlı yardımcı betiklerin yazımında yapay zekâ kodlama desteğinden yararlanılmış; üretilen hiçbir deneysel metrik, test sonucu veya kaynak dışarıdan uydurulmamıştır."
    )

    pdf.ensure_space(110.0)
    pdf.add_section_heading("4.2. Karşılaşılan Teknik Sorunlar, Başarısız Denemeler ve Sınırlılıklar", level=2)
    pdf.add_helper_note(
        "Uygulama sırasında karşılaşılan teknik sorunlar, tamamlanamayan adımlar, uygulanan çözüm yolları ve çalışmanın sınırlılıkları aşağıda dürüstçe raporlanmıştır."
    )
    pdf.add_official_table(
        table_title="KARŞILAŞILAN SORUNLAR, BAŞARISIZ DENEMELER VE ALINAN TEDBİRLER (*)",
        headers=["Karşılaşılan Sorun / Sınırlılık", "Uygulanan Çözüm veya Dürüst Sapma Açıklaması"],
        col_widths=[175, 312],
        rows=[
            [
                "Geçersiz IBAN dizilerinin kredi kartı regex'ine takılması (2 adet FP).",
                "MOD-97 kontrolünden elenen geçersiz IBAN içindeki 0006... blokları 16 haneli kart sanılmıştır. Kredi kartı kalıbına gerçek IIN/BIN başlangıç haneleri ([3-6] ve Troy 9792) eklenerek FP sıfırlanmış ve regresyon testi yazılmıştır.",
            ],
            [
                "DOCX üstbilgi maskelemesinde id(p._p) bellek adresi çakışması.",
                "python-docx geçici XML vekil nesnelerinin çöp toplama sonrasında aynı bellek adresini alması üstbilgi paragraflarını atlatmıştır. Birim testiyle yakalanan sorun doğrudan XML düğüm referansı saklanarak giderilmiştir.",
            ],
            [
                "Fine-Tuned GLiNER modelinin normal belge tarihlerini doğum tarihi sanması (28 FP).",
                "İnce ayarlı model ID/IBAN tanımada belirgin artış sağlasa da sözleşme tarihlerinde aşırı genelleme yapmıştır. Bu bulgu üzerine varsayılan üretim motoru olarak matematiksel doğrulamalı Hibrit (Zero-Shot GLiNER + Regex) mimarisi tercih edilmiştir.",
            ],
            [
                "ONNX tam model dışa aktarımı ve gerçek EasyOCR/Whisper kıyaslamaları.",
                "Yerel Python ortamında onnx paketi bulunmadığından ONNX export atlanmış, bunun yerine PyTorch CPU/GPU/FP16 kıyaslaması yapılmıştır. Otomatik rapordaki OCR testi karakter gürültüsü simülasyonu ile ölçülmüş (kodda EasyOCR yolu aktiftir); Whisper ağırlığı önbellekte olmadığında ses modülü zaman hizalı dökümle çalışmaktadır.",
            ],
            [
                "Streamlit Cloud ilk yayımında gliner.runtime sürüm hatası ve CPU gecikmesi.",
                "requirements.txt içinde gliner==0.2.30, transformers==5.9.0 ve onnxruntime sürümleri sabitlenip packages.txt eklenmiştir. Ücretsiz bulut katmanında GPU bulunmadığından bulutta çıkarım CPU (~238 ms/metin) üzerinden çalışmaktadır.",
            ],
            [
                "Sentetik Türkçe veri ve OpenCV Haar Cascade yüz tespiti sınırlılıkları.",
                "KVKK gizlilik gereği Türkçe kıyaslama setleri sentetik üretilmiştir; gerçek kurum arşivlerindeki el yazısı ve yazım hataları ek gerçek veriyle test edilmelidir. Haar Cascade yüz tespiti çevrimdışı ve hızlıdır ancak aşırı yan profil veya düşük ışıkta derin öğrenme tabanlı yüz tespitçilerine göre daha düşük duyarlılık gösterebilir.",
            ],
        ],
        fontsize=7.8,
        line_height=10.3,
    )

    pdf.add_section_heading("4.3. Araştırma Olanakları", level=2)
    pdf.add_official_table(
        table_title="ARAŞTIRMA OLANAKLARI TABLOSU (*)",
        headers=["Kullanılan Altyapı / Ekipman / Yazılım", "Projede Kullanım Amacı"],
        col_widths=[190, 297],
        rows=[
            ["Yerel Geliştirme Bilgisayarı (NVIDIA GeForce RTX 4070 Laptop GPU, 8 GB VRAM, Windows 11)", "GLiNER ve Türkçe BERT NER modellerinin çalıştırılması, 3 epoch Türkçe KVKK ince ayar eğitimi ve CPU/GPU hız ölçümleri."],
            ["Python 3.14, PyTorch, Transformers, GLiNER, PyMuPDF, OpenCV, EasyOCR, FastAPI, Streamlit", "Hibrit tespit motoru, çoklu ortam anonimleştirme, 32 otomatik pytest testi ve 9 sayfalık web arayüzünün geliştirilmesi."],
            ["GitHub ve GitHub Actions CI + Streamlit Community Cloud", "Kaynak kod sürüm yönetimi, otomatik test iş akışı ve canlı web uygulamasının (kvkk-kalkani.streamlit.app) yayımlanması."],
        ],
        footnotes=["(*) Projede kullanılan donanım, yazılım ve bulut altyapısı listelenmiştir."],
        fontsize=8.0,
        line_height=10.6,
    )

    # ==================== 5. PROJENİN YAYGIN ETKİSİ ====================
    pdf.add_section_heading("5. PROJENİN YAYGIN ETKİSİ")
    pdf.add_helper_note(
        "Çalışma sonunda elde edilen bilimsel, yazılımsal ve toplumsal çıktılar aşağıda kategorilere ayrılarak sunulmuştur."
    )
    pdf.add_official_table(
        headers=["Çıktı, Etki ve Kazanımlar", "Elde Edilen Çıktı(lar), Etki(ler) ve Kazanım(lar)"],
        col_widths=[155, 332],
        rows=[
            [
                "Bilimsel / Akademik Çıktılar\n(Karşılaştırmalı Bulgular, Veri Setleri, Bildiri Potansiyeli)",
                "• 4 farklı veri kümesi (İngilizce AI4Privacy ve 3 Türkçe kıyaslama seti) üzerinde 5 tespit yönteminin Esnek/Katı F1, FN ve FP ölçütleriyle tekrarlanabilir karşılaştırması elde edilmiştir.\n• Örtüşmeli parçalama (chunking) ablasyonu ve Türkçe KVKK GLiNER ince ayar deneyiyle, matematiksel doğrulamalı hibrit mimarinin saf nöral ince ayara kıyasla yanlış pozitif kontrolündeki üstünlüğü deneysel olarak gösterilmiştir.\n• Çalışma bulguları ulusal bilgisayar mühendisliği veya yapay zekâ sempozyumlarında bildiri olarak sunulabilecek bilimsel olgunluktadır.",
            ],
            [
                "Ekonomik / Ticari / Sosyal Çıktılar\n(Ürün, Prototip, Açık Kaynak Yazılım, KVKK Uyumu)",
                "1. Çalışan Web Platformu: 9 sayfalık canlı web arayüzü (https://kvkk-kalkani.streamlit.app/) ile metin, DOCX, PDF, görsel, ses ve Excel/CSV dosyaları saniyeler içinde maskelenebilmektedir.\n2. Kurumsal Entegrasyon Araçları: 11 uç noktalı FastAPI REST servisi, tarayıcı içi LLM maskeleme için Manifest V3 Chrome eklentisi, CLI aracı, klasör izleyici (Watchfolder) ve Docker yapılandırması açık kaynak olarak sunulmuştur.\n3. KVKK Farkındalığı ve Veri Güvenliği: SHA-256 özetli KVKK 6698 Denetim Sertifikası, k-Anonimlik tablo koruma modülü ve parola korumalı şifreli anahtar kasası ile KOBİ ve öğrencilerin ücretsiz yararlanabileceği bir gizlilik aracı oluşturulmuştur.",
            ],
            [
                "Yeni Proje(ler) Oluşturmasına Yönelik Çıktılar\n(Gelecek Çalışmalar ve Geliştirme Alanları)",
                "• İlerleyen aşamalarda etik kurul/kurum onaylı gerçek anonimleştirilmiş Türkçe hukuk ve sağlık metinleri üzerinde alan uyarlaması yapılarak TÜBİTAK 2209-A veya 1002 ölçeğinde genişletilmiş bir araştırma projesine dönüştürülebilir.\n• ONNX / INT8 kuantizasyon ile düşük kaynaklı CPU sunucularında hızlandırma, derin öğrenme tabanlı yüz/imza tespiti ve canlı veritabanı (PostgreSQL/SQLite) KVKK tarama modülü geliştirilmesi hedeflenmektedir.",
            ],
        ],
        fontsize=8.0,
        line_height=10.6,
    )

    # ==================== 6. DİĞER KONULAR: GİRİŞ-ÇIKIŞLAR VE CANLI EKRAN ALINTILARI ====================
    pdf.add_section_heading("6. BELİRTMEK İSTEDİĞİNİZ DİĞER KONULAR (ÖRNEK ÇIKTILAR VE EKRAN ALINTILARI)")
    pdf.add_helper_note(
        "Çalışmanın canlı uygulamasından alınan ekran görüntüleri, örnek metin ve tablo giriş–çıkışları ile çoklu ortam redaksiyon kanıtları aşağıda sunulmuştur."
    )

    # Örnek Metin Giriş-Çıkışları
    pdf.add_form_box(
        blocks=[
            ("h", "Örnek 1. Metin Giriş–Çıkış Karşılaştırması (Varsayılan Kısmi Maskeleme, KVKK Risk Skoru: 100 → 0)"),
            (
                "code",
                "[GİRDİ] Müşterimiz Ahmet Yılmaz (TC: 10000000146, Doğum Tarihi: 14.05.1990, VKN: 1234567890), 0532 555 44 33 numaralı telefondan aranmak, faturasının ahmet.yilmaz@ornek.com adresine iletilmesini ve iade tutarının TR33 0006 1005 1978 6457 8413 26 IBAN hesabına yatırılmasını istiyor. Araç Plakası: 34 ABC 1234 | IP: 192.168.1.45 | Sağlık Notu: A Rh+ kan grubu, Tip 2 diyabet takibi. Sipariş Kodu: 98765432100.",
            ),
            (
                "code",
                "[ÇIKTI] Müşterimiz A**** Y***** (TC: 1000*****46, Doğum Tarihi: 1********0, VKN: 1234****90), 0532********33 numaralı telefondan aranmak, faturasının ah**********@ornek.com adresine iletilmesini ve iade tutarının TR33**************************26 IBAN hesabına yatırılmasını istiyor. Araç Plakası: 34 *** 34 | IP: 192.******45 | Sağlık Notu: A***+ kan grubu, T***********t takibi. Sipariş Kodu: 98765432100.",
            ),
            (
                "p",
                "Yukarıdaki örnekte 10 farklı KVKK kategorisindeki hassas verilerin tamamı maskelenirken, 11 haneli olmasına rağmen TCKN modüler kontrolünden geçmeyen aldatıcı 'Sipariş Kodu: 98765432100' ifadesi gereksiz yere maskelenmeden (0 FP) korunmuştur.",
            ),
        ]
    )

    pdf.add_official_table(
        table_title="Tablo 7. Excel / CSV Tablo Anonimleştirme ve k-Anonimlik Dönüşüm Örneği (Hedef k = 3)",
        headers=["Durum", "Ad_Soyad", "TC_No", "Yaş", "Maaş", "Şehir", "Kan_Grubu (Md.6)", "k-Anonimlik"],
        col_widths=[68, 58, 56, 32, 54, 48, 96, 75],
        col_aligns=["left", "left", "center", "center", "center", "center", "center", "center"],
        rows=[
            ["Orijinal (Satır 1)", "Ahmet Yılmaz", "10000000146", "34", "47.500", "İstanbul", "A Rh+", "k = 1 (7 tekil)"],
            ["Anonim (Satır 1)", "[PERSON_1]", "[ID_1]", "30-39", "40000-49999", "Marmara", "[SENSITIVE_HEALTH_1]", "k = 3 (Sağlandı)"],
            ["Orijinal (Satır 7)", "Burak Şahin", "19283746550", "63", "95.000", "Antalya", "B Rh-", "Tekil aykırı"],
            ["Anonim (Satır 7)", "[PERSON_7]", "[ID_7]", "*", "*", "*", "[SENSITIVE_HEALTH_7]", "k<3 → Bastırıldı (*)"],
        ],
        highlight_rows={1, 3},
        fontsize=7.5,
        line_height=9.8,
    )

    # Canlı Siteden Alınan Gerçek Ekran Görüntüleri
    ui_specs = [
        ("ui_1_genel_bakis.png", "**Şekil 7.** KVKK Kalkanı canlı web uygulamasının ana ekranı (Genel Bakış, gezinme menüsü ve modül kartları)."),
        ("ui_2_maskeleme_sonuc.png", "**Şekil 8.** Belge ve Metin Maskeleme ekranında KVKK Risk Skoru (100 → 0) ve renkli kişisel veri vurgulaması."),
        ("ui_3_maskeleme_tablo.png", "**Şekil 9.** Kısmi maskeleme çıktısı ile insan onaylı (HITL) varlık düzenleme ve geri bildirim tablosu."),
        ("ui_4_excel_kanonimlik.png", "**Şekil 10.** Excel ve CSV Tablo Gizliliği (k-Anonimlik) ekranı ve yarı tanımlayıcı genelleştirme arayüzü."),
        ("ui_5_akademik_analiz.png", "**Şekil 11.** Web uygulaması içindeki Kıyaslama ve Akademik Değerlendirme paneli."),
    ]
    for fn, cap in ui_specs:
        fpath = os.path.join(ASSETS_DIR, fn)
        if os.path.exists(fpath):
            pdf.add_figure(fpath, cap, max_height=295.0, width_ratio=0.98)

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig6_multimodal_evidence.png"),
        "**Şekil 12.** Çoklu ortam anonimleştirme kanıtları: (A) OpenCV QR kod tespiti ve bulanıklaştırma sonrası okunamazlık (1→0), (B) ses kaydında PII saniyelerinin 1000 Hz bip ile sansürlenmesi, (C) SHA-256 özetli KVKK 6698 PDF Denetim Sertifikası.",
        max_height=205.0,
    )

    # ==================== 7. EKLER: EK-1 KAYNAKLAR ====================
    pdf.add_section_heading("7. EKLER")
    pdf.add_section_heading("EK-1: KAYNAKLAR", level=2)
    pdf.add_references(
        [
            "AI4Privacy. 2024. \"PII-Masking-200k Dataset\". HuggingFace Datasets: https://huggingface.co/datasets/ai4privacy/pii-masking-200k, Son erişim tarihi: 21 Aralık 2026.",
            "Artifex Software. 2024. \"PyMuPDF (fitz) — High-Performance Python Library for PDF Redaction and Extraction\". https://pymupdf.readthedocs.io, Son erişim tarihi: 21 Aralık 2026.",
            "Bradski, G. 2000. \"The OpenCV Library\", Dr. Dobb's Journal of Software Tools, 25(11), 120–125.",
            "Devlin, J., Chang, M.-W., Lee, K., Toutanova, K. 2019. \"BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding\", Proceedings of NAACL-HLT 2019, 4171–4186.",
            "Jaided AI. 2024. \"EasyOCR — Ready-to-use OCR with 80+ supported languages\". https://github.com/JaidedAI/EasyOCR, Son erişim tarihi: 21 Aralık 2026.",
            "Ramírez, S. 2024. \"FastAPI — Modern, Fast Web Framework for Building APIs with Python\". https://fastapi.tiangolo.com, Son erişim tarihi: 21 Aralık 2026.",
            "Resmî Gazete. 2016. \"6698 Sayılı Kişisel Verilerin Korunması Kanunu (Sayı: 29677)\". https://www.mevzuat.gov.tr/mevzuat?MevzuatNo=6698&MevzuatTur=1&MevzuatTertip=5, Son erişim tarihi: 21 Aralık 2026.",
            "Schweter, S. 2020. \"BERTurk — BERT models for Turkish\", Zenodo. DOI: 10.5281/zenodo.3770924.",
            "Streamlit Inc. 2024. \"Streamlit — Faster Way to Build and Share Data Apps\". https://streamlit.io, Son erişim tarihi: 21 Aralık 2026.",
            "Sweeney, L. 2002. \"k-Anonymity: A Model for Protecting Privacy\", International Journal of Uncertainty, Fuzziness and Knowledge-Based Systems, 10(5), 557–570.",
            "Türkiye Cumhuriyeti Cumhurbaşkanlığı Strateji ve Bütçe Başkanlığı. 2023. \"On İkinci Kalkınma Planı (2024–2028)\". Ankara.",
            "Türkiye Cumhuriyeti Sanayi ve Teknoloji Bakanlığı. 2025. \"2030 Sanayi ve Teknoloji Stratejisi\". Ankara.",
            "Yıldırım, S. 2020. \"Turkish Named Entity Recognition Model (savasy/bert-base-turkish-ner-cased)\". HuggingFace Model Hub: https://huggingface.co/savasy/bert-base-turkish-ner-cased, Son erişim tarihi: 21 Aralık 2026.",
            "Zaratiana, U., Tomeh, N., Holat, P., Charnois, T. 2024. \"GLiNER: Generalist Model for Named Entity Recognition using Bidirectional Transformer\", Proceedings of NAACL 2024, 5364–5376. Model: urchade/gliner_multi_pii-v1.",
        ]
    )

    total_pages = pdf.finalize_and_save(OUTPUT_PDF)
    size_kb = os.path.getsize(OUTPUT_PDF) / 1024.0
    print(f"Resmî 2209-A PDF oluşturuldu: {OUTPUT_PDF} ({total_pages} sayfa, {size_kb:.1f} KB)")


if __name__ == "__main__":
    generate_pdf()
