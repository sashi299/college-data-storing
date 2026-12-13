"""NBA-style attainment report builder (Excel + PDF), template-configurable.

Title block values come from the DB config table (report_* keys, edited in
the Attainment page). Headings come from src/report_config.py only.
This is a working format — docs/TODO.md tracks aligning it with the
official AITAM IQAC template; it must NOT be claimed as the NBA format.
All exported text cells are formula-injection sanitized (src/security.py).
Numbers are the already-computed values from src/attainment.py, formatted
with the same rounding decimals recorded in meta["config_used"].
"""
import io
import xml.sax.saxutils as saxutils

import pandas as pd

from src.report_config import (FORMAT_NOTE, REPORT_HEADINGS, SIGNATURE_LINES,
                               TITLE_BLOCK_FIELDS)
from src.security import sanitize_cell, sanitize_df


def data_label(mode=None):
    """Report data-mode label: 'DEMO DATA ...' in demo mode, 'PILOT ...' in pilot.

    Shown in the title block and in the footer of every Excel/PDF report so
    a printed/downloaded report can never be mistaken for real data (or
    vice versa). Mode defaults to the app mode (APP_MODE env, src.db).
    """
    from src.db import current_mode
    m = str(mode or current_mode()).strip().lower()
    if m == "pilot":
        return "PILOT — real data, local only"
    return "DEMO DATA — synthetic records only"

CO_COLS = ["co_code", "direct_pct", "indirect_pct", "combined_pct",
           "combined_level", "is_weak", "suggested_action", "students_with_data"]
PO_COLS = ["po_code", "attainment_pct", "level", "cos_contributing"]


def _decimals(meta):
    try:
        return int(float(meta.get("config_used", {}).get("rounding_decimals", 2)))
    except (TypeError, ValueError):
        return 2


def _fmt(value, decimals):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return f"{float(value):.{decimals}f}"
    return str(sanitize_cell(str(value)))


def co_po_matrix(co_po_map):
    """CO x PO weight matrix DataFrame (empty-safe)."""
    if co_po_map is None or len(co_po_map) == 0:
        return pd.DataFrame()
    m = co_po_map.copy()
    m["weight"] = pd.to_numeric(m["weight"], errors="coerce").fillna(0)
    return (m.pivot_table(index="co_code", columns="po_code", values="weight",
                          aggfunc="sum", fill_value=0)
            .reset_index().rename_axis(columns=None))


def title_block_rows(title_block, course_code="", course_name="",
                     academic_year="", semester="", mode=None):
    rows = [("Data label", sanitize_cell(data_label(mode)))]
    rows += [(label, sanitize_cell(str((title_block or {}).get(key, "") or "")))
             for key, label in TITLE_BLOCK_FIELDS]
    rows += [("Course code", sanitize_cell(str(course_code or ""))),
             ("Course name", sanitize_cell(str(course_name or ""))),
             ("Academic year", sanitize_cell(str(academic_year or ""))),
             ("Semester", sanitize_cell(str(semester or "")))]
    return rows


def _settings_rows(meta):
    cfg = meta.get("config_used", {}) if meta else {}
    rows = [
        ("Status", "INCOMPLETE" if (meta or {}).get("incomplete") else "complete"),
        ("Target %", cfg.get("target_percent", "")),
        ("Level cutoffs (L3/L2/L1)",
         "/".join(str(cfg.get(k, "")) for k in ("level3_cutoff", "level2_cutoff", "level1_cutoff"))),
        ("Direct/Indirect weights",
         "/".join(str(cfg.get(k, "")) for k in ("direct_weight", "indirect_weight"))),
        ("Method", cfg.get("attainment_method", "")),
        ("Rounding", f"{cfg.get('rounding_mode','')} ({cfg.get('rounding_decimals','')} dp)"),
        ("Settings status", cfg.get("settings_status", "")),
        ("Settings version", (meta or {}).get("settings_version", "")),
        ("Warnings", " | ".join((meta or {}).get("warnings", []))),
        ("Note", FORMAT_NOTE),
    ]
    return [(str(sanitize_cell(str(k))), sanitize_cell(str(v))) for k, v in rows]


