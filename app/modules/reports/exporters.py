"""Non-blocking PDF (fpdf2), XLSX (openpyxl write_only), and CSV (formula-safe) exporters."""

import csv
from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence
import unicodedata
import uuid

from fpdf import FPDF
from fpdf.fonts import FontFace
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.core.config import settings
from app.modules.advocacy.models import FormatEkspor, ModePrivasiEkspor
from app.modules.reports.analytics import CompiledReportAnalytics
from app.modules.reports.schemas import ReportChartItem, ReportTableColumn, ReportType, ResolvedReportContext

_DANGEROUS_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@")
_LEADING_CONTROL_OR_SPACE = set(" \t\r\n\v\f")

_UNICODE_PUNCTUATION_MAP = str.maketrans(
    {
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
        "\u200b": "",
        "\u200c": "",
        "\u200d": "",
        "\ufeff": "",
    }
)
_ISO_DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WIB_TZ = timezone(timedelta(hours=7))
_ID_MONTHS: tuple[str, ...] = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
)

# Institutional DPM UMS 3-layer palette
_NAVY = (15, 42, 92)       # #0F2A5C Royal Navy
_NAVY_DEEP = (11, 31, 68)
_INK = (15, 23, 42)        # #0F172A Slate Dark
_MUTED = (100, 116, 139)   # #64748B Muted Slate
_CREAM = (250, 247, 240)   # #FAF7F0 Warm Cream
_ALT_ROW = (247, 244, 237) # #F7F4ED Subtle Zebra
_GOLD = (240, 180, 41)     # #F0B429 Sovereign Gold
_GOLD_TINT = (254, 243, 199)
_GOLD_INK = (146, 64, 14)
_BORDER = (203, 213, 225)  # #CBD5E1 Hairline Border
_WHITE = (255, 255, 255)
_GREEN_TINT = (236, 253, 245)
_GREEN_INK = (6, 95, 70)

_REPORT_TYPE_LABELS: Dict[str, str] = {
    ReportType.REKAP_ASPIRASI.value: "Rekapitulasi Aspirasi Mahasiswa",
    ReportType.REKAP_KASUS.value: "Rekapitulasi Kasus Operasional",
    ReportType.KINERJA_SLA.value: "Evaluasi Kinerja SLA Penanganan Kasus",
    ReportType.PEMETAAN_ISU.value: "Pemetaan Isu & Rekomendasi Strategis",
    ReportType.AKTIVITAS_ADVOKASI.value: "Aktivitas Advokasi & Agenda Parlemen",
}

_PRIVACY_MODE_LABELS: Dict[str, str] = {
    ModePrivasiEkspor.STANDAR_KELEMBAGAAN.value: "Standar Kelembagaan (Identitas Pelapor Dilindungi)",
    ModePrivasiEkspor.AUDIT_INTERNAL.value: "Audit Internal Terbatas (Khusus Pembuat Ekspor)",
}

_CHART_TYPE_LABELS: Dict[str, str] = {
    "line": "Grafik Garis",
    "bar": "Grafik Batang",
    "pie": "Diagram Proporsi",
    "donut": "Diagram Proporsi",
}

_SLA_FILTER_LABELS: Dict[str, str] = {
    "sesuai_sla": "Sesuai SLA",
    "melewati_sla": "Melewati SLA",
    "dalam_batas": "Aktif Dalam Batas SLA",
}

_ASSETS_LOGO_PATH = Path(__file__).resolve().parent / "assets" / "dpm_logo.png"


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet CSV formula injection strictly at CSV output boundary.

    Handles direct leading `=`, `+`, `-`, `@` as well as leading whitespace,
    tabs (`\\t`), carriage returns (`\\r`), or line feeds (`\\n`) preceding them.
    Does not alter database values or non-CSV formats.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Ya" if value else "Tidak"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = str(value)
        return f"'{text}" if text.startswith("-") else text

    raw = value.isoformat() if isinstance(value, (date, datetime)) else str(value)
    if not raw:
        return ""

    stripped = raw.lstrip("".join(_LEADING_CONTROL_OR_SPACE))
    if raw[0] in _DANGEROUS_FORMULA_PREFIXES:
        return f"'{raw}"
    if stripped and stripped[0] in _DANGEROUS_FORMULA_PREFIXES:
        return f"'{raw}"
    if raw[0] in ("\t", "\r", "\n"):
        return f"'{raw}"
    return raw


def sanitize_pdf_text(text: Optional[Any]) -> str:
    """Deterministically transliterate/fallback Unicode text for Latin-1 core PDF fonts.

    Ensures emojis, smart quotes, dashes, and non-Latin characters never crash
    `fpdf2` rendering while keeping original database text completely untouched.
    """
    if text is None:
        return "-"
    raw = str(text)
    if not raw:
        return "-"
    normalized = unicodedata.normalize("NFKC", raw).translate(_UNICODE_PUNCTUATION_MAP)
    out_chars: list[str] = []
    for ch in normalized:
        if ch in ("\n", "\r", "\t"):
            out_chars.append(" " if ch == "\t" else ch)
            continue
        if ord(ch) < 32:
            continue
        try:
            ch.encode("latin-1")
            out_chars.append(ch)
        except UnicodeEncodeError:
            out_chars.append("?")
    cleaned = "".join(out_chars).strip()
    return cleaned or "-"


