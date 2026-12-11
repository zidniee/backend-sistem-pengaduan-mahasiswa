"""Non-blocking PDF (fpdf2), XLSX (openpyxl write_only), and CSV (formula-safe) exporters."""

import csv
from datetime import date, datetime, timezone
import io
from pathlib import Path
import re
from typing import Any, Dict, List, Optional
import unicodedata
import uuid

from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.config import settings
from app.modules.advocacy.models import FormatEkspor
from app.modules.reports.analytics import CompiledReportAnalytics
from app.modules.reports.schemas import ResolvedReportContext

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


def _coerce_excel_cell_value(raw_val: Any, col_type: str) -> tuple[Any, Optional[str]]:
    """Preserve real numeric & datetime Excel cell types without triggering Excel formulas."""
    if raw_val is None:
        return None, None
    if isinstance(raw_val, bool):
        return ("Ya" if raw_val else "Tidak"), None
    if col_type == "integer" and isinstance(raw_val, (int, float)):
        return int(raw_val), "#,##0"
    if col_type == "number" and isinstance(raw_val, (int, float)):
        return round(float(raw_val), 2), "#,##0.00"
    if isinstance(raw_val, datetime):
        return raw_val.replace(tzinfo=None), "yyyy-mm-dd hh:mm"
    if isinstance(raw_val, date):
        return raw_val, "yyyy-mm-dd"
    if isinstance(raw_val, str):
        if col_type == "datetime" and _ISO_DT_RE.match(raw_val):
            try:
                parsed = datetime.fromisoformat(raw_val.replace("Z", "+00:00"))
                return parsed.astimezone(timezone.utc).replace(tzinfo=None), "yyyy-mm-dd hh:mm"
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
    """Institutional DPM UMS landscape PDF document with repeating headers/footers."""

    def __init__(
        self,
        *,
        doc_number: str,
        report_title: str,
        generated_utc_str: str,
    ) -> None:
        super().__init__(orientation="L", unit="mm", format="A4")
        self.doc_number = sanitize_pdf_text(doc_number)
        self.report_title = sanitize_pdf_text(report_title)
        self.generated_utc_str = sanitize_pdf_text(generated_utc_str)
        self.alias_nb_pages()
        self.set_auto_page_break(auto=True, margin=14)
        self.set_margins(left=10, top=12, right=10)

    def header(self) -> None:
        self.set_font("Helvetica", "B", 10)
        self.set_text_color(20, 45, 90)
        self.cell(
            0,
            5,
            sanitize_pdf_text(settings.ORG_NAME),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        self.set_font("Helvetica", "B", 12)
        self.set_text_color(15, 23, 42)
        self.cell(0, 6, self.report_title, new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(180, 190, 205)
        self.line(10, self.get_y() + 1, self.w - 10, self.get_y() + 1)
        self.ln(4)

    def footer(self) -> None:
        self.set_y(-11)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(100, 116, 139)
        self.cell(
            0,
            6,
            sanitize_pdf_text(
                f"Dokumen: {self.doc_number}  |  Dibuat (UTC): {self.generated_utc_str}  |  Halaman {self.page_no()}/{{nb}}"
            ),
            align="R",
        )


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
    ts = ctx.generated_at_utc.strftime("%Y%m%d_%H%M%SZ")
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
) -> WriteOnlyCell:
    """Create a plain string WriteOnlyCell (`data_type='s'`) so Excel never evaluates formulas."""
    text_val = value if isinstance(value, str) else ("" if value is None else str(value))
    cell = WriteOnlyCell(ws, value=text_val)
    cell.data_type = "s"
    if font is not None:
        cell.font = font
    if fill is not None:
        cell.fill = fill
    return cell


def render_xlsx_file_sync(
    *,
    target_path: Path,
    ctx: ResolvedReportContext,
    analytics: CompiledReportAnalytics,
    rows: List[Dict[str, Any]],
    nomor_dokumen: str,
) -> int:
    """Write a 3-sheet OpenXML workbook using `openpyxl(write_only=True)` in worker thread."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(f"{target_path.suffix}.tmp")

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", start_color="1E3A8A", end_color="1E3A8A")
    bold_font = Font(bold=True)

    try:
        wb = Workbook(write_only=True)

        # 1. Sheet Ringkasan
        ws_sum = wb.create_sheet(title="Ringkasan")
        ws_sum.column_dimensions["A"].width = 32
        ws_sum.column_dimensions["B"].width = 24
        ws_sum.column_dimensions["C"].width = 16
        ws_sum.column_dimensions["D"].width = 48
        ws_sum.column_dimensions["E"].width = 36

        def _bold_row(vals: list[Any]) -> list[WriteOnlyCell]:
            return [_make_xl_text_cell(ws_sum, v, font=bold_font) for v in vals]

        ws_sum.append(_bold_row([settings.ORG_NAME]))
        ws_sum.append(_bold_row([analytics.title]))
        ws_sum.append([_make_xl_text_cell(ws_sum, "Nomor Dokumen"), _make_xl_text_cell(ws_sum, nomor_dokumen)])
        ws_sum.append([_make_xl_text_cell(ws_sum, "Jenis Laporan"), _make_xl_text_cell(ws_sum, ctx.report_type.value)])
        ws_sum.append([_make_xl_text_cell(ws_sum, "Periode Efektif (UTC)"), _make_xl_text_cell(ws_sum, ctx.period_label)])
        ws_sum.append([_make_xl_text_cell(ws_sum, "Mode Privasi Efektif"), _make_xl_text_cell(ws_sum, ctx.effective_privacy_mode.value)])
        if ctx.privacy_enforced_reason:
            ws_sum.append([_make_xl_text_cell(ws_sum, "Catatan Privasi"), _make_xl_text_cell(ws_sum, ctx.privacy_enforced_reason)])
        ws_sum.append([_make_xl_text_cell(ws_sum, "Filter Diterapkan"), _make_xl_text_cell(ws_sum, ctx.to_filter_summary_str())])
        ws_sum.append([_make_xl_text_cell(ws_sum, "Dibuat Pada (UTC)"), _make_xl_text_cell(ws_sum, ctx.generated_at_utc.strftime("%Y-%m-%d %H:%M:%SZ"))])
        ws_sum.append([_make_xl_text_cell(ws_sum, "Jumlah Record Detail"), len(rows)])
        ws_sum.append([])

        kpi_headers = ["Indikator KPI", "Nilai / Status", "Satuan", "Rumus / Sumber", "Pembanding Periode Sebelumnya"]
        ws_sum.append(
            [_make_xl_text_cell(ws_sum, h, font=header_font, fill=header_fill) for h in kpi_headers]
        )

        for kpi in analytics.kpis:
            if kpi.value is not None:
                val_cell = WriteOnlyCell(ws_sum, value=kpi.value)
                if isinstance(kpi.value, (int, float)):
                    val_cell.number_format = "#,##0.00" if "." in str(kpi.value) else "#,##0"
            else:
                val_cell = _make_xl_text_cell(ws_sum, kpi.display_text or "Belum Tersedia")
            comp_txt = "-"
            if kpi.comparison is not None:
                comp_txt = (
                    f"{kpi.comparison.previous_period_label}: prev={kpi.comparison.previous_value}, "
                    f"delta={kpi.comparison.delta}"
                )
                if kpi.comparison.delta_percent is not None:
                    comp_txt += f" ({kpi.comparison.delta_percent:+.2f}%)"
            ws_sum.append(
                [
                    _make_xl_text_cell(ws_sum, kpi.label),
                    val_cell,
                    _make_xl_text_cell(ws_sum, kpi.unit),
                    _make_xl_text_cell(ws_sum, kpi.formula),
                    _make_xl_text_cell(ws_sum, comp_txt),
                ]
            )

        # 2. Sheet Data Detail
        ws_data = wb.create_sheet(title="Data")
        for idx, col in enumerate(analytics.columns, start=1):
            width = max(18, min(42, len(col.label) + 6))
            ws_data.column_dimensions[get_column_letter(idx)].width = width

        ws_data.append(
            [
                _make_xl_text_cell(ws_data, col.label, font=header_font, fill=header_fill)
                for col in analytics.columns
            ]
        )

        if not rows:
            ws_data.append(
                [_make_xl_text_cell(ws_data, "Tidak ada data detail yang sesuai dengan filter yang dipilih.")]
            )
        else:
            for row in rows:
                xl_row = []
                for col in analytics.columns:
                    coerced, num_fmt = _coerce_excel_cell_value(row.get(col.key), col.data_type)
                    if isinstance(coerced, str):
                        cell = _make_xl_text_cell(ws_data, coerced)
                    else:
                        cell = WriteOnlyCell(ws_data, value=coerced)
                    if num_fmt is not None:
                        cell.number_format = num_fmt
                    xl_row.append(cell)
                ws_data.append(xl_row)

        # 3. Sheet Analisis (Chart Aggregations)
        ws_ana = wb.create_sheet(title="Analisis")
        ws_ana.column_dimensions["A"].width = 34
        ws_ana.column_dimensions["B"].width = 24
        ws_ana.column_dimensions["C"].width = 20
        ws_ana.column_dimensions["D"].width = 18

        for chart in analytics.charts:
            ws_ana.append([_make_xl_text_cell(ws_ana, f"[{chart.type.upper()}] {chart.title}")])
            ch_hdrs = [chart.x_key] + [s.label for s in chart.series]
            ws_ana.append(
                [_make_xl_text_cell(ws_ana, ch_h, font=header_font, fill=header_fill) for ch_h in ch_hdrs]
            )

            if not chart.data:
                ws_ana.append([_make_xl_text_cell(ws_ana, "(Belum ada data agregasi)")])
            else:
                for point in chart.data:
                    raw_x = point.get(chart.x_key, "-")
                    pts: list[Any] = [
                        _make_xl_text_cell(ws_ana, "-" if raw_x is None else str(raw_x))
                    ]
                    for s in chart.series:
                        v = point.get(s.key)
                        if isinstance(v, str):
                            c = _make_xl_text_cell(ws_ana, v)
                        else:
                            c = WriteOnlyCell(ws_ana, value=v)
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
    """Write a structured institutional A4 landscape PDF document using `fpdf2`."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(f"{target_path.suffix}.tmp")
    gen_str = ctx.generated_at_utc.strftime("%Y-%m-%d %H:%M:%SZ")

    try:
        pdf = _DpmReportPdf(
            doc_number=nomor_dokumen,
            report_title=analytics.title,
            generated_utc_str=gen_str,
        )
        pdf.add_page()

        # Metadata summary block
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(30, 41, 59)
        meta_lines = [
            f"Jenis Laporan   : {ctx.report_type.value} | Periode UTC: {ctx.period_label}",
            f"Mode Privasi    : {ctx.effective_privacy_mode.value} | Total Record: {len(rows)}",
            f"Filter Diterapkan: {ctx.to_filter_summary_str()}",
        ]
        if ctx.privacy_enforced_reason:
            meta_lines.append(f"Catatan Privasi : {ctx.privacy_enforced_reason}")
        for line in meta_lines:
            pdf.multi_cell(0, 4.5, sanitize_pdf_text(line), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)

        # KPI Summary Section
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "Ringkasan KPI & Perbandingan", new_x="LMARGIN", new_y="NEXT")
        with pdf.table(
            col_widths=(62, 34, 24, 92, 65),
            text_align=("LEFT", "RIGHT", "LEFT", "LEFT", "LEFT"),
            line_height=5,
        ) as kpi_table:
            hdr = kpi_table.row()
            for label in ("Indikator", "Nilai", "Satuan", "Rumus", "Pembanding"):
                hdr.cell(label)
            for kpi in analytics.kpis:
                r = kpi_table.row()
                val_txt = (
                    f"{kpi.value:,.2f}"
                    if isinstance(kpi.value, float) and not kpi.value.is_integer()
                    else (f"{int(kpi.value):,}" if isinstance(kpi.value, (int, float)) else (kpi.display_text or "Belum Tersedia"))
                )
                if kpi.display_text and isinstance(kpi.value, (int, float)) and kpi.key in ("kategori_isu_dominan", "unit_tujuan_tersering"):
                    val_txt = f"{kpi.display_text} ({int(kpi.value)})"
                comp_txt = "-"
                if kpi.comparison is not None:
                    comp_txt = f"vs {kpi.comparison.previous_value} (delta {kpi.comparison.delta})"
                r.cell(sanitize_pdf_text(kpi.label))
                r.cell(sanitize_pdf_text(val_txt))
                r.cell(sanitize_pdf_text(kpi.unit))
                r.cell(sanitize_pdf_text(kpi.formula))
                r.cell(sanitize_pdf_text(comp_txt))
        pdf.ln(4)

        # Key Chart Highlights Section
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "Ringkasan Data Grafik", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8)
        for chart in analytics.charts[:4]:
            if not chart.data:
                summary_str = "Belum ada data agregasi."
            else:
                preview_pts = []
                for pt in chart.data[:6]:
                    x_v = sanitize_pdf_text(pt.get(chart.x_key))
                    vals = ", ".join(
                        f"{s.label}: {sanitize_pdf_text(pt.get(s.key))}" for s in chart.series
                    )
                    preview_pts.append(f"{x_v} ({vals})")
                summary_str = " | ".join(preview_pts)
            pdf.multi_cell(
                0,
                4.2,
                sanitize_pdf_text(f"- {chart.title}: {summary_str}"),
                new_x="LMARGIN",
                new_y="NEXT",
            )
        pdf.ln(4)

        # Detail Table Section
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "Tabel Detail Laporan", new_x="LMARGIN", new_y="NEXT")
        if not rows:
            pdf.set_font("Helvetica", "I", 9)
            pdf.cell(
                0,
                7,
                sanitize_pdf_text("Tidak ada data detail untuk filter dan periode yang dipilih."),
                new_x="LMARGIN",
                new_y="NEXT",
            )
        else:
            col_count = len(analytics.columns)
            usable_w = 277.0
            col_widths = tuple(round(usable_w / col_count, 2) for _ in range(col_count))
            pdf.set_font("Helvetica", "", 7.5)
            with pdf.table(col_widths=col_widths, line_height=4.5, repeat_headings=1) as tbl:
                hdr = tbl.row()
                for col in analytics.columns:
                    hdr.cell(sanitize_pdf_text(col.label))
                for row in rows:
                    r = tbl.row()
                    for col in analytics.columns:
                        cell_val = row.get(col.key)
                        r.cell(sanitize_pdf_text("-" if cell_val is None else str(cell_val)[:180]))

        pdf.output(str(tmp_path))
        tmp_path.replace(target_path)
        return len(rows)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        target_path.unlink(missing_ok=True)
        raise