def _rename(df, cols):
    df = df.copy() if df is not None else pd.DataFrame()
    keep = [c for c in cols if c in df.columns]
    out = df[keep].copy() if keep else pd.DataFrame({"note": ["No data — incomplete."]})
    return out.rename(columns={c: REPORT_HEADINGS.get(c, c) for c in keep})


def build_report_excel_bytes(co_df, po_df, co_po_map, meta, title_block,
                             course_code="", course_name="", academic_year="", semester="",
                             mode=None):
    label = data_label(mode)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        info = pd.DataFrame(
            title_block_rows(title_block, course_code, course_name, academic_year, semester,
                             mode=mode)
            + _settings_rows(meta)
            + [(f"Signature — {s}", "____________________") for s in SIGNATURE_LINES],
            columns=["field", "value"])
        sanitize_df(info).to_excel(xl, sheet_name="Title_and_Settings", index=False)
        sanitize_df(_rename(co_df, CO_COLS)).to_excel(xl, sheet_name="CO_Attainment", index=False)
        matrix = co_po_matrix(co_po_map)
        (sanitize_df(matrix) if len(matrix)
         else pd.DataFrame({"note": ["No CO-PO mapping — incomplete."]})
         ).to_excel(xl, sheet_name="CO_PO_Matrix", index=False)
        sanitize_df(_rename(po_df, PO_COLS)).to_excel(xl, sheet_name="PO_PSO_Attainment", index=False)
        if co_df is not None and len(co_df) and "is_weak" in co_df.columns:
            weak = co_df[co_df["is_weak"].astype(bool)]
            weak_df = _rename(weak, ["co_code", "combined_pct", "combined_level", "suggested_action"])
        else:
            weak_df = pd.DataFrame({"note": ["No weak COs, or no data — incomplete if no CO data."]})
        sanitize_df(weak_df).to_excel(xl, sheet_name="Weak_COs_and_Actions", index=False)
        # Footer on every sheet: the data-mode label (DEMO DATA / PILOT).
        for ws in xl.book.worksheets:
            ws.oddFooter.center.text = label
            ws.oddFooter.center.size = 9
    return buf.getvalue()