def _format_wib_datetime(dt: datetime, *, include_tz: bool = True) -> str:
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    wib = aware.astimezone(_WIB_TZ)
    month_name = _ID_MONTHS[wib.month]
    suffix = " WIB" if include_tz else ""
    return f"{wib.day:02d} {month_name} {wib.year}, {wib.hour:02d}:{wib.minute:02d}{suffix}"


def _format_wib_date(d: date) -> str:
    return f"{d.day:02d} {_ID_MONTHS[d.month]} {d.year}"


def _format_human_filters(ctx: ResolvedReportContext) -> str:
    parts: list[str] = []
    if ctx.kategori_id is not None:
        parts.append(f"Kategori #{ctx.kategori_id}")
    if ctx.urgensi is not None:
        parts.append(f"Urgensi: {ctx.urgensi}")
    if ctx.unit_tujuan is not None:
        parts.append(f"Unit Tujuan: {ctx.unit_tujuan}")
    if ctx.status is not None:
        parts.append(f"Status: {ctx.status}")
    if ctx.status_verifikasi is not None:
        parts.append(f"Verifikasi: {ctx.status_verifikasi}")
    if ctx.fakultas_id is not None:
        parts.append(f"Fakultas #{ctx.fakultas_id}")
    if ctx.lokasi_id is not None:
        parts.append(f"Lokasi #{ctx.lokasi_id}")
    if ctx.penanggung_jawab_id is not None:
        parts.append(f"Penanggung Jawab #{ctx.penanggung_jawab_id}")
    if ctx.sla_status is not None:
        parts.append(f"Status SLA: {_SLA_FILTER_LABELS.get(ctx.sla_status.value, ctx.sla_status.value)}")
    if ctx.activity_type is not None and ctx.activity_type.value != "all":
        parts.append(f"Jenis Aktivitas: {ctx.activity_type.value.capitalize()}")
    if ctx.recommendation_status is not None:
        parts.append(f"Status Rekomendasi: {ctx.recommendation_status}")
    return " | ".join(parts) if parts else "Semua kategori, unit, dan status"


def _format_pdf_cell_value(raw_val: Any, col_type: str) -> str:
    if raw_val is None:
        return "-"
    if isinstance(raw_val, bool):
        return "Ya" if raw_val else "Tidak"
    if isinstance(raw_val, datetime):
        return _format_wib_datetime(raw_val, include_tz=False)
    if isinstance(raw_val, date):
        return _format_wib_date(raw_val)
    if col_type == "integer" and isinstance(raw_val, (int, float)):
        return f"{int(raw_val):,}".replace(",", ".")
    if col_type == "number" and isinstance(raw_val, (int, float)):
        if float(raw_val).is_integer():
            return f"{int(raw_val):,}".replace(",", ".")
        return f"{float(raw_val):,.2f}"
    if isinstance(raw_val, str):
        if col_type == "datetime" and _ISO_DT_RE.match(raw_val):
            try:
                parsed = datetime.fromisoformat(raw_val.replace("Z", "+00:00"))
                return _format_wib_datetime(parsed, include_tz=False)
            except ValueError:
                pass
        elif col_type == "date" and _ISO_DATE_RE.match(raw_val):
            try:
                return _format_wib_date(date.fromisoformat(raw_val))
            except ValueError:
                pass
        return sanitize_pdf_text(raw_val[:170])
    return sanitize_pdf_text(str(raw_val)[:170])


def _format_kpi_value(kpi: Any) -> str:
    if kpi.display_text and isinstance(kpi.value, (int, float)) and kpi.key in ("kategori_isu_dominan", "unit_tujuan_tersering"):
        return f"{kpi.display_text} ({int(kpi.value):,})".replace(",", ".")
    if isinstance(kpi.value, float):
        if kpi.value.is_integer():
            return f"{int(kpi.value):,}".replace(",", ".")
        return f"{kpi.value:,.2f}"
    if isinstance(kpi.value, int):
        return f"{kpi.value:,}".replace(",", ".")
    return kpi.display_text or "Belum Tersedia"


def _format_comparison_text(comp: Any) -> str:
    if comp is None:
        return "-"
    prev_val = "-" if comp.previous_value is None else f"{comp.previous_value:g}"
    delta_txt = "-"
    if comp.delta is not None:
        sign = "+" if comp.delta > 0 else ""
        delta_txt = f"{sign}{comp.delta:g}"
    pct_txt = ""
    if comp.delta_percent is not None:
        pct_sign = "+" if comp.delta_percent > 0 else ""
        pct_txt = f" ({pct_sign}{comp.delta_percent:.1f}%)"
    return f"{comp.previous_period_label}: {prev_val} (selisih {delta_txt}{pct_txt})"


def _coerce_excel_cell_value(raw_val: Any, col_type: str) -> tuple[Any, Optional[str]]:
    """Preserve real numeric & WIB datetime Excel cell types without triggering Excel formulas."""
    if raw_val is None:
        return None, None
    if isinstance(raw_val, bool):
        return ("Ya" if raw_val else "Tidak"), None
    if col_type == "integer" and isinstance(raw_val, (int, float)):
        return int(raw_val), "#,##0"
    if col_type == "number" and isinstance(raw_val, (int, float)):
        return round(float(raw_val), 2), "#,##0.00"
    if isinstance(raw_val, datetime):
        aware = raw_val.replace(tzinfo=timezone.utc) if raw_val.tzinfo is None else raw_val
        return aware.astimezone(_WIB_TZ).replace(tzinfo=None), "yyyy-mm-dd hh:mm"
    if isinstance(raw_val, date):
        return raw_val, "yyyy-mm-dd"
    if isinstance(raw_val, str):
        if col_type == "datetime" and _ISO_DT_RE.match(raw_val):
            try:
                parsed = datetime.fromisoformat(raw_val.replace("Z", "+00:00"))
                return parsed.astimezone(_WIB_TZ).replace(tzinfo=None), "yyyy-mm-dd hh:mm"
            except ValueError:
                pass
        elif col_type == "date" and _ISO_DATE_RE.match(raw_val):
            try:
                return date.fromisoformat(raw_val), "yyyy-mm-dd"
            except ValueError:
                pass
        return raw_val, None
    return str(raw_val), None


