"""CSV, XLSX and PDF export, and BoQ import."""

import csv
import datetime as dt
import io
import re
from collections.abc import Iterable, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, Any

from fpdf import FPDF
from fpdf.fonts import FontFace
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from ..core.errors import Invalid
from ..core.storage import guard_zip
from ..core.units import UNIT_CODES
from . import labels

FONTS = Path(__file__).parent.parent / "assets"
TYPES = {"csv": "text/csv; charset=utf-8", "pdf": "application/pdf",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def _safe(value: Any) -> Any:
    """Stop spreadsheet programs from running text that starts like a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_csv(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    for row in rows:
        writer.writerow(["" if v is None else f"{v:f}" if isinstance(v, Decimal) else _safe(v) for v in row])
    return out.getvalue().encode("utf-8-sig")


def to_xlsx(title: str, header: Sequence[str], rows: Iterable[Sequence[Any]], notes: Sequence[str] = (),
            language: str = "en") -> bytes:
    # Streamed row by row: a normal sheet searches itself for its last row, which took minutes with 10,000 rows.
    book = Workbook(write_only=True)
    sheet = book.create_sheet()
    rows = list(rows)
    sheet.sheet_view.rightToLeft = language in labels.RTL
    sheet.title = "".join(c for c in title if c not in r"[]:*?/\ ")[:31] or "Export"
    for i, name in enumerate(header):  # widths and the frozen row have to be written before the first row
        longest = max((len(str(row[i] or "")) for row in rows), default=0)
        sheet.column_dimensions[get_column_letter(i + 1)].width = min(60, max(len(str(name)), longest)) + 3
    sheet.freeze_panes = "A2"

    def cell(value: Any, **style: Any) -> Any:
        made = WriteOnlyCell(sheet, value)
        for name, v in style.items():
            setattr(made, name, v)
        return made

    font, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="16324F")
    sheet.append([cell(h, font=font, fill=fill) for h in header])
    for row in rows:
        sheet.append([cell(v, number_format="#,##0.00####") if isinstance(v, Decimal) else _safe(v) for v in row])
    for note in notes:
        sheet.append([])
        sheet.append([_safe(note)])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _rtl(text: str) -> bool:
    return any("\u0590" <= c <= "\u08ff" for c in text)


def _number(value: Decimal) -> str:
    """Two decimals, or as many as the value really has: a printed figure is never silently rounded."""
    return f"{value:,.2f}" if value == round(value, 2) else f"{value.normalize():,f}"


def to_pdf(title: str, subtitle: str, header: Sequence[str], rows: Iterable[Sequence[Any]],
           widths: Sequence[int], notes: Sequence[str] = (), language: str = "en") -> bytes:
    """Landscape table. Text is shaped with HarfBuzz, so Persian and Arabic join and order correctly."""
    if language in labels.RTL:  # the first column belongs on the right
        header, widths = list(reversed(header)), list(reversed(widths))
        rows = [list(reversed(row)) for row in rows]
    pdf = FPDF(orientation="L", format="A4")
    pdf.add_font("V", "", str(FONTS / "Vazirmatn-Regular.ttf"))
    pdf.add_font("V", "B", str(FONTS / "Vazirmatn-Bold.ttf"))
    pdf.set_text_shaping(True)
    pdf.set_auto_page_break(True, 14)
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.set_font("V", "B", 15)
    pdf.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT", align="R" if _rtl(title) else "L")
    pdf.set_font("V", "", 9)
    pdf.set_text_color(90, 100, 110)
    pdf.multi_cell(0, 5, subtitle, new_x="LMARGIN", new_y="NEXT", align="R" if _rtl(subtitle) else "L")
    pdf.ln(3)
    pdf.set_text_color(20, 24, 28)
    pdf.set_font("V", "", 8)
    head = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=(22, 50, 79))
    with pdf.table(col_widths=tuple(widths), headings_style=head, line_height=5, borders_layout="HORIZONTAL_LINES",
                   text_align="LEFT") as table:
        table.row([str(h) for h in header])
        for row in rows:
            line = table.row()
            for v in row:
                shown = "" if v is None else _number(v) if isinstance(v, Decimal) else str(v)
                line.cell(shown, align="R" if isinstance(v, Decimal) or _rtl(shown) else "L")
    pdf.ln(3)
    for note in notes:
        pdf.multi_cell(0, 5, note, new_x="LMARGIN", new_y="NEXT", align="R" if _rtl(note) else "L")
    return bytes(pdf.output())


def render(kind: str, title: str, subtitle: str, header: Sequence[str], rows: Sequence[Sequence[Any]],
           widths: Sequence[int], notes: Sequence[str] = (), language: str = "en") -> bytes:
    if kind == "csv":
        return to_csv(header, rows)
    if kind == "xlsx":
        return to_xlsx(title, header, rows, notes, language)
    if kind == "pdf":
        return to_pdf(title, subtitle, header, rows, widths, notes, language)
    raise Invalid("Choose csv, xlsx or pdf")


IMPORT_COLUMNS = {"section", "code", "description", "unit", "quantity", "waste_percent", "material_rate",
                  "labour_rate", "equipment_rate", "other_rate"}
_NUMERIC = IMPORT_COLUMNS - {"section", "code", "description", "unit"}
MAX_ROWS = 50_000
MAX_CSV = 50 * 1024 * 1024


def read_table(file: IO[bytes], name: str, required: set[str], accepted: set[str]) -> list[tuple[int, dict[str, Any]]]:
    """Rows of a CSV or Excel file with their row numbers. The first row must name the columns."""
    if name.lower().endswith(".xlsx"):
        guard_zip(file)
        file.seek(0)
        try:
            sheet = load_workbook(file, read_only=True, data_only=True).active
        except Exception:
            raise Invalid("The workbook could not be read") from None
        table: list[tuple[Any, ...]] = [tuple(r) for r in sheet.iter_rows(values_only=True, max_row=MAX_ROWS + 2)]  # type: ignore[union-attr]
    elif name.lower().endswith(".csv"):
        try:
            raw_text = file.read(MAX_CSV + 1)
            if len(raw_text) > MAX_CSV:
                raise Invalid(f"The file is larger than {MAX_CSV // 1024**2} MB", code="too_large")
            content = raw_text.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Invalid("Save the CSV file as UTF-8 and try again") from None
        table = [tuple(r) for r in csv.reader(io.StringIO(content))][: MAX_ROWS + 2]
    else:
        raise Invalid("Upload a .csv or .xlsx file")
    if len(table) > MAX_ROWS + 1:  # never import a part of a file as if it were the whole
        raise Invalid(f"The file has more than {MAX_ROWS:,} rows. Split it, or remove empty formatted rows.", code="too_many_rows")
    if len(table) < 2:
        raise Invalid("The file has no data rows")
    # A file exported in any language can be imported again.
    known = {labels.label(lang, c).lower(): c for lang in labels.LANGUAGES for c in accepted}
    given = [str(h or "").strip().lower() for h in table[0]]
    header = [known.get(h, h.replace(" ", "_")) for h in given]
    if required - set(header):
        raise Invalid(f"The first row is missing these columns: {', '.join(sorted(required - set(header)))}",
                      details={"accepted": sorted(accepted)})
    rows = ((n, {h: v for h, v in zip(header, raw, strict=False) if h in accepted and v not in (None, "")})
            for n, raw in enumerate(table[1:], 2))
    return [(n, cells) for n, cells in rows if cells]


def refuse(errors: list[dict[str, Any]]) -> None:
    if errors:
        raise Invalid(f"{len(errors)} problems were found. Nothing was imported.", details={"rows": errors[:50]})


def read_boq(file: IO[bytes], name: str) -> list[dict[str, Any]]:
    """Parse a BoQ table; every problem is reported with its row number."""
    rows, errors = [], []
    for number, cells in read_table(file, name, {"code", "description", "unit", "quantity"}, set(IMPORT_COLUMNS)):
        row: dict[str, Any] = {}
        for key, value in cells.items():
            if key in _NUMERIC:
                try:
                    text = str(value).strip()
                    if "," in text:
                        # "1,5" and "1,500" mean different things in different countries, so only accept what is certain.
                        if not re.fullmatch(r"-?\d{1,3}(,\d{3})+\.\d+|-?\d{1,3}(,\d{3}){2,}", text):
                            errors.append({"row": number, "message":
                                           f"{key}: {text!r} is ambiguous. Use a point for decimals and no commas"})
                            continue
                        text = text.replace(",", "")
                    row[key] = Decimal(text)
                    row[key] = round(row[key], 6 if key == "quantity" else 4)
                except InvalidOperation:
                    errors.append({"row": number, "message": f"{key}: {value!r} is not a number"})
            else:
                row[key] = str(value).strip()
        if row.get("unit") and row["unit"] not in UNIT_CODES:
            errors.append({"row": number, "message": f"unit: {row['unit']!r} is not a known unit code"})
        for key in ("code", "description", "unit"):
            if not row.get(key):
                errors.append({"row": number, "message": f"{key} is empty"})
        rows.append(row)
    refuse(errors)
    return rows


SCHEDULE_COLUMNS = ("code", "name", "duration_days", "milestone", "predecessors", "not_before", "deadline", "wbs_code")
# A space before the kind is required: without it the code "A-20" would read as A with a lag, and "BFF" as B, FF.
_LINK = re.compile(r"(?P<code>.+?)(?:\s+(?P<kind>FS|SS|FF|SF)(?:\s*(?P<lag>[+-]\s*\d{1,4})\s*d?)?)?", re.IGNORECASE)


def _day(value: Any) -> dt.date:
    return value.date() if isinstance(value, dt.datetime) else dt.date.fromisoformat(str(value).strip())


def read_schedule(file: IO[bytes], name: str) -> list[dict[str, Any]]:
    """Activities with links written the way planners write them: ``A10; A20 SS+3; A30 FF-2`` (working days)."""
    rows, errors, seen = [], [], set()
    for number, cells in read_table(file, name, {"code", "name"}, set(SCHEDULE_COLUMNS)):
        def problem(message: str, at: int = number) -> None:
            errors.append({"row": at, "message": message})
        row: dict[str, Any] = {"row": number, "code": str(cells.get("code", "")).strip(),
                               "name": str(cells.get("name", "")).strip(), "links": [],
                               "wbs_code": str(cells.get("wbs_code", "")).strip() or None,
                               "is_milestone": str(cells.get("milestone", "")).strip().lower() in ("yes", "true", "1")}
        for key in ("code", "name"):
            if not row[key]:
                problem(f"{key} is empty")
        if row["code"] in seen:
            problem(f"code: {row['code']!r} is used twice")
        seen.add(row["code"])
        days = str(cells.get("duration_days", "0" if row["is_milestone"] else "1")).strip()
        if re.fullmatch(r"\d{1,4}(\.0+)?", days):
            row["duration_days"] = 0 if row["is_milestone"] else int(float(days))
        else:
            problem(f"duration_days: {days!r} is not a whole number of working days")
        for key in ("not_before", "deadline"):
            if key in cells:
                try:
                    row[key] = _day(cells[key])
                except ValueError:
                    problem(f"{key}: {str(cells[key])!r} is not a date like 2026-01-31")
        for part in filter(None, (x.strip() for x in str(cells.get("predecessors", "")).split(";"))):
            found = _LINK.fullmatch(part)
            assert found  # the pattern accepts any non-empty text; unknown codes are reported by the caller
            row["links"].append((found["code"].strip(), (found["kind"] or "FS").upper(),
                                 int((found["lag"] or "0").replace(" ", ""))))
        rows.append(row)
    refuse(errors)
    return rows