def _pdf_table(doc, data, col_widths=None, styles=None):
    """Append a table whose cells are Paragraphs (text wraps, never squeezes
    or runs off the page) with explicit column widths."""
    from reportlab.platypus import Paragraph, Table, TableStyle
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet

    ss = getSampleStyleSheet()
    cell_style = ParagraphStyle(
        "report_cell", parent=ss["Normal"], fontSize=8.5, leading=10.5)
    head_style = ParagraphStyle(
        "report_head", parent=cell_style, fontName="Helvetica-Bold", textColor=colors.white)
    wrapped = []
    for ri, row in enumerate(data):
        out_row = []
        for cell in row:
            if isinstance(cell, Paragraph):
                out_row.append(cell)
            else:
                out_row.append(Paragraph(str(cell), head_style if ri == 0 else cell_style))
        wrapped.append(out_row)
    t = Table(wrapped, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F766E")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    doc.append(t)


def _esc(text):
    return saxutils.escape(str(sanitize_cell(str(text))))


def build_report_pdf_bytes(co_df, po_df, co_po_map, meta, title_block,
                           course_code="", course_name="", academic_year="", semester="",
                           mode=None):
    # Landscape A4: the CO table has 8 columns incl. long action text;
    # portrait squeezed/overlapped it (manual-capture defect).
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer)
    from reportlab.lib.styles import getSampleStyleSheet

    label = data_label(mode)
    buf = io.BytesIO()
    _pg = landscape(A4)
    _usable = _pg[0] - 28 * mm  # left+right margins
    doc = SimpleDocTemplate(buf, pagesize=_pg, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=16 * mm,
                            title=f"CO-PO Attainment — {course_code} — {label}")
    styles = getSampleStyleSheet()
    dec = _decimals(meta)
    story = []
    story.append(Paragraph(_esc(f"CO-PO Attainment Report — {course_code} ({label})"),
                           styles["Title"]))
    story.append(Spacer(1, 3 * mm))
    kv_widths = [55 * mm, _usable - 55 * mm]
    tb = [[_esc(k), _esc(v)] for k, v in
          title_block_rows(title_block, course_code, course_name, academic_year, semester,
                           mode=mode)]
    _pdf_table(story, [[_esc("Field"), _esc("Value")]] + tb, kv_widths)
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("Settings used", styles["Heading2"]))
    st_rows = [[_esc(k), _esc(v)] for k, v in _settings_rows(meta)]
    _pdf_table(story, [[_esc("Field"), _esc("Value")]] + st_rows, kv_widths)
    story.append(PageBreak())  # CO table starts on its own landscape page
    story.append(Paragraph("CO attainment", styles["Heading2"]))
    if co_df is not None and len(co_df):
        head = [_esc(REPORT_HEADINGS.get(c, c)) for c in CO_COLS]
        body = [[_esc(_fmt(r.get(c), dec)) for c in CO_COLS] for _, r in co_df.iterrows()]
        # CO_COLS order: co, direct, indirect, combined, level, weak,
        # suggested_action, students_with_data — widths sum to usable width.
        co_w = {"co_code": 16, "direct_pct": 20, "indirect_pct": 21, "combined_pct": 23,
                "combined_level": 15, "is_weak": 15, "suggested_action": 118,
                "students_with_data": 41}
        widths = [co_w.get(c, 20) * mm for c in CO_COLS]
        scale = _usable / sum(widths)
        widths = [w * scale for w in widths]
        _pdf_table(story, [head] + body, widths)
    else:
        story.append(Paragraph("No CO attainment calculated — data incomplete.", styles["Normal"]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("CO-PO matrix (weights)", styles["Heading2"]))
    matrix = co_po_matrix(co_po_map)
    if len(matrix):
        mdata = [[_esc(str(c)) for c in matrix.columns]] + \
                [[_esc(_fmt(v, 0)) for v in row] for row in matrix.itertuples(index=False, name=None)]
        ncols = len(matrix.columns)
        first_w = 35 * mm
        mw = [first_w] + [(_usable - first_w) / max(1, ncols - 1)] * (ncols - 1)
        _pdf_table(story, mdata, mw)
    else:
        story.append(Paragraph("No CO-PO mapping — incomplete.", styles["Normal"]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("PO/PSO attainment", styles["Heading2"]))
    if po_df is not None and len(po_df):
        head = [_esc(REPORT_HEADINGS.get(c, c)) for c in PO_COLS]
        body = [[_esc(_fmt(r.get(c), dec)) for c in PO_COLS] for _, r in po_df.iterrows()]
        po_w = {"po_code": 25, "attainment_pct": 32, "level": 18, "cos_contributing": 194}
        widths = [po_w.get(c, 20) * mm for c in PO_COLS]
        scale = _usable / sum(widths)
        widths = [w * scale for w in widths]
        _pdf_table(story, [head] + body, widths)
    else:
        story.append(Paragraph("No PO/PSO attainment calculated — data incomplete.", styles["Normal"]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("Weak COs and suggested actions", styles["Heading2"]))
    weak = co_df[co_df["is_weak"].astype(bool)] if (co_df is not None and len(co_df)
                                                    and "is_weak" in co_df.columns) else None
    if weak is not None and len(weak):
        for _, r in weak.iterrows():
            story.append(Paragraph(
                _esc(f"{r.get('co_code','')} (combined {_fmt(r.get('combined_pct'), dec)}, "
                     f"level {_fmt(r.get('combined_level'), dec)}): "
                     f"{r.get('suggested_action','')}"), styles["Normal"]))
    else:
        story.append(Paragraph("No weak COs identified in the available data.", styles["Normal"]))
    story.append(Spacer(1, 8 * mm))
    for sig in SIGNATURE_LINES:
        story.append(Paragraph(_esc(f"{sig}: ____________________"), styles["Normal"]))
        story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(_esc(FORMAT_NOTE), styles["Italic"]))

    def _footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(14 * mm, 10 * mm, label)
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(_pg[0] - 14 * mm, 10 * mm,
                               f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()