class _DpmReportPdf(FPDF):
    """Institutional DPM UMS A4 landscape PDF document with Navy/Gold header & structured footer."""

    def __init__(
        self,
        *,
        doc_number: str,
        report_title: str,
        generated_wib_str: str,
    ) -> None:
        super().__init__(orientation="L", unit="mm", format="A4")
        self.doc_number = sanitize_pdf_text(doc_number)
        self.report_title = sanitize_pdf_text(report_title)
        self.generated_wib_str = sanitize_pdf_text(generated_wib_str)
        self.has_logo = _ASSETS_LOGO_PATH.is_file()
        self.alias_nb_pages()
        self.set_auto_page_break(auto=True, margin=15)
        self.set_margins(left=10, top=27, right=10)

    def header(self) -> None:
        banner_h = 21.0
        # Full-bleed Royal Navy top header bar
        self.set_fill_color(*_NAVY)
        self.rect(0, 0, self.w, banner_h, style="F")
        # 1.2mm Sovereign Gold accent bar along header bottom
        self.set_fill_color(*_GOLD)
        self.rect(0, banner_h, self.w, 1.2, style="F")

        text_x = 10.0
        if self.has_logo:
            # Soft cream circular/rounded backing for institutional crest
            self.set_fill_color(*_WHITE)
            self.rect(10, 3.8, 13.4, 13.4, style="F", round_corners=True, corner_radius=3.0)
            try:
                self.image(str(_ASSETS_LOGO_PATH), x=11.0, y=4.8, w=11.4, h=11.4)
                text_x = 26.5
            except Exception:
                text_x = 10.0

        # Left title block
        self.set_xy(text_x, 4.2)
        self.set_font("Helvetica", "B", 7.5)
        self.set_text_color(*_GOLD)
        self.cell(
            180,
            4.0,
            sanitize_pdf_text("DEWAN PERWAKILAN MAHASISWA UMS  |  KOMISI I ADVOKASI & PENGAWASAN"),
        )
        self.set_xy(text_x, 9.2)
        self.set_font("Helvetica", "B", 13)
        self.set_text_color(*_WHITE)
        self.cell(185, 7.0, self.report_title)

        # Right document badge block
        self.set_xy(self.w - 88, 4.5)
        self.set_font("Helvetica", "B", 7.5)
        self.set_text_color(*_GOLD_TINT)
        self.cell(78, 4.2, sanitize_pdf_text(f"No. Dokumen: {self.doc_number}"), align="R")

        self.set_xy(self.w - 88, 9.8)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(226, 232, 240)
        self.cell(78, 4.5, sanitize_pdf_text(f"Dicetak: {self.generated_wib_str}"), align="R")

        self.set_xy(10, 26.0)

    def footer(self) -> None:
        self.set_y(-12.5)
        self.set_draw_color(*_BORDER)
        self.set_line_width(0.25)
        self.line(10, self.get_y(), self.w - 10, self.get_y())
        self.ln(1.2)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*_MUTED)
        self.cell(
            160,
            5.0,
            sanitize_pdf_text("Dokumen Resmi Komisi I DPM UMS - Diterbitkan secara elektronik & tervalidasi"),
            align="L",
        )
        self.cell(
            0,
            5.0,
            sanitize_pdf_text(
                f"No. {self.doc_number}  |  {self.generated_wib_str}  |  Halaman {self.page_no()} / {{nb}}"
            ),
            align="R",
        )


def _draw_section_heading(pdf: FPDF, title: str, subtitle: Optional[str] = None) -> None:
    if pdf.get_y() > 172:
        pdf.add_page()
    y = pdf.get_y()
    pdf.set_fill_color(*_GOLD)
    pdf.rect(10, y + 0.6, 1.6, 4.8, style="F")
    pdf.set_xy(13.5, y)
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(*_NAVY)
    pdf.cell(0, 6.0, sanitize_pdf_text(title), new_x="LMARGIN", new_y="NEXT")
    if subtitle:
        pdf.set_x(13.5)
        pdf.set_font("Helvetica", "", 8.0)
        pdf.set_text_color(*_MUTED)
        pdf.cell(0, 4.2, sanitize_pdf_text(subtitle), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1.5)


