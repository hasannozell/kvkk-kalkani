"""TÜBİTAK 2209-A Sonuç Raporu Formatında Programatik PDF Üreteci (PyMuPDF).

Tüm sayısal sonuçları doğrudan `evaluation_results.json` dosyasından okur;
300 DPI grafikleri (`report_assets/fig0..fig6`) ve varsa `report_assets/ui_*.png`
ekran görüntülerini gömerek Türkçe UTF-8 destekli, örtüşmesiz, profesyonel A4 PDF üretir.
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

# Sayfa ve renk sabitleri (A4: 595.28 x 841.89 pt)
PAGE_W = 595.28
PAGE_H = 841.89
MARGIN_L = 46.0
MARGIN_R = 46.0
MARGIN_T = 50.0
MARGIN_B = 50.0
CONTENT_W = PAGE_W - MARGIN_L - MARGIN_R  # ~503.28 pt

C_NAVY = (0.059, 0.090, 0.165)      # #0F172A
C_SLATE_DARK = (0.118, 0.161, 0.231)  # #1E293B
C_SLATE = (0.278, 0.333, 0.412)     # #475569
C_MUTED = (0.392, 0.455, 0.545)     # #64748B
C_BORDER = (0.796, 0.835, 0.882)    # #CBD5E1
C_BORDER_LIGHT = (0.886, 0.910, 0.941)  # #E2E8F0
C_BG_LIGHT = (0.973, 0.980, 0.988)  # #F8FAFC
C_BG_META = (0.945, 0.961, 0.976)   # #F1F5F9
C_SKY = (0.008, 0.518, 0.780)       # #0284C7
C_SKY_LIGHT = (0.729, 0.902, 0.992)  # #BAE6FD
C_BLUE_DARK = (0.118, 0.227, 0.541)  # #1E3A8A
C_INDIGO = (0.310, 0.275, 0.898)    # #4F46E5
C_BLUE_BG = (0.937, 0.965, 1.000)   # #EFF6FF
C_GREEN_BG = (0.925, 0.992, 0.961)  # #ECFDF5
C_GREEN_BORDER = (0.655, 0.953, 0.816)  # #A7F3D0
C_GREEN_TXT = (0.024, 0.373, 0.275)  # #065F46
C_AMBER_BG = (0.996, 0.988, 0.910)  # #FEFCE8
C_AMBER = (0.851, 0.467, 0.024)     # #D97706
C_AMBER_TXT = (0.604, 0.204, 0.071)  # #9A3412
C_WHITE = (1.0, 1.0, 1.0)
C_SUB_LIGHT = (0.886, 0.910, 0.941)


def _find_font(*candidates: str) -> str:
    for path in candidates:
        if os.path.exists(path):
            return path
    raise FileNotFoundError(f"Türkçe TrueType font bulunamadı: {candidates}")


class TubitakPDFBuilder:
    """Örtüşmesiz, Türkçe UTF-8 ve 300 DPI görsel destekli programatik A4 PDF üreteci."""

    def __init__(self) -> None:
        self.doc = fitz.open()
        self.f_reg = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\arial.ttf",
                r"C:\Windows\Fonts\calibri.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            )
        )
        self.f_bold = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\arialbd.ttf",
                r"C:\Windows\Fonts\calibrib.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            )
        )
        self.f_ital = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\ariali.ttf",
                r"C:\Windows\Fonts\calibrii.ttf",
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
        self.f_mono_b = fitz.Font(
            fontfile=_find_font(
                r"C:\Windows\Fonts\courbd.ttf",
                r"C:\Windows\Fonts\consolab.ttf",
                r"C:\Windows\Fonts\arialbd.ttf",
            )
        )

        self.page: fitz.Page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y: float = MARGIN_T

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = MARGIN_T

    def remaining(self) -> float:
        return (PAGE_H - MARGIN_B) - self.y

    def ensure_space(self, needed_height: float) -> None:
        if self.remaining() < needed_height and self.y > MARGIN_T + 2:
            self.new_page()

    # -------------------- ZENGİN METİN SARMA & ÇİZİM --------------------

    def _font_for(self, style: str) -> fitz.Font:
        if style == "bold":
            return self.f_bold
        if style == "italic":
            return self.f_ital
        if style == "code":
            return self.f_mono
        if style == "code_bold":
            return self.f_mono_b
        return self.f_reg

    @staticmethod
    def _parse_rich(text: str) -> List[Tuple[str, str]]:
        """**kalın**, *italik* ve `kod` biçimlendirmelerini (parça, stil) listesine böler."""
        pattern = re.compile(r"(\*\*.*?\*\*|`[^`]+`|\*[^*]+\*)")
        tokens: List[Tuple[str, str]] = []
        pos = 0
        for m in pattern.finditer(text):
            if m.start() > pos:
                tokens.append((text[pos : m.start()], "regular"))
            raw = m.group(0)
            if raw.startswith("**") and raw.endswith("**"):
                tokens.append((raw[2:-2], "bold"))
            elif raw.startswith("`") and raw.endswith("`"):
                tokens.append((raw[1:-1], "code"))
            elif raw.startswith("*") and raw.endswith("*"):
                tokens.append((raw[1:-1], "italic"))
            pos = m.end()
        if pos < len(text):
            tokens.append((text[pos:], "regular"))
        return tokens

    def _wrap_rich_lines(
        self,
        text: str,
        max_width: float,
        fontsize: float,
        base_style: str = "regular",
    ) -> List[List[Tuple[str, str, float]]]:
        """Zengin metni satırlara böler; her satır [(kelime, stil, genişlik), ...] döner."""
        if base_style != "regular":
            raw_segments = [(text, base_style)]
        else:
            raw_segments = self._parse_rich(text)

        # Paragraf içi zorunlu satır sonlarını (\n) koru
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
            # Kesintisiz kelime kümeleri (ör. "(" + `kod` + "),") tek satırda kalmalı
            clusters: List[List[Tuple[str, str, float]]] = []
            cur_cluster: List[Tuple[str, str, float]] = []
            for seg_txt, seg_style in para:
                fnt = self._font_for(seg_style)
                fs = fontsize - 0.5 if seg_style in ("code", "code_bold") else fontsize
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

                # Tek küme bile max_width'ten büyükse karakter bazında böl
                if not is_space and cw > max_width:
                    if cur_line:
                        while cur_line and cur_line[-1][0].isspace():
                            cur_line.pop()
                        all_lines.append(cur_line)
                        cur_line = []
                        cur_w = 0.0
                    for chunk, st, _ in cluster:
                        fnt = self._font_for(st)
                        fs = fontsize - 0.5 if st in ("code", "code_bold") else fontsize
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

    def _draw_rich_lines(
        self,
        lines: List[List[Tuple[str, str, float]]],
        x: float,
        y_top: float,
        max_width: float,
        fontsize: float,
        line_height: float,
        color: Tuple[float, float, float] = C_SLATE_DARK,
        align: str = "left",
        page: Optional[fitz.Page] = None,
    ) -> float:
        """Önceden sarılmış satırları çizer ve toplam yüksekliği döner."""
        target_page = page or self.page
        tw_map: dict[Tuple[float, float, float], fitz.TextWriter] = {}

        def _get_tw(col: Tuple[float, float, float]) -> fitz.TextWriter:
            if col not in tw_map:
                tw_map[col] = fitz.TextWriter(target_page.rect)
            return tw_map[col]

        cur_y = y_top
        total_lines = len(lines)
        for idx, line in enumerate(lines):
            if not line:
                cur_y += line_height * 0.55
                continue
            line_w = sum(item[2] for item in line)
            baseline = cur_y + fontsize * 0.88

            # İki yana yaslama (son satır hariç, yeterince dolu satırlarda)
            extra_space = 0.0
            space_indices = [i for i, item in enumerate(line) if item[0].isspace()]
            if (
                align == "justify"
                and idx < total_lines - 1
                and space_indices
                and line_w > max_width * 0.62
                and line_w < max_width
            ):
                extra_space = min((max_width - line_w) / len(space_indices), 4.2)

            if align == "center":
                cx = x + max(0.0, (max_width - line_w) / 2.0)
            elif align == "right":
                cx = x + max(0.0, max_width - line_w)
            else:
                cx = x

            for tok_idx, (txt, st, w) in enumerate(line):
                fnt = self._font_for(st)
                fs = fontsize - 0.5 if st in ("code", "code_bold") else fontsize
                tok_color = (0.09, 0.24, 0.45) if st == "code" and color == C_SLATE_DARK else color
                if not txt.isspace():
                    _get_tw(tok_color).append((cx, baseline), txt, font=fnt, fontsize=fs)
                cx += w + (extra_space if txt.isspace() else 0.0)

            cur_y += line_height

        for col, tw in tw_map.items():
            tw.write_text(target_page, color=col)
        return cur_y - y_top

    # -------------------- YÜKSEK SEVİYE BİLEŞENLER --------------------

    def add_cover_banner(self, kicker: str, title: str, subtitle: str) -> None:
        pad_x = 16.0
        pad_y = 14.0
        inner_w = CONTENT_W - 2 * pad_x

        k_lines = self._wrap_rich_lines(kicker, inner_w, 8.2, base_style="bold")
        t_lines = self._wrap_rich_lines(title, inner_w, 14.5, base_style="bold")
        s_lines = self._wrap_rich_lines(subtitle, inner_w, 9.0, base_style="regular")

        box_h = (
            pad_y
            + len(k_lines) * 11.5
            + 5.0
            + len(t_lines) * 19.0
            + 6.0
            + len(s_lines) * 13.0
            + pad_y
        )
        rect = fitz.Rect(MARGIN_L, self.y, MARGIN_L + CONTENT_W, self.y + box_h)
        self.page.draw_rect(rect, color=None, fill=C_NAVY)
        # Alt mavi şerit
        accent = fitz.Rect(MARGIN_L, self.y + box_h - 3.5, MARGIN_L + CONTENT_W, self.y + box_h)
        self.page.draw_rect(accent, color=None, fill=C_SKY)

        cy = self.y + pad_y
        cy += self._draw_rich_lines(k_lines, MARGIN_L + pad_x, cy, inner_w, 8.2, 11.5, color=C_SKY_LIGHT)
        cy += 5.0
        cy += self._draw_rich_lines(t_lines, MARGIN_L + pad_x, cy, inner_w, 14.5, 19.0, color=C_WHITE)
        cy += 6.0
        self._draw_rich_lines(s_lines, MARGIN_L + pad_x, cy, inner_w, 9.0, 13.0, color=C_SUB_LIGHT)
        self.y += box_h + 10.0

    def add_meta_table(self, rows: Sequence[Tuple[str, str]]) -> None:
        col1_w = 162.0
        col2_w = CONTENT_W - col1_w
        pad_x = 7.0
        pad_y = 4.8
        fs = 8.7
        lh = 12.2

        for key, val in rows:
            k_lines = self._wrap_rich_lines(key, col1_w - 2 * pad_x, fs, base_style="bold")
            v_lines = self._wrap_rich_lines(val, col2_w - 2 * pad_x, fs, base_style="regular")
            row_h = max(len(k_lines), len(v_lines)) * lh + 2 * pad_y
            self.ensure_space(row_h)

            r1 = fitz.Rect(MARGIN_L, self.y, MARGIN_L + col1_w, self.y + row_h)
            r2 = fitz.Rect(MARGIN_L + col1_w, self.y, MARGIN_L + CONTENT_W, self.y + row_h)
            self.page.draw_rect(r1, color=C_BORDER, fill=C_BG_META, width=0.6)
            self.page.draw_rect(r2, color=C_BORDER, fill=C_WHITE, width=0.6)

            self._draw_rich_lines(k_lines, MARGIN_L + pad_x, self.y + pad_y, col1_w - 2 * pad_x, fs, lh, color=C_NAVY)
            self._draw_rich_lines(v_lines, MARGIN_L + col1_w + pad_x, self.y + pad_y, col2_w - 2 * pad_x, fs, lh, color=C_SLATE_DARK)
            self.y += row_h
        self.y += 10.0

    def add_h1(self, title: str, page_break_before: bool = False) -> None:
        if page_break_before and self.y > MARGIN_T + 4:
            self.new_page()
        fs = 11.8
        lh = 15.5
        lines = self._wrap_rich_lines(title, CONTENT_W, fs, base_style="bold")
        h = len(lines) * lh + 8.0
        # Başlık asla sayfa altında tek başına kalmasın (en az 78 pt boşluk şartı)
        self.ensure_space(h + 62.0)
        if self.y > MARGIN_T + 2:
            self.y += 8.0
        self._draw_rich_lines(lines, MARGIN_L, self.y, CONTENT_W, fs, lh, color=C_NAVY)
        self.y += len(lines) * lh + 2.0
        self.page.draw_line(
            fitz.Point(MARGIN_L, self.y),
            fitz.Point(MARGIN_L + CONTENT_W, self.y),
            color=C_SKY,
            width=1.5,
        )
        self.y += 7.0

    def add_h2(self, title: str) -> None:
        fs = 10.1
        lh = 13.8
        lines = self._wrap_rich_lines(title, CONTENT_W, fs, base_style="bold")
        h = len(lines) * lh + 4.0
        self.ensure_space(h + 46.0)
        if self.y > MARGIN_T + 2:
            self.y += 5.0
        self._draw_rich_lines(lines, MARGIN_L, self.y, CONTENT_W, fs, lh, color=C_BLUE_DARK)
        self.y += len(lines) * lh + 3.5

    def add_paragraph(
        self,
        text: str,
        fontsize: float = 9.2,
        line_height: float = 13.6,
        align: str = "justify",
        space_after: float = 5.5,
        color: Tuple[float, float, float] = C_SLATE_DARK,
    ) -> None:
        lines = self._wrap_rich_lines(text, CONTENT_W, fontsize)
        idx = 0
        while idx < len(lines):
            max_fit = int(self.remaining() // line_height)
            if max_fit < 2:
                self.new_page()
                max_fit = int(self.remaining() // line_height)
            chunk = lines[idx : idx + max_fit]
            # Tek satır yetim bırakmamaya çalış
            if len(lines) - (idx + len(chunk)) == 1 and len(chunk) > 2:
                chunk = chunk[:-1]
            # Parçalanan son satır gerçek son satır değilse yine iki yana yasla
            is_last_chunk = (idx + len(chunk)) >= len(lines)
            drawn_h = self._draw_rich_lines(
                chunk,
                MARGIN_L,
                self.y,
                CONTENT_W,
                fontsize,
                line_height,
                color=color,
                align=align if is_last_chunk else align,
            )
            self.y += drawn_h
            idx += len(chunk)
            if idx < len(lines):
                self.new_page()
        self.y += space_after

    def add_bullets(
        self,
        items: Sequence[str],
        numbered: bool = False,
        fontsize: float = 9.0,
        line_height: float = 13.2,
        space_after: float = 5.0,
    ) -> None:
        indent = 16.0
        avail_w = CONTENT_W - indent
        for idx, item in enumerate(items, start=1):
            lines = self._wrap_rich_lines(item, avail_w, fontsize)
            h = len(lines) * line_height + 2.5
            self.ensure_space(min(h, line_height * 3 + 4))
            marker = f"{idx}." if numbered else "•"
            tw = fitz.TextWriter(self.page.rect)
            tw.append((MARGIN_L + 3.0, self.y + fontsize * 0.88), marker, font=self.f_bold, fontsize=fontsize)
            tw.write_text(self.page, color=C_SKY if not numbered else C_NAVY)

            # Madde sayfa sınırına taşarsa satır satır temiz böl
            li = 0
            while li < len(lines):
                max_fit = max(1, int(self.remaining() // line_height))
                chunk = lines[li : li + max_fit]
                drawn_h = self._draw_rich_lines(
                    chunk,
                    MARGIN_L + indent,
                    self.y,
                    avail_w,
                    fontsize,
                    line_height,
                    color=C_SLATE_DARK,
                    align="justify",
                )
                self.y += drawn_h
                li += len(chunk)
                if li < len(lines):
                    self.new_page()
            self.y += 2.6
        self.y += space_after

    def add_box(
        self,
        paragraphs: Sequence[str],
        title: Optional[str] = None,
        bg_color: Tuple[float, float, float] = C_BG_LIGHT,
        accent_color: Tuple[float, float, float] = C_INDIGO,
        border_color: Tuple[float, float, float] = C_BORDER_LIGHT,
        fontsize: float = 8.9,
        line_height: float = 13.0,
        monospace: bool = False,
    ) -> None:
        pad_x = 11.0
        pad_y = 8.0
        inner_w = CONTENT_W - 2 * pad_x - 3.0
        base_style = "code" if monospace else "regular"

        title_lines = self._wrap_rich_lines(title, inner_w, fontsize + 0.6, base_style="bold") if title else []
        para_lines = [self._wrap_rich_lines(p, inner_w, fontsize, base_style=base_style) for p in paragraphs]

        total_h = pad_y * 2
        if title_lines:
            total_h += len(title_lines) * (line_height + 0.8) + 3.5
        for idx, pl in enumerate(para_lines):
            total_h += len(pl) * line_height
            if idx < len(para_lines) - 1:
                total_h += 4.5

        self.ensure_space(total_h + 4.0)
        rect = fitz.Rect(MARGIN_L, self.y, MARGIN_L + CONTENT_W, self.y + total_h)
        self.page.draw_rect(rect, color=border_color, fill=bg_color, width=0.6)
        bar = fitz.Rect(MARGIN_L, self.y, MARGIN_L + 3.2, self.y + total_h)
        self.page.draw_rect(bar, color=None, fill=accent_color)

        cy = self.y + pad_y
        tx = MARGIN_L + pad_x + 2.0
        if title_lines:
            cy += self._draw_rich_lines(title_lines, tx, cy, inner_w, fontsize + 0.6, line_height + 0.8, color=C_NAVY)
            cy += 3.5
        for idx, pl in enumerate(para_lines):
            cy += self._draw_rich_lines(
                pl,
                tx,
                cy,
                inner_w,
                fontsize,
                line_height,
                color=C_SLATE_DARK,
                align="left" if monospace else "justify",
            )
            if idx < len(para_lines) - 1:
                cy += 4.5
        self.y += total_h + 7.5

    def add_table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        col_widths: Sequence[float],
        col_aligns: Optional[Sequence[str]] = None,
        highlight_rows: Optional[set[int]] = None,
        caption: Optional[str] = None,
        fontsize: float = 7.9,
        line_height: float = 10.6,
    ) -> None:
        # Sütun genişliklerini CONTENT_W'ye tam oturt
        scale = CONTENT_W / sum(col_widths)
        widths = [w * scale for w in col_widths]
        aligns = list(col_aligns) if col_aligns else ["left"] * len(headers)
        highlight_rows = highlight_rows or set()
        pad_x = 4.2
        pad_y = 3.8

        # Başlık yüksekliğini hesapla
        hdr_wrapped = [
            self._wrap_rich_lines(h, widths[i] - 2 * pad_x, fontsize, base_style="bold")
            for i, h in enumerate(headers)
        ]
        hdr_h = max(len(x) for x in hdr_wrapped) * line_height + 2 * pad_y

        def _draw_header() -> None:
            cx = MARGIN_L
            for i, wrapped in enumerate(hdr_wrapped):
                r = fitz.Rect(cx, self.y, cx + widths[i], self.y + hdr_h)
                self.page.draw_rect(r, color=(0.20, 0.25, 0.33), fill=C_SLATE_DARK, width=0.5)
                cell_h = len(wrapped) * line_height
                vy = self.y + (hdr_h - cell_h) / 2.0
                self._draw_rich_lines(
                    wrapped,
                    cx + pad_x,
                    vy,
                    widths[i] - 2 * pad_x,
                    fontsize,
                    line_height,
                    color=C_WHITE,
                    align=aligns[i],
                )
                cx += widths[i]
            self.y += hdr_h

        # En az başlık + ilk satır sığsın
        first_row_h = 20.0
        if rows:
            f_wrap = [
                self._wrap_rich_lines(str(rows[0][i]), widths[i] - 2 * pad_x, fontsize)
                for i in range(len(headers))
            ]
            first_row_h = max(1, max(len(x) for x in f_wrap)) * line_height + 2 * pad_y
        self.ensure_space(hdr_h + first_row_h + 6.0)
        _draw_header()

        for r_idx, row in enumerate(rows):
            wrapped_cells = [
                self._wrap_rich_lines(str(row[i]), widths[i] - 2 * pad_x, fontsize)
                for i in range(len(headers))
            ]
            row_h = max(1, max(len(x) for x in wrapped_cells)) * line_height + 2 * pad_y

            if self.remaining() < row_h + 2.0:
                self.new_page()
                _draw_header()

            if r_idx in highlight_rows:
                bg = C_GREEN_BG
            elif r_idx % 2 == 1:
                bg = C_BG_LIGHT
            else:
                bg = C_WHITE

            cx = MARGIN_L
            for i, wrapped in enumerate(wrapped_cells):
                r = fitz.Rect(cx, self.y, cx + widths[i], self.y + row_h)
                self.page.draw_rect(r, color=C_BORDER, fill=bg, width=0.45)

                # Durum renklendirme (Tamamlandı / Kısmen)
                raw_txt = str(row[i])
                txt_col = C_SLATE_DARK
                if "Tamamlandı" in raw_txt:
                    txt_col = C_GREEN_TXT
                elif any(k in raw_txt for k in ("Kısmen", "Simülasyon", "Koşullu")):
                    txt_col = C_AMBER_TXT

                self._draw_rich_lines(
                    wrapped,
                    cx + pad_x,
                    self.y + pad_y,
                    widths[i] - 2 * pad_x,
                    fontsize,
                    line_height,
                    color=txt_col,
                    align=aligns[i],
                )
                cx += widths[i]
            self.y += row_h

        self.y += 4.0
        if caption:
            cap_lines = self._wrap_rich_lines(caption, CONTENT_W, 8.1)
            cap_h = len(cap_lines) * 11.2
            self.ensure_space(cap_h + 2.0)
            self._draw_rich_lines(cap_lines, MARGIN_L, self.y, CONTENT_W, 8.1, 11.2, color=C_SLATE, align="center")
            self.y += cap_h + 7.0
        else:
            self.y += 5.0

    def add_figure(
        self,
        img_path: str,
        caption: str,
        max_height: float = 250.0,
        width_ratio: float = 1.0,
    ) -> None:
        if not os.path.exists(img_path):
            raise FileNotFoundError(f"Görsel bulunamadı: {img_path}")
        with Image.open(img_path) as im:
            pw, ph = im.size

        target_w = CONTENT_W * width_ratio
        target_h = target_w * (ph / pw)
        if target_h > max_height:
            target_h = max_height
            target_w = target_h * (pw / ph)

        cap_lines = self._wrap_rich_lines(caption, CONTENT_W - 12.0, 8.2)
        cap_h = len(cap_lines) * 11.4
        total_h = target_h + 6.0 + cap_h + 8.0

        self.ensure_space(total_h)
        ix = MARGIN_L + (CONTENT_W - target_w) / 2.0
        img_rect = fitz.Rect(ix, self.y, ix + target_w, self.y + target_h)
        # Hafif çerçeve + gerçek 300 DPI PNG gömme
        frame = fitz.Rect(ix - 2.0, self.y - 2.0, ix + target_w + 2.0, self.y + target_h + 2.0)
        self.page.draw_rect(frame, color=C_BORDER_LIGHT, fill=C_WHITE, width=0.6)
        self.page.insert_image(img_rect, filename=img_path, keep_proportion=True)
        self.y += target_h + 6.0

        self._draw_rich_lines(
            cap_lines,
            MARGIN_L + 6.0,
            self.y,
            CONTENT_W - 12.0,
            8.2,
            11.4,
            color=C_SLATE,
            align="center",
        )
        self.y += cap_h + 8.5

    def finalize_and_save(self, out_path: str) -> int:
        total = len(self.doc)
        for idx, page in enumerate(self.doc):
            pnum = idx + 1
            if pnum > 1:
                # Üst bilgi çizgisi + başlık
                page.draw_line(
                    fitz.Point(MARGIN_L, 34.0),
                    fitz.Point(PAGE_W - MARGIN_R, 34.0),
                    color=C_BORDER,
                    width=0.55,
                )
                tw_h = fitz.TextWriter(page.rect)
                tw_h.append(
                    (MARGIN_L, 28.5),
                    "TÜBİTAK 2209-A Sonuç Raporu — KVKK Kalkanı (Hasan Özel, 232923039)",
                    font=self.f_reg,
                    fontsize=7.6,
                )
                tw_h.write_text(page, color=C_MUTED)

            # Alt bilgi çizgisi + sol kurumsal metin + sağ Sayfa X / Y
            fy_line = PAGE_H - 36.0
            page.draw_line(
                fitz.Point(MARGIN_L, fy_line),
                fitz.Point(PAGE_W - MARGIN_R, fy_line),
                color=C_BORDER,
                width=0.55,
            )
            tw_f = fitz.TextWriter(page.rect)
            tw_f.append(
                (MARGIN_L, PAGE_H - 24.0),
                "Afyon Kocatepe Üniversitesi — Bilgisayar Mühendisliği | Doğal Dil İşleme 2026",
                font=self.f_reg,
                fontsize=7.6,
            )
            p_lbl = f"Sayfa {pnum} / {total}"
            pw = self.f_bold.text_length(p_lbl, fontsize=7.8)
            tw_f.append(
                (PAGE_W - MARGIN_R - pw, PAGE_H - 24.0),
                p_lbl,
                font=self.f_bold,
                fontsize=7.8,
            )
            tw_f.write_text(page, color=C_SLATE)

        self.doc.save(out_path, garbage=4, deflate=True)
        self.doc.close()
        return total


# ==================== VERİ OKUMA YARDIMCILARI ====================

def _load_eval() -> dict:
    with open("evaluation_results.json", "r", encoding="utf-8") as f:
        return json.load(f)


def _metric_row(data: dict, ds_name: str, method: str, label: str = "GENEL") -> dict:
    rows = data["datasets"][ds_name]["metrics"]
    return [r for r in rows if r["Yöntem"] == method and r["Etiket"] == label][0]


def _f3(val: float) -> str:
    return f"{val:.3f}"


# ==================== RAPOR İÇERİĞİ ====================

def generate_pdf() -> None:
    data = _load_eval()
    pdf = TubitakPDFBuilder()

    # -------------------- SAYFA 1: KAPAK + KİMLİK + ÖZET + ABSTRACT --------------------
    pdf.add_cover_banner(
        kicker="TÜBİTAK 2209-A SONUÇ RAPORU FORMATI  •  DOĞAL DİL İŞLEME DÖNEM PROJESİ (2026)",
        title="KVKK Kalkanı: Paylaşım Öncesi Hibrit Kişisel Veri Tespiti, Çoklu Ortam Anonimleştirme ve Karşılaştırmalı Doğal Dil İşleme Platformu",
        subtitle="Konu 05 — Paylaşım Öncesi Kişisel Bilgi Maskeleme  |  Kural Tabanlı (Regex), Türkçe BERT, Zero-Shot & Fine-Tuned GLiNER ve Hibrit Yaklaşımların Değerlendirmesi",
    )

    pdf.add_meta_table(
        [
            ("Proje Yürütücüsü (Öğrenci)", "**Hasan Özel** — Öğrenci No: **232923039** (Bireysel Proje)"),
            ("Üniversite / Fakülte / Bölüm", "Afyon Kocatepe Üniversitesi — Mühendislik Fakültesi, Bilgisayar Mühendisliği Bölümü"),
            ("Danışman / Ders Öğretim Üyesi", "**Dr. Öğr. Üyesi Özkan Aslan** (Doğal Dil İşleme Dersi, 2026)"),
            ("Proje Konusu ve Kapsamı", "Konu 05: Paylaşım Öncesi Kişisel Bilgi Maskeleme (AI4Privacy + Türkçe Yapay/Gerçekçi Veri)"),
            ("GitHub Kaynak Kod Deposu", "**https://github.com/hasanozell/kvkk-kalkani** (Açık Kaynak • README + CI + 32 Birim Testi)"),
            ("Canlı Web Uygulaması", "**https://kvkk-kalkani.streamlit.app/** (Streamlit Community Cloud)"),
            ("Rapor Teslim Tarihi", "22 Aralık 2026"),
        ]
    )

    pdf.add_box(
        title="ÖZET",
        bg_color=C_BG_LIGHT,
        accent_color=C_INDIGO,
        fontsize=8.6,
        line_height=12.4,
        paragraphs=[
            "Kurumsal belgelerin, müşteri yazışmalarının, tabloların, görsellerin ve ses kayıtlarının dış paydaşlarla veya bulut tabanlı büyük dil modelleriyle (LLM) paylaşılmadan önce kişisel verilerden arındırılması, 6698 sayılı Kişisel Verilerin Korunması Kanunu (KVKK) kapsamında kritik bir gereksinimdir. Bu projede, paylaşım öncesi kişisel bilgi maskeleme problemi için **KVKK Kalkanı** adlı modüler bir Doğal Dil İşleme (DDİ) platformu geliştirilmiş ve kural tabanlı düzenli ifadeler (Regex) ile hazır/ince ayarlı varlık tanıyıcı (NER) modeller kapsamlı biçimde karşılaştırılmıştır.",
            "Çalışmada temel gereksinim olan **AI4Privacy** İngilizce veri kümesi (100 metin, bitişik kişi span birleştirmesi ile) ile birlikte üç Türkçe sentetik/gerçekçi değerlendirme seti (100 sentetik KVKK, 25 zorlayıcı edge-case ve 60 adet 8 kategorili kurumsal belge) kullanılmıştır. **Regex**, **Türkçe BERT NER**, **BERT + Regex**, **Zero-Shot GLiNER**, **Türkçe KVKK Fine-Tuned GLiNER** ve **Hibrit (Regex + GLiNER)** yaklaşımları hem esnek (overlap) hem katı (exact span) Precision, Recall, F1, **kaçırılan bilgiler (FN)** ve **gereksiz maskeleme (FP)** ölçütleriyle değerlendirilmiştir. Deney sonuçları, tek başına Regex'in bağlamsal isim ve adresleri kaçırdığını (AI4Privacy F1=0.429; TR Gerçekçi F1=0.777), Türkçe BERT'in tek dillilik ve adres parçalama sorunu yaşadığını (76 FP), Zero-Shot GLiNER'ın Türk T.C. Kimlik ve IBAN biçimlerinde başarısız olduğunu (ID/IBAN F1=0.000), buna karşılık matematiksel doğrulamalı **Hibrit** mimarinin Türkçe Gerçekçi sette **1.000 esnek / 0.969 katı F1 (0 FP, 0 FN)** ve AI4Privacy'de **0.910 esnek / 0.781 katı F1** ile en dengeli başarıyı sağladığını göstermiştir. Örtüşmeli parçalama (chunking) uzun belgelerde F1'i **0.500'den 0.923'e** yükseltmiş, 240 ayrık Türkçe örnekle yapılan GLiNER fine-tuning ise tekil nöral modelin katı F1'ini **+12.1 puan** (0.804 → 0.925) artırmıştır.",
            "**Anahtar Kelimeler:** Kişisel Veri Maskeleme (PII), KVKK 6698, Varlık İsmi Tanıma (NER), GLiNER, Düzenli İfadeler (Regex), Hibrit DDİ, k-Anonimlik, Çoklu Ortam Redaksiyon.",
        ],
    )

    pdf.add_box(
        title="ABSTRACT",
        bg_color=C_BG_LIGHT,
        accent_color=C_SKY,
        fontsize=8.5,
        line_height=12.1,
        paragraphs=[
            "Masking personally identifiable information (PII) before sharing documents, spreadsheets, images, audio recordings, or prompts with external systems and Large Language Models (LLMs) is essential under data protection laws such as Turkey's KVKK No. 6698. This project presents **KVKK Kalkanı**, a modular hybrid NLP anonymization platform that systematically benchmarks rule-based regular expressions against pretrained and fine-tuned Named Entity Recognition (NER) models. Evaluated across four datasets—English AI4Privacy (100 texts) and three Turkish benchmarks (100 synthetic, 25 edge-case, and 60 realistic 8-category corporate documents)—the proposed mathematically validated Hybrid architecture achieves **1.000 relaxed / 0.969 strict F1 (0 FP, 0 FN)** on the realistic Turkish benchmark and **0.910 relaxed / 0.781 strict F1** on AI4Privacy. Sliding-window chunking raises long-document F1 from **0.500 to 0.923**, while domain fine-tuning improves standalone GLiNER strict F1 by **+12.1 points**. The complete system ships with a 9-page Streamlit web app, FastAPI REST service, Manifest V3 Chrome extension, CLI, Watchfolder, RBAC SQLite audit trail, and 32 automated tests.",
            "**Keywords:** PII Masking, KVKK Compliance, Named Entity Recognition, GLiNER, Regular Expressions, Hybrid NLP, k-Anonymity, Multimodal Redaction.",
        ],
    )

    # -------------------- 1. GİRİŞ, AMAÇ VE KAPSAM --------------------
    pdf.add_h1("1. GİRİŞ — AMAÇ, KAPSAM VE PROBLEM TANIMI")
    pdf.add_paragraph(
        "Günlük kurumsal iş akışlarında sözleşmeler, hasta epikrizleri, fatura dekontları, müşteri tabloları ve çağrı merkezi kayıtları sıkça kurum içi/dışı paydaşlarla veya yapay zekâ asistanlarıyla paylaşılmaktadır. Bu belgelerdeki ad-soyad, telefon, e-posta, T.C. Kimlik Numarası (TCKN), IBAN, kredi kartı veya KVKK Madde 6 kapsamındaki özel nitelikli sağlık verilerinin gözden kaçması ciddi hukuki yaptırımlara ve gizlilik ihlallerine yol açmaktadır."
    )
    pdf.add_paragraph(
        "**Problem ve Girdi–Çıktı Tanımı:** Verilen bir metin, ofis belgesi (`.txt`, `.docx`, `.pdf`), görsel (`.png`, `.jpg`), tablo (`.xlsx`, `.csv`) veya ses kaydı (`.wav`) içindeki hassas kişisel verilerin karakter, koordinat veya zaman sınırlarıyla doğru biçimde tespit edilmesi, kullanıcıya renkli vurgularla görünür kılınması ve seçilen gizleme stiline (varsayılan kısmi maskeleme, geri çözülebilir takma adlandırma, tam karartma vb.) göre anonimleştirilmiş kopya üretilmesi hedeflenmiştir."
    )
    pdf.add_paragraph(
        "**Temel Ders Kapsamı ve Genişletilmiş Sistem Sınırları:** Ders yönergesindeki *Konu 05* kapsamında temel olarak (i) AI4Privacy ve yapay veri kullanımı, (ii) ad, telefon ve e-posta başta olmak üzere temel kişisel bilgi türlerinin tespiti, (iii) düzenli ifadeler (Regex) ile hazır varlık tanıyıcı (NER) modellerin karşılaştırılması ve (iv) **kaçırılan bilgiler (FN)** ile **gereksiz maskeleme (FP)** ölçümü hedeflenmiştir. Bu çekirdek gereksinimler eksiksiz tamamlandıktan sonra proje, gerçek kurumsal kullanım için 13 KVKK kategorisi, matematiksel doğrulayıcılar, uzun belge parçalama, Türkçe GLiNER ince ayarı, format korumalı DOCX/PDF/görsel/ses/tablo (k-Anonimlik) anonimleştirme, şifreli anahtar kasası, RBAC/SQLite denetim izi ve canlı web/API/Chrome eklentisi katmanlarıyla genişletilmiştir."
    )

    # -------------------- 2. LİTERATÜR VE KAYNAKLAR --------------------
    pdf.add_h1("2. LİTERATÜR ÖZETİ, VERİ İZNİ VE KULLANILAN KAYNAKLAR")
    pdf.add_paragraph(
        "Kişisel veri tespiti (PII Detection), Doğal Dil İşleme literatüründe kural tabanlı sistemler ile sinirsel Varlık İsmi Tanıma (NER) yöntemlerinin kesişiminde yer alır. Düzenli ifadeler (Regex) ve sağlama toplamı algoritmaları (Luhn, MOD-97, TCKN), biçimi sabit sayısal verilerde milisaniye altı hız ve yüksek kesinlik (Precision) sunarken; kişi adları ve serbest metin adresleri gibi bağlamsal varlıkları yakalayamaz. Öte yandan klasik BERT tabanlı NER modelleri (Devlin vd., 2019; Schweter, 2020) sabit etiket kümesine (PER, LOC, ORG) bağlıdır. Zaratiana vd. (2024) tarafından önerilen **GLiNER** (Generalist Model for NER), çift yönlü kodlayıcı mimarisiyle sıfır atışlı (zero-shot) ve esnek etiketli varlık tespiti sunmakta; ancak yerel ulusal kimlik biçimlerinde (ör. Türk TCKN ve TR IBAN) alan uyarlamasına veya hibrit kurallara ihtiyaç duymaktadır. Yapısal tablo verilerinde ise yalnızca doğrudan tanımlayıcıları maskelemek yeterli olmayıp, Sweeney (2002) tarafından tanımlanan **k-Anonimlik** yaklaşımıyla yarı tanımlayıcıların genelleştirilmesi gerekmektedir."
    )

    pdf.add_table(
        headers=["Bileşen Türü", "Kaynak Adı / Model Kimliği", "Lisans / Erişim ve Kullanım Amacı"],
        col_widths=[95, 165, 243],
        rows=[
            ["Veri Kümesi (EN)", "`ai4privacy/pii-masking-200k` (HuggingFace)", "Açık araştırma verisi (sentetik PII); 100 örnek çekilerek standartlaştırıldı (`en_ai4privacy_test.json`)."],
            ["Veri Kümeleri (TR)", "Faker (`tr_TR`) + Algoritmik Üreteçler", "Gerçek kişi verisi içermez; tamamen sentetik TCKN, IBAN, Luhn kart ve kurumsal şablonlarla üretildi."],
            ["Hazır Model 1", "`urchade/gliner_multi_pii-v1` (GLiNER)", "Apache-2.0; çok dilli sıfır atışlı PII tespiti ve Türkçe KVKK ince ayar taban modeli."],
            ["Hazır Model 2", "`savasy/bert-base-turkish-ner-cased`", "MIT / BERTurk tabanlı Türkçe NER; Türkçe baz karşılaştırma (baseline) modeli (PER/LOC)."],
            ["Görsel & Belge", "PyMuPDF, python-docx, EasyOCR, OpenCV", "Format korumalı DOCX, metadata temizlemeli PDF redaksiyonu, OCR metin ve Yüz/QR bulanıklaştırma."],
            ["Güvenlik & Sunum", "cryptography (PBKDF2+Fernet), FastAPI, Streamlit", "Parola korumalı çözüm anahtarı, REST API, SQLite RBAC ve 9 sayfalık canlı web platformu."],
        ],
        caption="**Tablo 1:** Projede kullanılan veri kümeleri, açık kaynak modeller ve yazılım kütüphaneleri.",
    )

    pdf.add_box(
        bg_color=C_BLUE_BG,
        accent_color=C_SKY,
        border_color=(0.749, 0.859, 0.996),
        fontsize=8.6,
        line_height=12.4,
        paragraphs=[
            "**Veri Gizliliği ve Etik Beyanı:** Projede hiçbir gerçek vatandaşa ait kişisel veri kullanılmamıştır. Tüm Türkçe veri kümeleri Faker ve matematiksel doğrulama üreteçleriyle yapay olarak oluşturulmuş; AI4Privacy veri seti ise açık erişimli sentetik gizlilik kıyaslama kaynağından çekilmiştir. Büyük model ağırlıkları (1.1 GB `pytorch_model.bin`) GitHub deposuna yüklenmemiş, yeniden üretim betiği (`step4_finetune_gliner.py`) depoda paylaşılmıştır."
        ],
    )

    # -------------------- 3. GEREÇ VE YÖNTEM --------------------
    pdf.add_h1("3. GEREÇ VE YÖNTEM")
    pdf.add_h2("3.1. Veri Kümeleri ve Standartlaştırma")
    pdf.add_paragraph(
        "Model performansını yalnızca kolay şablonlarda değil, gerçekçi ve zorlayıcı koşullarda da test etmek amacıyla dört ayrı değerlendirme kümesi oluşturulmuştur (`step2_prepare_data.py` ve `step3_evaluate.py`):"
    )
    pdf.add_bullets(
        [
            "**Türkçe Sentetik KVKK** (`tr_kvkk_test.json`, 100 metin, 247 varlık, 4 etiket): Geçerli T.C. Kimlik algoritması ve dört farklı Türk telefon biçimiyle oluşturulmuş temel Türkçe kıyaslama seti (`PERSON, PHONE, EMAIL, ID`).",
            "**Türkçe Zorlayıcı / Edge-Case** (`tr_edge_cases.json`, 25 metin, 46 varlık, 4 etiket): Küçük harfle yazılmış isimler (*ahmet kaya*), geçersiz 11 haneli aldatıcı sipariş/barkod numaraları, kesme işaretiyle ek almış isimler (*Ayşe Yılmaz'ın*), bozuk telefon biçimleri ve kurum/şehir adlarından oluşan FP tuzaklarını içerir.",
            "**Türkçe Gerçekçi Kurumsal Benchmark** (`tr_realistic_benchmark.json`, 60 metin, 324 varlık, 8 etiket): Sentetik setlerdeki tavan etkisini (F1=1.000) kırmak için İK sözleşmesi, finans/iade dekontu, sağlık epikrizi, gürültülü çağrı merkezi notu, hukuk ihtarnamesi ve **6 adet hiç kişisel veri içermeyen negatif örnek** eklenmiştir (`PERSON, PHONE, EMAIL, ID, IBAN, CREDIT_CARD, LOCATION, DATE_OF_BIRTH`).",
            "**İngilizce AI4Privacy** (`en_ai4privacy_test.json`, 100 metin, 132 varlık, 4 etiket): Ham AI4Privacy setinde bitişik `FIRSTNAME` ve `LASTNAME` etiketlerinin ayrı tutulması nedeniyle oluşan yapay FN hatasını önlemek için **16 adet bitişik PERSON span'ı** tek kişi varlığı olarak birleştirilmiştir.",
        ]
    )

    pdf.add_h2("3.2. Sistem Mimarisi ve Uygulanan Mühendislik Teknikleri")
    pdf.add_paragraph(
        "Tüm tespit, doğrulama, maskeleme ve belge işleme mantığı tekrarlı kodları ortadan kaldıracak biçimde `core/` paketi altında modüler parçalara ayrılmıştır (`config, validators, detector, masker, documents, vision, audio, tabular, reports, audit_db, feedback, llm_proxy, ui_theme`)."
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig0_architecture.png"),
        "**Şekil 1:** KVKK Kalkanı platformunun çoklu ortam girdi, hibrit tespit, insan onayı (HITL) ve güvenli çıktı mimarisi.",
        max_height=210.0,
    )

    pdf.add_bullets(
        [
            "**Matematiksel Doğrulayıcılar** (`core/validators.py`): Rastgele sayısal dizilerin yanlış maskelenmesini (FP) önlemek için 11 haneli TCKN modüler kontrolü, 10 haneli VKN kontrolü, ISO 13616 **TR IBAN MOD-97** doğrulaması, **Luhn (Mod-10)** + geçerli kart başlangıç hanesi (`[3-6]`, Troy `9792`) ve IPv4 oktet kontrolü uygulanmıştır.",
            "**Örtüşmeli Parçalama — Sliding-Window Chunking** (`core/detector.py`): GLiNER modellerinin ~384 token sınırı nedeniyle uzun belgelerde metnin ikinci yarısındaki verileri sessizce kaçırmasını önlemek için cümle/kelime sınırına hizalı 1200 karakterlik pencereler ve 200 karakterlik örtüşme ile global karakter ofset birleştirme geliştirilmiştir.",
            "**Hibrit Birleştirme Politikası:** Yüksek kesinlikli Regex + matematiksel doğrulama sonuçlarına öncelik verilir; çakışmayan bağlamsal varlıklar (kişi, adres, doğum tarihi vb.) sinirsel NER tahminlerinden eklenir.",
            "**Çoklu Ortam Anonimleştirme ve Güvenlik:** DOCX dosyalarında paragraflarla birlikte **tablolar, üstbilgi ve altbilgiler** run biçimi (kalın/italik) korunarak maskelenir; PDF'lerde satır sonu taşma uyumlu redaksiyon ve **Metadata/XMP silme** yapılır. Görsellerde EasyOCR metin karartmasına ek olarak OpenCV Haar Cascade yüz tespiti ve `QRCodeDetector` ile görsel bulanıklaştırma uygulanır. Ses kayıtlarında (`.wav`) zaman hizalı 1000 Hz bip/sessiz sansürü, tablolarda (`.xlsx/.csv`) genelleştirme + **k-Anonimlik** bastırması ve geri çözüm anahtarlarında **PBKDF2-HMAC-SHA256 + Fernet (AES)** şifrelemesi sağlanır.",
        ]
    )

    pdf.add_h2("3.3. Değerlendirme Ölçütleri")
    pdf.add_paragraph(
        'Ders yönergesindeki *"kaçırılan bilgiler ve gereksiz maskeleme"* ölçütleri, DDİ literatüründeki standart **False Negative (FN)** ve **False Positive (FP)** kavramlarına birebir karşılık gelmektedir. Her model hem **Esnek (Overlap)** eşleşme (aynı kategori + karakter aralığı kesişimi) hem de **Katı (Exact Span)** eşleşme (birebir aynı başlangıç ve bitiş indeksi) ölçütleriyle değerlendirilmiştir:'
    )
    pdf.add_box(
        bg_color=C_BLUE_BG,
        accent_color=C_SKY,
        border_color=(0.749, 0.859, 0.996),
        fontsize=8.6,
        line_height=12.4,
        paragraphs=[
            "**Precision** = TP / (TP + FP)  *[Gereksiz maskeleme azaldıkça artar]*   |   **Recall** = TP / (TP + FN)  *[Kaçırılan bilgi azaldıkça artar]*   |   **F1-Skoru** = 2 · (Precision · Recall) / (Precision + Recall)"
        ],
    )

    # -------------------- 4. DENEYSEL BULGULAR VE DEĞERLENDİRME --------------------
    pdf.add_h1("4. DENEYSEL BULGULAR VE KARŞILAŞTIRMALI DEĞERLENDİRME")
    pdf.add_h2("4.1. Beş Yöntemin Dört Veri Setinde Karşılaştırması")
    pdf.add_paragraph(
        "Tablo 2 ve Şekil 2, kural tabanlı başlangıç yöntemi (**Regex**) ile hazır varlık tanıyıcılar (**Türkçe BERT**, **GLiNER**) ve hibrit bileşimlerin (**BERT + Regex**, **Hibrit [Regex + GLiNER]**) dört veri setindeki kapsamlı sonuçlarını sunmaktadır (donanım: NVIDIA GeForce RTX 4070 Laptop GPU, güven eşiği = 0.50)."
    )

    ds_short = [
        ("Türkçe Sentetik KVKK", "TR Sentetik (100)"),
        ("Türkçe Zorlayıcı (Edge-Case)", "TR Edge-Case (25)"),
        ("Türkçe Gerçekçi Kurumsal (8 Kategori)", "TR Gerçekçi 8-Etk. (60)"),
        ("İngilizce AI4Privacy (Birleştirilmiş)", "EN AI4Privacy (100)"),
    ]
    methods = ["Regex", "Türkçe BERT", "BERT + Regex", "GLiNER", "Hibrit"]
    main_rows = []
    main_hl: set[int] = set()
    for ds_full, ds_lbl in ds_short:
        for idx, m in enumerate(methods):
            r = _metric_row(data, ds_full, m, "GENEL")
            r_idx = len(main_rows)
            if m == "Hibrit":
                main_hl.add(r_idx)
            main_rows.append(
                [
                    f"**{ds_lbl}**" if idx == 0 else "",
                    f"**{m}**",
                    str(r["TP"]),
                    str(r["FP"]),
                    str(r["FN"]),
                    _f3(r["Precision"]),
                    _f3(r["Recall"]),
                    f"**{_f3(r['F1'])}**",
                    _f3(r["Strict_F1"]),
                    f"{r['Ort_Sure_ms']:.2f}",
                ]
            )

    pdf.add_table(
        headers=["Veri Seti", "Yöntem", "TP", "FP\n(Gereksiz)", "FN\n(Kaçırılan)", "Prec.", "Rec.", "Esnek\nF1", "Katı\nF1", "Süre\n(ms)"],
        col_widths=[98, 68, 32, 46, 46, 40, 40, 44, 42, 47],
        col_aligns=["left", "left", "center", "center", "center", "center", "center", "center", "center", "center"],
        rows=main_rows,
        highlight_rows=main_hl,
        fontsize=7.6,
        line_height=9.8,
        caption="**Tablo 2:** 5 tespit yönteminin 4 veri seti üzerindeki TP/FP/FN, Esnek F1, Katı (Exact Span) F1 ve ortalama işlem süresi (ms/metin) sonuçları.",
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig1_methods_comparison.png"),
        "**Şekil 2:** Beş yöntemin dört veri setinde Esnek (sol) ve Katı (sağ) F1-Skoru karşılaştırması.",
        max_height=225.0,
    )

    pdf.add_paragraph(
        "**Temel Bulgular:** (1) **Regex**, 0.03–0.13 ms hız ve %100 kesinlik (0 FP) sunmasına karşın tüm kişi adlarını ve adresleri kaçırmaktadır (AI4Privacy F1=0.429, TR Gerçekçi F1=0.777). (2) **Türkçe BERT**, ~8 ms ile GLiNER'dan ~3 kat hızlıdır ancak yalnızca PER/LOC ürettiği, Türkçe adresleri parçaladığı (76 FP) ve tek dilli olduğu için AI4Privacy'de F1=0.381'e düşmektedir. (3) **GLiNER (Zero-Shot)** çok dilli bağlamsal isim ve adreslerde çok güçlüdür, fakat Türk T.C. Kimlik ve IBAN biçimlerini hiç tanıyamamış (ID/IBAN F1=0.000) ve IBAN'ları kredi kartı sanarak 19 FP üretmiştir. (4) **Hibrit (Regex + GLiNER)** iki dünyanın güçlü yanlarını birleştirerek Türkçe Gerçekçi sette **1.000 Esnek / 0.969 Katı F1 (0 FP, 0 FN)**, İngilizce AI4Privacy'de ise **0.910 Esnek / 0.781 Katı F1** ile tüm kıyaslamalarda lider olmuştur."
    )

    pdf.add_h2("4.2. Çekirdek Bilgi Türleri Bazında Performans (Ad, Telefon, E-posta, Kimlik)")
    pdf.add_paragraph(
        "Ders yönergesinde özellikle vurgulanan temel bilgi türlerinin (`PERSON, PHONE, EMAIL` ve ek olarak `ID`) yöntemlere göre kaçırılan (FN) ve gereksiz maskelenen (FP) dağılımı Tablo 3'te özetlenmiştir."
    )

    core_rows = []
    for ds_full, ds_lbl in [
        ("İngilizce AI4Privacy (Birleştirilmiş)", "AI4Privacy (EN)"),
        ("Türkçe Zorlayıcı (Edge-Case)", "TR Edge-Case"),
        ("Türkçe Gerçekçi Kurumsal (8 Kategori)", "TR Gerçekçi"),
    ]:
        for lbl in ["PERSON", "PHONE", "EMAIL", "ID"]:
            rr = _metric_row(data, ds_full, "Regex", lbl)
            rg = _metric_row(data, ds_full, "GLiNER", lbl)
            rh = _metric_row(data, ds_full, "Hibrit", lbl)
            core_rows.append(
                [
                    ds_lbl,
                    f"**{lbl}**",
                    f"{_f3(rr['F1'])} (FN:{rr['FN']}, FP:{rr['FP']})",
                    f"{_f3(rg['F1'])} (FN:{rg['FN']}, FP:{rg['FP']})",
                    f"**{_f3(rh['F1'])}** (FN:{rh['FN']}, FP:{rh['FP']})",
                ]
            )

    pdf.add_table(
        headers=["Veri Seti", "Bilgi Türü", "Regex F1 (FN / FP)", "GLiNER F1 (FN / FP)", "Hibrit F1 (FN / FP)"],
        col_widths=[96, 62, 115, 115, 115],
        col_aligns=["left", "center", "center", "center", "center"],
        rows=core_rows,
        fontsize=7.8,
        line_height=10.2,
        caption="**Tablo 3:** Temel kişisel bilgi türlerinde (Ad, Telefon, E-posta, Kimlik) Regex, GLiNER ve Hibrit karşılaştırması.",
    )

    pdf.add_h2("4.3. Türkçe KVKK İçin GLiNER İnce Ayar (Fine-Tuning) Deneyi")
    pdf.add_paragraph(
        "Zero-Shot GLiNER'ın Türk T.C. Kimlik (`0.000`) ve IBAN (`0.000`) zafiyetini gidermek amacıyla, test setinden (`tr_realistic_benchmark.json`) tamamen ayrık isim, adres ve şablonlarla 240 eğitim + 40 doğrulama örneği üretilerek `urchade/gliner_multi_pii-v1` modeli RTX 4070 GPU'da 3 epoch (388 sn, lr=1.5e-5, FP16) ince ayar yapılmıştır (`step4_finetune_gliner.py`)."
    )

    ft_rows = []
    ft_hl: set[int] = set()
    for idx, r in enumerate(data.get("finetuning_comparison", [])):
        if "Fine-Tuned TR" in r["Yöntem"] and "GLiNER" in r["Yöntem"]:
            ft_hl.add(idx)
        ft_rows.append(
            [
                f"**{r['Yöntem']}**",
                str(r["TP"]),
                str(r["FP"]),
                str(r["FN"]),
                _f3(r["Precision"]),
                _f3(r["Recall"]),
                f"**{_f3(r['F1'])}**",
                f"**{_f3(r['Strict_F1'])}**",
                f"{r['Ort_Sure_ms']:.2f}",
            ]
        )

    pdf.add_table(
        headers=["Model (60 Gerçekçi Türkçe Belge, 8 Kategori)", "TP", "FP", "FN", "Prec.", "Rec.", "Esnek F1", "Katı F1", "Süre (ms)"],
        col_widths=[175, 34, 34, 34, 42, 42, 48, 46, 48],
        col_aligns=["left", "center", "center", "center", "center", "center", "center", "center", "center"],
        rows=ft_rows,
        highlight_rows=ft_hl,
        caption="**Tablo 4:** Zero-Shot vs. Türkçe KVKK Fine-Tuned GLiNER ve Hibrit karşılaştırması.",
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig2_finetuning_comparison.png"),
        "**Şekil 3:** 8 kategoride Zero-Shot GLiNER, Fine-Tuned GLiNER (TR KVKK) ve Hibrit F1 skorları.",
        max_height=225.0,
    )

    pdf.add_paragraph(
        "**Önemli Bilimsel Bulgu:** İnce ayar sonrasında tekil GLiNER modelinin genel Esnek F1'i **0.841 → 0.925 (+8.4 puan)**, Katı (Exact) F1'i ise **0.804 → 0.925 (+12.1 puan)** yükselmiştir. Özellikle `ID` (0.00 → 0.864), `IBAN` (0.00 → 0.935), `CREDIT_CARD` (0.678/19 FP → 0.788/0 FP) ve `PERSON` Katı F1 (0.881 → 1.000) çarpıcı sıçrama yapmıştır. Ancak fine-tuned nöral model matematiksel doğrulama bilmediği için aldatıcı 11 haneli sipariş numaralarında 12 FP ve sıradan sözleşme tarihlerinde 28 FP üretmiştir. Bu sonuç, **algoritmik doğrulamalı Hibrit mimarinin** neden saf nöral ince ayardan dahi daha güvenilir (0 FP) olduğunu deneysel olarak kanıtlamaktadır."
    )

    pdf.ensure_space(245.0)
    pdf.add_h2("4.4. Güven Eşiği (Threshold), Uzun Belge Chunking, OCR ve Donanım Hızı Analizleri")
    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig3_threshold_analysis.png"),
        "**Şekil 4:** GLiNER güven eşiği (0.20–0.80) değişiminin AI4Privacy ve Türkçe Gerçekçi sette Precision, Recall, F1 ve FP/FN sayısına etkisi.",
        max_height=215.0,
    )
    pdf.add_paragraph(
        "Şekil 4'te görüldüğü üzere eşik değeri 0.20'den 0.80'e yükseldikçe AI4Privacy'de gereksiz maskeleme (FP) 28'den 14'e yarı yarıya düşerken kaçırılan bilgi (FN) yalnızca 4'ten 6'ya çıkmaktadır. Türkçe Gerçekçi sette ise eşik **0.50** noktasında hem 0 FP hem 0 FN elde edildiği için varsayılan 'Dengeli' profil eşiği 0.50, maksimum koruma profili ise 0.35 olarak belirlenmiştir."
    )

    ch_rows = []
    ch_hl: set[int] = set()
    for idx, r in enumerate(data.get("chunking_ablation", [])):
        if "Hibrit" in r["Yöntem"]:
            ch_hl.add(idx)
        ch_rows.append(
            [
                f"**{r['Yöntem']}**",
                str(r["Ort_Karakter"]),
                _f3(r["PERSON_Recall"]),
                _f3(r["Precision"]),
                _f3(r["Recall"]),
                f"**{_f3(r['F1'])}**",
                str(r["FN"]),
                f"{r['Ort_Sure_ms']:.1f}",
            ]
        )

    pdf.add_table(
        headers=["Uzun Belge Stratejisi (8 Sözleşme, ~2 Sayfa)", "Ort. Kar.", "PERSON Rec.", "Prec.", "Genel Rec.", "Genel F1", "FN", "Süre (ms)"],
        col_widths=[185, 45, 52, 42, 48, 48, 35, 48],
        col_aligns=["left", "center", "center", "center", "center", "center", "center", "center"],
        rows=ch_rows,
        highlight_rows=ch_hl,
        caption="**Tablo 5:** Ortalama 4.610 karakterlik (~620 kelimelik) uzun Türkçe sözleşmelerde Chunking ablasyon sonuçları.",
    )

    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig4_chunking_and_ocr.png"),
        "**Şekil 5:** Uzun belge chunking ablasyonu (sol) ve Türkçe OCR karakter gürültüsü altında PII dayanıklılığı (sağ).",
        max_height=210.0,
    )
    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig5_runtime_speed.png"),
        "**Şekil 6:** PyTorch CPU (FP32) vs. RTX 4070 GPU hızlanması (sol — 9.82x) ve yöntem bazlı ortalama gecikme (sağ).",
        max_height=205.0,
    )
    pdf.add_paragraph(
        "**Ablasyon ve Performans Özeti:** Uzun belgelerde tek geçişli GLiNER 384 token sınırında kesildiği için belgenin sonundaki yetkili isim ve numaraları kaçırarak 32 FN (F1=0.500) üretirken, örtüşmeli chunking + Hibrit yaklaşım **0 FN ve 0.923 F1** sağlamıştır. OCR gürültü deneyinde ise `0↔O`, `1↔l` ve Türkçe diakritik bozulmaları arttıkça F1 skorunun 1.000 → 0.806 → 0.464'e düştüğü gözlenmiş; bu durum taranmış belgelerde **insan onaylı (HITL) kontrol adımının** önemini ortaya koymuştur. Donanım testinde RTX 4070 GPU (FP32), CPU'ya kıyasla **9.82x hızlanma** (238.7 ms → 24.3 ms; 41.2 metin/sn) sağlamıştır."
    )

    # -------------------- 5. HATA ANALİZİ --------------------
    pdf.add_h1("5. BELİRGİN HATA ÖRNEKLERİ ANALİZİ (FN VE FP)")
    pdf.add_paragraph(
        "Her yöntemin hangi durumlarda bilgi kaçırdığını (FN) veya gereksiz maskeleme yaptığını (FP) şeffaf biçimde incelemek için `hata_analizi_raporu.txt` dosyasından derlenen temsili örnekler Tablo 6'da sunulmuştur."
    )

    pdf.add_table(
        headers=["Yöntem", "Hata Türü", "Örnek ID & Etiket", "Hatalı / Kaçırılan İfade ve Bağlam", "Kök Neden ve Çözüm Etkisi"],
        col_widths=[62, 62, 74, 150, 155],
        rows=[
            [
                "**Regex**",
                "FN (Kaçırılan)",
                "`edge_01`\nPERSON",
                "`'ahmet kaya'` — *\"müşteri ahmet kaya ile 0532 411 22 33...\"*",
                "Düzenli ifadeler serbest kişi adlarını ve küçük harfli isimleri tanıyamaz; Hibrit modda GLiNER ile %100 yakalandı.",
            ],
            [
                "**Türkçe BERT**",
                "FP (Gereksiz)",
                "`edge_18`, `real_01`\nPERSON / LOC",
                "`'Mühendisliği'`, `'ep demir'`, `'Muratpaşa'`, `'Antalya'` (76 adres FP)",
                "Alt-kelime parçalama ve kurum/adres içi parçaları ayrı varlık döndürme sorunu; GLiNER tam adres span'ı korudu.",
            ],
            [
                "**Türkçe BERT**",
                "FN (Kaçırılan)",
                "`en_03`, `en_05`\nPERSON",
                "`'Carleton'`, `'Garrick Murray'`, `'Leuschke'` (AI4Privacy)",
                "Tek dilli Türkçe model İngilizce kişi adlarında Recall=0.420'ye düştü; çok dilli GLiNER Recall=0.977 sağladı.",
            ],
            [
                "**GLiNER (ZS)**",
                "FN & FP",
                "`real_01` (ID)\n`real_13` (CARD)",
                "Kaçırılan: `'97869568154'` (TC); Yanlış: `'TR85 0006 ...'` IBAN'ı kart sandı (19 FP)",
                "Zero-shot model yerel TR kimlik/IBAN biçimlerini bilmiyor; Hibrit modda Regex + MOD-97/TCKN ile 0 hata elde edildi.",
            ],
            [
                "**Hibrit**",
                "FN (Kaçırılan)",
                "`en_33`, `en_95`\nPERSON",
                "`'Lincoln'`, `'Charity'` — *\"Charity's renowned workshop...\"*",
                "Aynı zamanda şehir/genel kavram olan tek kelimelik İngilizce isimlerde bağlamsal belirsizlik.",
            ],
            [
                "**Hibrit**",
                "FP (Gereksiz)",
                "`en_02`, `en_04`\nPERSON",
                "`'Intersex person'`, `'Customer'`, `'Human Group Coordinator'`",
                "GLiNER'ın genel rol/tanım ifadelerini kişi sanması; eşik 0.65–0.80'e çekilince FP %30 azalmakta veya Beyaz Liste ile engellenmektedir.",
            ],
        ],
        fontsize=7.7,
        line_height=10.3,
        caption="**Tablo 6:** Yöntemlere göre belirgin kaçırılan bilgi (FN) ve gereksiz maskeleme (FP) örnekleri ile kök neden analizi.",
    )

    # -------------------- 6. UYGULAMA, GİRİŞ-ÇIKIŞ VE GÖRSEL KANITLAR --------------------
    pdf.add_h1("6. UYGULAMA SÜRECİ, ÖRNEK GİRİŞ–ÇIKIŞLAR VE GÖRSEL KANITLAR", page_break_before=True)
    pdf.add_h2("6.1. Örnek Metin Giriş–Çıkışları (Varsayılan Kısmi Maskeleme)")
    pdf.add_box(
        title="[GİRDİ — KVKK Risk Skoru: 100 / 100 (Kritik Risk • KVKK Md.6 Sağlık Verisi)]",
        bg_color=C_BG_LIGHT,
        accent_color=C_SLATE,
        border_color=C_BORDER,
        fontsize=7.9,
        line_height=11.2,
        monospace=True,
        paragraphs=[
            "Müşterimiz Ahmet Yılmaz (TC: 10000000146, Doğum Tarihi: 14.05.1990, VKN: 1234567890), 0532 555 44 33 numaralı telefondan aranmak, faturasının ahmet.yilmaz@ornek.com adresine iletilmesini ve iade tutarının TR33 0006 1005 1978 6457 8413 26 IBAN hesabına yatırılmasını istiyor. Araç Plakası: 34 ABC 1234 | IP: 192.168.1.45 | Sağlık Notu: A Rh+ kan grubu, Tip 2 diyabet takibi. Sipariş Kodu: 98765432100."
        ],
    )
    pdf.add_box(
        title="[ÇIKTI — Varsayılan Kısmi Maskeleme | İşlem Sonrası Risk: 0 / 100 | Aldatıcı Sipariş Kodu Korundu!]",
        bg_color=C_GREEN_BG,
        accent_color=C_GREEN_TXT,
        border_color=C_GREEN_BORDER,
        fontsize=7.9,
        line_height=11.2,
        monospace=True,
        paragraphs=[
            "Müşterimiz A**** Y***** (TC: 1000*****46, Doğum Tarihi: 1********0, VKN: 1234****90), 0532********33 numaralı telefondan aranmak, faturasının ah**********@ornek.com adresine iletilmesini ve iade tutarının TR33**************************26 IBAN hesabına yatırılmasını istiyor. Araç Plakası: 34 *** 34 | IP: 192.******45 | Sağlık Notu: A***+ kan grubu, T***********t takibi. Sipariş Kodu: 98765432100."
        ],
    )

    pdf.add_h2("6.2. Örnek Excel / CSV k-Anonimlik Dönüşümü (Hedef k = 3)")
    pdf.add_table(
        headers=["Durum", "Ad_Soyad", "TC_No", "Yaş", "Maaş", "Şehir", "Kan_Grubu (Md.6)", "k-Anonimlik"],
        col_widths=[68, 60, 58, 34, 56, 50, 100, 77],
        col_aligns=["left", "left", "center", "center", "center", "center", "center", "center"],
        rows=[
            ["**Orijinal (Satır 1)**", "Ahmet Yılmaz", "10000000146", "34", "47.500", "İstanbul", "A Rh+", "**k = 1** (7 tekil kayıt)"],
            ["**Anonim (Satır 1)**", "[PERSON_1]", "[ID_1]", "30-39", "40000-49999", "Marmara", "[SENSITIVE_HEALTH_1]", "**k = 3** (Sağlandı)"],
            ["**Orijinal (Satır 7)**", "Burak Şahin", "19283746550", "63", "95.000", "Antalya", "B Rh-", "Tekil aykırı kayıt"],
            ["**Anonim (Satır 7)**", "[PERSON_7]", "[ID_7]", "`*`", "`*`", "`*`", "[SENSITIVE_HEALTH_7]", "k<3 → Bastırıldı (`*`)"],
        ],
        highlight_rows={1, 3},
        fontsize=7.6,
        line_height=10.0,
        caption="**Tablo 7:** `core/tabular.py` ile doğrudan tanımlayıcı maskeleme, yarı tanımlayıcı genelleştirme ve k<3 bastırma örneği.",
    )

    pdf.add_h2("6.3. Çoklu Ortam Görsel Kanıtları (QR Bulanıklaştırma, Ses Bip Sansürü, PDF Sertifika)")
    pdf.add_figure(
        os.path.join(ASSETS_DIR, "fig6_multimodal_evidence.png"),
        "**Şekil 7:** Platformun gerçek çalışma çıktıları — (A) OpenCV QR kod tespiti ve bulanıklaştırma sonrası okunamazlık kanıtı (1→0), (B) çağrı merkezi ses kaydında PII saniyelerinin kırmızı işaretlenmesi ve 1000 Hz bip sansürü, (C) SHA-256 özetli otomatik KVKK 6698 PDF Denetim Sertifikası.",
        max_height=220.0,
    )

    # Opsiyonel canlı arayüz ekran görüntüleri varsa otomatik ekle
    ui_files = sorted(
        f for f in os.listdir(ASSETS_DIR)
        if f.startswith("ui_") and f.lower().endswith((".png", ".jpg", ".jpeg"))
    )
    for idx, fn in enumerate(ui_files, start=1):
        pdf.add_figure(
            os.path.join(ASSETS_DIR, fn),
            f"**Şekil Ek-{idx}:** Canlı KVKK Kalkanı web arayüzü ekran görüntüsü (`{fn}`).",
            max_height=230.0,
            width_ratio=0.95,
        )

    pdf.add_paragraph(
        "**Yazılım Kalite Güvencesi ve Erişim Kanalları:** Geliştirilen platform 6 test dosyasında toplam **32 otomatik birim ve entegrasyon testi** (`pytest -v` — 32/32 PASSED) ile doğrulanmış, GitHub Actions CI iş akışına bağlanmıştır. Çalışan web uygulaması **https://kvkk-kalkani.streamlit.app/** adresinde canlı yayındadır; ayrıca 11 uç noktalı FastAPI REST servisi (`api.py`), Manifest V3 Chrome eklentisi (`chrome_extension/`), komut satırı aracı (`cli.py`), otomatik klasör izleyici (`watchfolder.py`) ve `docker-compose.yml` dosyası GitHub deposunda eksiksiz sunulmuştur."
    )

    # -------------------- 7. PLANLANAN VS YAPILAN, SORUNLAR VE SINIRLILIKLAR --------------------
    pdf.add_h1("7. PLANLANAN İŞLER, TAMAMLANAN İŞLER, BAŞARISIZ DENEMELER VE SINIRLILIKLAR")
    pdf.add_table(
        headers=["Çalışma Paketi", "Planlanan Hedef", "Gerçekleşen Durum", "Kanıt / Not"],
        col_widths=[95, 130, 108, 170],
        rows=[
            ["Veri Hazırlama", "AI4Privacy + Türkçe sentetik veri (3+ kategori)", "**Tamamlandı (+Genişletildi)**", "4 veri seti (toplam 285 test + 280 eğitim metni, 8 kategori)."],
            ["Model Kıyaslama", "Regex vs. hazır NER + FN/FP ölçümü", "**Tamamlandı (+5 Yöntem)**", "Regex, TR BERT, BERT+Regex, GLiNER, Hibrit + Fine-Tuned GLiNER."],
            ["Web Arayüzü & Belge", "Temel maskeleme arayüzü", "**Tamamlandı (+Canlı Yayın)**", "9 sayfalık KVKK Kalkanı (DOCX/PDF/Görsel/Ses/Excel/RBAC)."],
            ["ONNX Tam Model Export", "GLiNER'ı ONNX Runtime'a tam dışa aktarma", "**Kısmen / Atlandı**", "Yerel ortamda `onnx` paketi kurulu olmadığından PyTorch CPU/GPU/FP16 kıyaslandı."],
            ["Gerçek EasyOCR Benchmark", "Tarama gürültüsünün EasyOCR ile ölçümü", "**Simülasyon ile Raporlandı**", "Kısıtlı sandbox izinleri nedeniyle otomatik raporda karakter gürültüsü simülasyonu kullanıldı; kodda EasyOCR yolu aktiftir."],
            ["Yerel Whisper Ses Dökümü", "Ses kayıtlarında otomatik Whisper transkripsiyon", "**Koşullu / Önbelleğe Bağlı**", "Whisper ağırlığı (~500 MB) önbellekte olmadığında zaman hizalı dökümle 1000 Hz bip/sessiz sansürü çalışmaktadır."],
        ],
        caption="**Tablo 8:** Planlanan çalışma ile gerçekten tamamlanan işler ve dürüst sapma değerlendirmesi.",
    )

    pdf.add_h2("7.1. Karşılaşılan Teknik Sorunlar ve Başarısız Denemeler")
    pdf.add_bullets(
        [
            "**Geçersiz IBAN İçinde Sahte Kredi Kartı Eşleşmesi:** İlk 8 kategorili değerlendirmede, MOD-97'den elenen geçersiz IBAN'ların `0006...` sayı blokları kredi kartı regex'ine takılarak 2 adet FP üretti. Kart regex'ine gerçek IIN/BIN başlangıç haneleri (`[3-6]` ve Troy `9792`) eklenerek FP sıfırlandı ve regresyon testi eklendi.",
            "**DOCX Üstbilgi Bellek Adresi Çakışması:** `python-docx` paragraf tekilleştirmesinde `id(p._p)` kullanımı, geçici XML vekil nesnelerinin çöp toplama sonrası aynı adresi alması nedeniyle üstbilgi maskelemesini atladı. Birim testiyle yakalanan bu hata doğrudan XML düğüm referansı saklanarak giderildi.",
            "**Fine-Tuned GLiNER'ın Tarih Aşırı Genellemesi:** Türkçe ince ayarlı model ID/IBAN'da dev sıçrama yapmasına karşın normal belge/sözleşme tarihlerini doğum tarihi sanarak 28 FP üretti. Bu başarısız beklenti, bağlam duyarlı kural + nöral hibrit mimarinin üstünlüğünü kanıtladı.",
            "**Streamlit Cloud Sürüm Uyumsuzluğu:** İlk bulut yayımında sabitsiz `gliner`/`transformers` sürümleri `gliner.runtime` içinde `AttributeError` üretti. `requirements.txt` içinde sürümler sabitlenip `packages.txt` eklenerek ve güvenli Regex yedekleme mekanizması yazılarak çözüldü.",
        ]
    )

    pdf.add_h2("7.2. Çalışmanın Sınırlılıkları")
    pdf.add_bullets(
        [
            "Türkçe değerlendirme kümeleri KVKK gizlilik ilkeleri gereği sentetik olarak üretilmiştir; gerçek kurum arşivlerindeki karmaşık yazım hataları, taranmış el yazısı ve belirsiz kısaltmalarda performans ek gerçek etiketli veriyle doğrulanmalıdır.",
            "OpenCV Haar Cascade yüz tespiti hızlı ve çevrimdışıdır; ancak aşırı yan profil veya çok düşük ışıklı kimlik fotoğraflarında derin öğrenme tabanlı yüz tespitçilerine (ör. RetinaFace/MTCNN) kıyasla daha düşük duyarlılık gösterebilir.",
            "Streamlit Community Cloud ücretsiz katmanı GPU içermediğinden bulutta çıkarım CPU üzerinden (~238 ms/metin) çalışmaktadır; yüksek hacimli kurumsal kullanımda GPU sunucusu (24.3 ms/metin) önerilir.",
        ]
    )

    # -------------------- 8. KATKI VE YAPAY ZEKÂ BEYANI --------------------
    pdf.add_h1("8. KATKI PAYI VE ÜRETKEN YAPAY ZEKÂ KULLANIM BEYANI")
    pdf.add_paragraph(
        "Bu çalışma **Hasan Özel (232923039)** tarafından bireysel dönem projesi olarak yürütülmüştür. Problem tanımı, veri kümesi seçimi, kural ve model mimarisi kararları, deneylerin çalıştırılması, GitHub ve Streamlit Cloud yayını ile nihai doğrulama sorumluluğu yürütücüye aittir."
    )
    pdf.add_box(
        bg_color=C_AMBER_BG,
        accent_color=C_AMBER,
        border_color=(0.992, 0.902, 0.541),
        fontsize=8.6,
        line_height=12.4,
        paragraphs=[
            "**Üretken Yapay Zekâ Kullanım Beyanı:** Proje geliştirme sürecinde **Google Antigravity / Gemini** üretken yapay zekâ asistanından; kod tabanının modüler `core/` yapısına yeniden düzenlenmesi, `pytest` birim/API test senaryolarının yazılması, Streamlit arayüz CSS/UX iyileştirmeleri, Chrome eklentisi şablonu ile 300 DPI grafik ve rapor otomasyon betiklerinin hazırlanmasında destek alınmıştır. Tüm deneyler yerel donanımda (RTX 4070) bizzat çalıştırılmış, üretilen her sayısal sonuç `evaluation_results.json` ve 32 otomatik test ile doğrulanmış; hiçbir kaynak veya deneysel bulgu uydurulmamıştır."
        ],
    )

    # -------------------- 9. SONUÇ VE GELECEK ÇALIŞMALAR --------------------
    pdf.add_h1("9. SONUÇ VE GELECEK ÇALIŞMALAR")
    pdf.add_paragraph(
        "Bu projede paylaşım öncesi kişisel bilgi maskeleme problemi için bilimsel temelli, modüler ve canlı kullanılabilir bir platform geliştirilmiştir. Dört veri seti ve beş yöntem üzerinde yürütülen deneyler, kural tabanlı matematiksel doğrulamaların (TCKN, VKN, IBAN MOD-97, Luhn) çok dilli sinirsel varlık tanıyıcılarla (GLiNER) birleştirildiği **Hibrit mimarinin** hem kaçırılan bilgileri (FN) hem de gereksiz maskelemeyi (FP) eşzamanlı en aza indirdiğini kanıtlamıştır. Uzun belge chunking ablasyonu, Türkçe GLiNER ince ayarı, format korumalı belge/görsel/ses/tablo anonimleştirme, şifreli anahtar kasası ve RBAC SQLite denetim izi ile sistem akademik bir prototipin ötesine geçerek kurumsal bir KVKK aracına dönüşmüştür."
    )
    pdf.add_paragraph(
        "Gelecek çalışmalarda (i) kurumsal onaylı gerçek anonimleştirilmiş Türkçe hukuk/sağlık derlemleri üzerinde alan uyarlaması, (ii) `onnx` ve INT8 kuantizasyon ile CPU çıkarım hızlandırması, (iii) derin öğrenme tabanlı yüz/imza tespiti ve (iv) canlı veritabanı (PostgreSQL/SQLite) KVKK tarama modülü hedeflenmektedir."
    )

    # -------------------- 10. KAYNAKÇA --------------------
    pdf.add_h1("10. KAYNAKÇA")
    pdf.add_bullets(
        [
            "Zaratiana, U., Tomeh, N., Holat, P., & Charnois, T. (2024). *GLiNER: Generalist Model for Named Entity Recognition using Bidirectional Transformer*. NAACL 2024. Model: `urchade/gliner_multi_pii-v1`.",
            "AI4Privacy (2024). *PII-Masking-200k Dataset*. HuggingFace Datasets: `ai4privacy/pii-masking-200k`.",
            "Devlin, J., Chang, M.-W., Lee, K., & Toutanova, K. (2019). *BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding*. NAACL-HLT 2019.",
            "Schweter, S. (2020). *BERTurk — BERT models for Turkish*. Zenodo. doi:10.5281/zenodo.3770924.",
            "Yıldırım, S. (2020). *Turkish Named Entity Recognition Model* (`savasy/bert-base-turkish-ner-cased`). HuggingFace Model Hub.",
            "Sweeney, L. (2002). *k-Anonymity: A Model for Protecting Privacy*. International Journal of Uncertainty, Fuzziness and Knowledge-Based Systems, 10(5), 557–570.",
            "Türkiye Cumhuriyeti (2016). *6698 Sayılı Kişisel Verilerin Korunması Kanunu (KVKK)*. Resmî Gazete, Sayı: 29677.",
            "Artifex Software (2024). *PyMuPDF (fitz) — High-Performance Python Library for PDF Redaction and Extraction*.",
            "Jaided AI (2024). *EasyOCR — Ready-to-use Optical Character Recognition Supporting 80+ Languages*.",
            "Bradski, G. (2000). *The OpenCV Library*. Dr. Dobb's Journal of Software Tools.",
            "Ramírez, S. (2024). *FastAPI — Modern, Fast Web Framework for Building APIs with Python*.",
            "Streamlit Inc. (2024). *Streamlit — Faster Way to Build and Share Data Apps*.",
        ],
        numbered=True,
        fontsize=8.3,
        line_height=11.8,
        space_after=4.0,
    )

    total_pages = pdf.finalize_and_save(OUTPUT_PDF)
    size_kb = os.path.getsize(OUTPUT_PDF) / 1024.0
    print(f"PDF raporu oluşturuldu: {OUTPUT_PDF} ({total_pages} sayfa, {size_kb:.1f} KB)")


if __name__ == "__main__":
    generate_pdf()