def _draw_metadata_card(
    pdf: FPDF,
    *,
    ctx: ResolvedReportContext,
    total_rows: int,
) -> None:
    y_start = pdf.get_y()
    human_type = _REPORT_TYPE_LABELS.get(ctx.report_type.value, ctx.report_type.value)
    human_privacy = _PRIVACY_MODE_LABELS.get(
        ctx.effective_privacy_mode.value, ctx.effective_privacy_mode.value
    )
    human_filter = _format_human_filters(ctx)

    card_h = 20.5
    pdf.set_fill_color(*_CREAM)
    pdf.set_draw_color(*_BORDER)
    pdf.set_line_width(0.3)
    pdf.rect(10, y_start, 277.0, card_h, style="DF", round_corners=True, corner_radius=2.0)

    def _kv(x: float, y: float, lbl: str, val: str, val_w: float) -> None:
        pdf.set_xy(x, y)
        pdf.set_font("Helvetica", "B", 7.8)
        pdf.set_text_color(*_MUTED)
        pdf.cell(30, 4.5, sanitize_pdf_text(lbl))
        pdf.set_font("Helvetica", "B", 8.2)
        pdf.set_text_color(*_INK)
        pdf.cell(val_w, 4.5, sanitize_pdf_text(val))

    _kv(14, y_start + 2.8, "Jenis Laporan", human_type, 108)
    _kv(14, y_start + 8.3, "Periode Data", ctx.period_label, 108)
    _kv(14, y_start + 13.8, "Filter Aktif", human_filter[:72], 122)

    _kv(158, y_start + 2.8, "Mode Privasi", human_privacy, 96)
    _kv(158, y_start + 8.3, "Total Data Detail", f"{total_rows:,} baris data".replace(",", "."), 96)
    _kv(158, y_start + 13.8, "Zona Waktu", "WIB (Waktu Indonesia Barat)", 96)

    pdf.set_xy(10, y_start + card_h + 2.5)

    if ctx.privacy_enforced_reason:
        ny = pdf.get_y()
        pdf.set_fill_color(*_GREEN_TINT)
        pdf.set_draw_color(167, 243, 208)
        pdf.rect(10, ny, 277.0, 8.5, style="DF", round_corners=True, corner_radius=1.5)
        pdf.set_xy(14, ny + 1.8)
        pdf.set_font("Helvetica", "", 7.8)
        pdf.set_text_color(*_GREEN_INK)
        pdf.cell(269, 4.8, sanitize_pdf_text(f"Catatan Privasi: {ctx.privacy_enforced_reason}"))
        pdf.set_xy(10, ny + 11.0)


def _draw_chart_cards_grid(pdf: FPDF, charts: Sequence[ReportChartItem]) -> None:
    shown = list(charts[:4])
    if not shown:
        return
    card_w = 136.0
    gutter = 5.0

    for idx in range(0, len(shown), 2):
        pair = shown[idx : idx + 2]
        # Estimate card height cleanly based on max items across the pair
        max_pts = max(min(len(c.data), 5) for c in pair)
        body_rows = max(1, max_pts)
        card_h = 15.0 + body_rows * 6.0 + 3.0
        if pdf.get_y() + card_h > 192:
            pdf.add_page()
        row_top = pdf.get_y()

        for col_idx, chart in enumerate(pair):
            cx = 10.0 + col_idx * (card_w + gutter)
            pdf.set_fill_color(*_WHITE)
            pdf.set_draw_color(*_BORDER)
            pdf.set_line_width(0.25)
            pdf.rect(cx, row_top, card_w, card_h, style="DF", round_corners=True, corner_radius=1.5)

            # Card top strip
            pdf.set_fill_color(*_CREAM)
            pdf.rect(cx + 0.15, row_top + 0.15, card_w - 0.3, 10.5, style="F")
            pdf.set_draw_color(*_BORDER)
            pdf.line(cx, row_top + 10.7, cx + card_w, row_top + 10.7)

            pdf.set_xy(cx + 3.0, row_top + 1.5)
            pdf.set_font("Helvetica", "B", 8.2)
            pdf.set_text_color(*_NAVY)
            pdf.cell(96, 4.2, sanitize_pdf_text(chart.title[:48]))

            # Subtle type badge pill
            badge_lbl = _CHART_TYPE_LABELS.get(chart.type.lower(), chart.type.capitalize())
            pdf.set_fill_color(*_GOLD_TINT)
            pdf.set_xy(cx + card_w - 31.0, row_top + 1.8)
            pdf.set_font("Helvetica", "B", 6.8)
            pdf.set_text_color(*_GOLD_INK)
            pdf.cell(28.0, 4.0, sanitize_pdf_text(badge_lbl), align="C", fill=True)

            pdf.set_xy(cx + 3.0, row_top + 5.8)
            pdf.set_font("Helvetica", "", 7.0)
            pdf.set_text_color(*_MUTED)
            pdf.cell(card_w - 6.0, 3.8, sanitize_pdf_text(chart.description[:76]))

            py = row_top + 13.0
            if not chart.data:
                pdf.set_xy(cx + 3.5, py + 1.0)
                pdf.set_font("Helvetica", "I", 7.8)
                pdf.set_text_color(*_MUTED)
                pdf.cell(card_w - 7.0, 5.0, "Belum ada data agregasi pada periode terpilih.")
            else:
                pts = chart.data[:5]
                all_nums: list[float] = []
                for pt in pts:
                    for s in chart.series:
                        v = pt.get(s.key)
                        if isinstance(v, (int, float)):
                            all_nums.append(float(v))
                max_val = max([1.0, *all_nums])
                first_series = chart.series[0] if chart.series else None

                for pt_idx, pt in enumerate(pts):
                    x_lbl = sanitize_pdf_text(pt.get(chart.x_key))[:30]
                    vals_txt = " | ".join(
                        f"{s.label}: {'-' if pt.get(s.key) is None else sanitize_pdf_text(pt.get(s.key))}"
                        if len(chart.series) > 1
                        else sanitize_pdf_text(0 if pt.get(s.key) is None else pt.get(s.key))
                        for s in chart.series
                    )
                    first_num = 0.0
                    if first_series and isinstance(pt.get(first_series.key), (int, float)):
                        first_num = float(pt.get(first_series.key) or 0)

                    pdf.set_xy(cx + 3.0, py)
                    pdf.set_font("Helvetica", "", 7.4)
                    pdf.set_text_color(*_INK)
                    pdf.cell(58, 4.0, x_lbl)

                    # Mini proportional bar track
                    track_x = cx + 62.0
                    track_w = 34.0
                    pdf.set_fill_color(*_ALT_ROW)
                    pdf.rect(track_x, py + 1.2, track_w, 1.8, style="F")
                    if first_num > 0:
                        fill_w = max(1.8, min(track_w, (first_num / max_val) * track_w))
                        bar_color = _NAVY if pt_idx % 2 == 0 else _GOLD
                        pdf.set_fill_color(*bar_color)
                        pdf.rect(track_x, py + 1.2, fill_w, 1.8, style="F")

                    pdf.set_xy(cx + 98.0, py)
                    pdf.set_font("Helvetica", "B", 7.3)
                    pdf.set_text_color(*_NAVY)
                    pdf.cell(35.0, 4.0, sanitize_pdf_text(vals_txt[:22]), align="R")
                    py += 5.8

        pdf.set_xy(10, row_top + card_h + 3.0)


def _compute_pdf_column_widths(columns: Sequence[ReportTableColumn], usable_w: float = 277.0) -> tuple[float, ...]:
    weights: list[float] = []
    for col in columns:
        k = col.key.lower()
        if any(tok in k for tok in ("judul", "hasil_akhir", "rekomendasi", "unit_tujuan", "unit_atau", "hasil_klasifikasi")):
            w = 2.0
        elif any(tok in k for tok in ("kategori", "penanggung_jawab", "lokasi", "pelapor_identitas", "cakupan")):
            w = 1.45
        elif col.data_type == "datetime" or any(tok in k for tok in ("nomor_", "kode_", "status_kepatuhan", "status_verifikasi")):
            w = 1.25
        elif col.data_type in ("integer", "number") or any(tok in k for tok in ("urgensi", "durasi", "status_sla")):
            w = 0.85
        else:
            w = 1.15
        weights.append(w)
    total_w = sum(weights) or 1.0
    widths = [round((w / total_w) * usable_w, 2) for w in weights]
    # Correct rounding drift on widest column
    diff = round(usable_w - sum(widths), 2)
    if widths and abs(diff) > 0:
        max_idx = widths.index(max(widths))
        widths[max_idx] = round(widths[max_idx] + diff, 2)
    return tuple(widths)


def resolve_private_report_target(storage_key: str) -> Path:
    """Validate and resolve a report archive path strictly inside `UPLOAD_DIR/reports`."""
    base_dir = (settings.UPLOAD_DIR / "reports").resolve()
    target_path = (settings.UPLOAD_DIR.resolve() / storage_key).resolve()
    if base_dir not in target_path.parents:
        raise ValueError("Lokasi penyimpanan laporan di luar direktori privat yang diizinkan.")
    return target_path


def allocate_report_storage_key(export_format: FormatEkspor) -> str:
    """Create a collision-free UUID storage key under `reports/`."""
    return f"reports/{uuid.uuid4().hex}.{export_format.value}"


def build_export_filename(ctx: ResolvedReportContext, export_format: FormatEkspor) -> str:
    """Generate a readable safe download filename for exported report documents."""
    ts = ctx.generated_at_utc.astimezone(_WIB_TZ).strftime("%Y%m%d_%H%M%S_WIB")
    return f"laporan_{ctx.report_type.value}_{ts}.{export_format.value}"


def render_csv_file_sync(
    *,
    target_path: Path,
    ctx: ResolvedReportContext,
    analytics: CompiledReportAnalytics,
    rows: List[Dict[str, Any]],
) -> int:
    """Write a formula-injection-safe UTF-8 CSV file synchronously inside worker thread."""
    _ = ctx
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(f"{target_path.suffix}.tmp")
    headers = [col.label for col in analytics.columns]
    keys = [col.key for col in analytics.columns]

    try:
        buf = io.StringIO(newline="")
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow([sanitize_csv_cell(h) for h in headers])
        for row in rows:
            writer.writerow([sanitize_csv_cell(row.get(k)) for k in keys])
        # Prefix UTF-8 BOM for clean Indonesian Excel CSV import while maintaining RFC 4180 CSV
        payload = ("\ufeff" + buf.getvalue()).encode("utf-8")
        tmp_path.write_bytes(payload)
        tmp_path.replace(target_path)
        return len(rows)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        target_path.unlink(missing_ok=True)
        raise


def _make_xl_text_cell(
    ws: Any,
    value: Any,
    *,
    font: Optional[Font] = None,
    fill: Optional[PatternFill] = None,
    border: Optional[Border] = None,
    alignment: Optional[Alignment] = None,
) -> WriteOnlyCell:
    """Create a plain string WriteOnlyCell (`data_type='s'`) so Excel never evaluates formulas."""
    text_val = value if isinstance(value, str) else ("" if value is None else str(value))
    cell = WriteOnlyCell(ws, value=text_val)
    cell.data_type = "s"
    if font is not None:
        cell.font = font
    if fill is not None:
        cell.fill = fill
    if border is not None:
        cell.border = border
    if alignment is not None:
        cell.alignment = alignment
    return cell


def render_xlsx_file_sync(
    *,
    target_path: Path,
    ctx: ResolvedReportContext,
    analytics: CompiledReportAnalytics,
    rows: List[Dict[str, Any]],
    nomor_dokumen: str,
) -> int:
    """Write a styled 3-sheet OpenXML workbook using `openpyxl(write_only=True)` in worker thread."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(f"{target_path.suffix}.tmp")

    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", start_color="0F2A5C", end_color="0F2A5C")
    title_font = Font(name="Calibri", size=13, bold=True, color="0F2A5C")
    org_font = Font(name="Calibri", size=10, bold=True, color="92400E")
    label_font = Font(name="Calibri", size=10, bold=True, color="0F2A5C")
    body_font = Font(name="Calibri", size=10, color="0F172A")
    cream_fill = PatternFill(fill_type="solid", start_color="FAF7F0", end_color="FAF7F0")
    zebra_fill = PatternFill(fill_type="solid", start_color="F7F4ED", end_color="F7F4ED")
    thin_side = Side(style="thin", color="CBD5E1")
    grid_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    wrap_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    wrap_right = Alignment(horizontal="right", vertical="center", wrap_text=True)

    human_type = _REPORT_TYPE_LABELS.get(ctx.report_type.value, ctx.report_type.value)
    human_privacy = _PRIVACY_MODE_LABELS.get(
        ctx.effective_privacy_mode.value, ctx.effective_privacy_mode.value
    )
    human_filters = _format_human_filters(ctx)
    has_comp = any(k.comparison is not None for k in analytics.kpis)

    try:
        wb = Workbook(write_only=True)

        # 1. Sheet Ringkasan (preserves A1=ORG_NAME, A2=analytics.title contract)
        ws_sum = wb.create_sheet(title="Ringkasan")
        ws_sum.column_dimensions["A"].width = 34
        ws_sum.column_dimensions["B"].width = 24
        ws_sum.column_dimensions["C"].width = 16
        ws_sum.column_dimensions["D"].width = 56
        if has_comp:
            ws_sum.column_dimensions["E"].width = 40

        ws_sum.append([_make_xl_text_cell(ws_sum, settings.ORG_NAME, font=org_font)])
        ws_sum.append([_make_xl_text_cell(ws_sum, analytics.title, font=title_font)])

        meta_rows = [
            ("Nomor Dokumen", nomor_dokumen),
            ("Jenis Laporan", human_type),
            ("Periode Data", ctx.period_label),
            ("Mode Privasi", human_privacy),
        ]
        if ctx.privacy_enforced_reason:
            meta_rows.append(("Catatan Privasi", ctx.privacy_enforced_reason))
        meta_rows.extend(
            [
                ("Filter Aktif", human_filters),
                ("Dibuat Pada", _format_wib_datetime(ctx.generated_at_utc)),
            ]
        )
        for lbl, val in meta_rows:
            ws_sum.append(
                [
                    _make_xl_text_cell(ws_sum, lbl, font=label_font, fill=cream_fill, border=grid_border),
                    _make_xl_text_cell(ws_sum, val, font=body_font, fill=cream_fill, border=grid_border),
                ]
            )
        ws_sum.append(
            [
                _make_xl_text_cell(ws_sum, "Jumlah Data Detail", font=label_font, fill=cream_fill, border=grid_border),
                WriteOnlyCell(ws_sum, value=len(rows)),
            ]
        )
        ws_sum.append([])

        kpi_headers = ["Indikator Kinerja", "Nilai / Status", "Satuan", "Keterangan Perhitungan"]
        if has_comp:
            kpi_headers.append("Perbandingan Periode Sebelumnya")
        ws_sum.append(
            [
                _make_xl_text_cell(ws_sum, h, font=header_font, fill=header_fill, border=grid_border, alignment=wrap_left)
                for h in kpi_headers
            ]
        )

        for idx, kpi in enumerate(analytics.kpis):
            row_fill = zebra_fill if idx % 2 == 1 else None
            if kpi.value is not None:
                val_cell = WriteOnlyCell(ws_sum, value=kpi.value)
                val_cell.font = label_font
                val_cell.border = grid_border
                val_cell.alignment = wrap_right
                if row_fill is not None:
                    val_cell.fill = row_fill
                if isinstance(kpi.value, (int, float)):
                    val_cell.number_format = "#,##0.00" if "." in str(kpi.value) and not float(kpi.value).is_integer() else "#,##0"
            else:
                val_cell = _make_xl_text_cell(
                    ws_sum,
                    kpi.display_text or "Belum Tersedia",
                    font=body_font,
                    fill=row_fill,
                    border=grid_border,
                    alignment=wrap_right,
                )

            row_cells = [
                _make_xl_text_cell(ws_sum, kpi.label, font=label_font, fill=row_fill, border=grid_border, alignment=wrap_left),
                val_cell,
                _make_xl_text_cell(ws_sum, kpi.unit, font=body_font, fill=row_fill, border=grid_border, alignment=wrap_left),
                _make_xl_text_cell(ws_sum, kpi.formula, font=body_font, fill=row_fill, border=grid_border, alignment=wrap_left),
            ]
            if has_comp:
                row_cells.append(
                    _make_xl_text_cell(
                        ws_sum,
                        _format_comparison_text(kpi.comparison),
                        font=body_font,
                        fill=row_fill,
                        border=grid_border,
                        alignment=wrap_left,
                    )
                )
            ws_sum.append(row_cells)

        # 2. Sheet Data Detail
        ws_data = wb.create_sheet(title="Data")
        for idx, col in enumerate(analytics.columns, start=1):
            width = max(18, min(44, len(col.label) + 8))
            ws_data.column_dimensions[get_column_letter(idx)].width = width

        ws_data.append(
            [
                _make_xl_text_cell(ws_data, col.label, font=header_font, fill=header_fill, border=grid_border, alignment=wrap_left)
                for col in analytics.columns
            ]
        )

        if not rows:
            ws_data.append(
                [
                    _make_xl_text_cell(
                        ws_data,
                        "Tidak ada data detail yang sesuai dengan filter dan periode yang dipilih.",
                        font=body_font,
                    )
                ]
            )
        else:
            for r_idx, row in enumerate(rows):
                row_fill = zebra_fill if r_idx % 2 == 1 else None
                xl_row = []
                for col in analytics.columns:
                    coerced, num_fmt = _coerce_excel_cell_value(row.get(col.key), col.data_type)
                    is_num = col.data_type in ("integer", "number")
                    if isinstance(coerced, str):
                        cell = _make_xl_text_cell(
                            ws_data,
                            coerced,
                            font=body_font,
                            fill=row_fill,
                            border=grid_border,
                            alignment=wrap_right if is_num else wrap_left,
                        )
                    else:
                        cell = WriteOnlyCell(ws_data, value=coerced)
                        cell.font = body_font
                        cell.border = grid_border
                        cell.alignment = wrap_right if is_num else wrap_left
                        if row_fill is not None:
                            cell.fill = row_fill
                    if num_fmt is not None:
                        cell.number_format = num_fmt
                    xl_row.append(cell)
                ws_data.append(xl_row)

        # 3. Sheet Analisis (preserves row 1 = `[TYPE] title`, row 2 = headers, row 3 = data[0])
        ws_ana = wb.create_sheet(title="Analisis")
        ws_ana.column_dimensions["A"].width = 36
        ws_ana.column_dimensions["B"].width = 24
        ws_ana.column_dimensions["C"].width = 22
        ws_ana.column_dimensions["D"].width = 20

        for chart in analytics.charts:
            ws_ana.append(
                [_make_xl_text_cell(ws_ana, f"[{chart.type.upper()}] {chart.title}", font=label_font)]
            )
            ch_hdrs = [chart.x_key] + [s.label for s in chart.series]
            ws_ana.append(
                [
                    _make_xl_text_cell(ws_ana, ch_h, font=header_font, fill=header_fill, border=grid_border)
                    for ch_h in ch_hdrs
                ]
            )

            if not chart.data:
                ws_ana.append([_make_xl_text_cell(ws_ana, "(Belum ada data agregasi)", font=body_font)])
            else:
                for p_idx, point in enumerate(chart.data):
                    row_fill = zebra_fill if p_idx % 2 == 1 else None
                    raw_x = point.get(chart.x_key, "-")
                    pts: list[Any] = [
                        _make_xl_text_cell(
                            ws_ana,
                            "-" if raw_x is None else str(raw_x),
                            font=body_font,
                            fill=row_fill,
                            border=grid_border,
                        )
                    ]
                    for s in chart.series:
                        v = point.get(s.key)
                        if isinstance(v, str):
                            c = _make_xl_text_cell(
                                ws_ana,
                                v,
                                font=body_font,
                                fill=row_fill,
                                border=grid_border,
                                alignment=wrap_right,
                            )
                        else:
                            c = WriteOnlyCell(ws_ana, value=v)
                            c.font = body_font
                            c.border = grid_border
                            c.alignment = wrap_right
                            if row_fill is not None:
                                c.fill = row_fill
                            if isinstance(v, float):
                                c.number_format = "#,##0.00"
                            elif isinstance(v, int):
                                c.number_format = "#,##0"
                        pts.append(c)
                    ws_ana.append(pts)
            ws_ana.append([])

        wb.save(tmp_path)
        tmp_path.replace(target_path)
        return len(rows)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        target_path.unlink(missing_ok=True)
        raise


def render_pdf_file_sync(
    *,
    target_path: Path,
    ctx: ResolvedReportContext,
    analytics: CompiledReportAnalytics,
    rows: List[Dict[str, Any]],
    nomor_dokumen: str,
) -> int:
    """Write a polished institutional A4 landscape PDF document using `fpdf2`."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(f"{target_path.suffix}.tmp")
    gen_wib_str = _format_wib_datetime(ctx.generated_at_utc)

    table_heading_style = FontFace(
        family="Helvetica",
        emphasis="BOLD",
        size_pt=8,
        color=_WHITE,
        fill_color=_NAVY,
    )
    muted_style = FontFace(
        family="Helvetica",
        emphasis="ITALICS",
        size_pt=8,
        color=_MUTED,
    )
    value_bold_style = FontFace(
        family="Helvetica",
        emphasis="BOLD",
        size_pt=8.2,
        color=_NAVY,
    )

    try:
        pdf = _DpmReportPdf(
            doc_number=nomor_dokumen,
            report_title=analytics.title,
            generated_wib_str=gen_wib_str,
        )
        pdf.add_page()

        # 1. Institutional Metadata Card
        _draw_metadata_card(pdf, ctx=ctx, total_rows=len(rows))

        # 2. KPI Summary Table (hide empty comparison column when no bounded comparison exists)
        _draw_section_heading(
            pdf,
            "Ringkasan Indikator Kinerja",
            "Rekapitulasi metrik utama berdasarkan filter dan periode terpilih",
        )
        has_comparison = any(k.comparison is not None for k in analytics.kpis)
        if has_comparison:
            kpi_widths = (56, 30, 22, 102, 67)
            kpi_aligns = ("LEFT", "RIGHT", "LEFT", "LEFT", "LEFT")
            kpi_headers = ("Indikator Kinerja", "Nilai", "Satuan", "Keterangan Perhitungan", "Perbandingan Periode")
        else:
            kpi_widths = (62, 34, 24, 157)
            kpi_aligns = ("LEFT", "RIGHT", "LEFT", "LEFT")
            kpi_headers = ("Indikator Kinerja", "Nilai", "Satuan", "Keterangan Perhitungan")

        pdf.set_font("Helvetica", "", 8.2)
        pdf.set_fill_color(*_WHITE)
        pdf.set_draw_color(*_BORDER)
        pdf.set_line_width(0.25)
        with pdf.table(
            col_widths=kpi_widths,
            text_align=kpi_aligns,
            line_height=5.2,
            padding=2.0,
            headings_style=table_heading_style,
            borders_layout="HORIZONTAL_LINES",
            cell_fill_color=_ALT_ROW,
            cell_fill_mode="ROWS",
        ) as kpi_table:
            hdr = kpi_table.row()
            for label in kpi_headers:
                hdr.cell(label)
            for kpi in analytics.kpis:
                r = kpi_table.row()
                val_txt = _format_kpi_value(kpi)
                is_unavailable = not getattr(kpi, "available", True) or val_txt == "Belum Tersedia"
                r.cell(sanitize_pdf_text(kpi.label))
                r.cell(
                    sanitize_pdf_text(val_txt),
                    style=muted_style if is_unavailable else value_bold_style,
                )
                r.cell(sanitize_pdf_text(kpi.unit))
                r.cell(sanitize_pdf_text(kpi.formula))
                if has_comparison:
                    r.cell(sanitize_pdf_text(_format_comparison_text(kpi.comparison)))
        pdf.ln(5.0)

        # 3. Visual Chart Summary Cards
        _draw_section_heading(
            pdf,
            "Ringkasan Visual & Distribusi Data",
            "Proporsi kategori, tren periode, dan sebaran operasional utama",
        )
        _draw_chart_cards_grid(pdf, analytics.charts)
        pdf.ln(2.0)

        # 4. Detail Data Table (prevent heading orphan before data rows)
        if rows and pdf.get_y() > 148:
            pdf.add_page()
        _draw_section_heading(
            pdf,
            "Tabel Detail Laporan",
            f"Menampilkan {len(rows):,} baris data sesuai kriteria laporan".replace(",", "."),
        )
        if not rows:
            if pdf.get_y() > 175:
                pdf.add_page()
            ey = pdf.get_y()
            pdf.set_fill_color(*_CREAM)
            pdf.set_draw_color(*_BORDER)
            pdf.set_line_width(0.25)
            pdf.rect(10, ey, 277.0, 15.0, style="DF", round_corners=True, corner_radius=2.0)
            pdf.set_fill_color(*_GOLD)
            pdf.rect(10, ey, 1.8, 15.0, style="F")
            pdf.set_xy(15.5, ey + 2.5)
            pdf.set_font("Helvetica", "B", 8.8)
            pdf.set_text_color(*_NAVY)
            pdf.cell(260, 4.8, "Belum ada data detail untuk filter dan periode yang dipilih.")
            pdf.set_xy(15.5, ey + 7.6)
            pdf.set_font("Helvetica", "", 7.8)
            pdf.set_text_color(*_MUTED)
            pdf.cell(
                260,
                4.5,
                "Sesuaikan pilihan periode atau kriteria filter apabila Anda ingin menampilkan daftar catatan lengkap.",
            )
            pdf.set_xy(10, ey + 18.0)
        else:
            col_widths = _compute_pdf_column_widths(analytics.columns, usable_w=277.0)
            text_aligns = tuple(
                "RIGHT" if col.data_type in ("integer", "number") else "LEFT"
                for col in analytics.columns
            )
            detail_heading_style = FontFace(
                family="Helvetica",
                emphasis="BOLD",
                size_pt=7.5,
                color=_WHITE,
                fill_color=_NAVY,
            )
            pdf.set_font("Helvetica", "", 7.4)
            pdf.set_fill_color(*_WHITE)
            pdf.set_draw_color(*_BORDER)
            pdf.set_line_width(0.22)
            with pdf.table(
                col_widths=col_widths,
                text_align=text_aligns,
                line_height=4.8,
                padding=1.8,
                repeat_headings=1,
                headings_style=detail_heading_style,
                borders_layout="HORIZONTAL_LINES",
                cell_fill_color=_ALT_ROW,
                cell_fill_mode="ROWS",
            ) as tbl:
                hdr = tbl.row()
                for col in analytics.columns:
                    hdr.cell(sanitize_pdf_text(col.label))
                for row in rows:
                    r = tbl.row()
                    for col in analytics.columns:
                        r.cell(_format_pdf_cell_value(row.get(col.key), col.data_type))

        pdf.output(str(tmp_path))
        tmp_path.replace(target_path)
        return len(rows)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        target_path.unlink(missing_ok=True)
        raise
