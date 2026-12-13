"""Report template configuration — the ONE place to edit report wording.

Column headings, title-block fields and signature lines for the NBA-style
attainment report live here. Change a heading here and both the Excel and
PDF exports change together (no duplicated literals in builders/UI).
"""

# Column headings by internal field name (used in Excel + PDF exports).
REPORT_HEADINGS = {
    "co_code": "CO",
    "direct_pct": "Direct %",
    "indirect_pct": "Indirect %",
    "combined_pct": "Combined %",
    "combined_level": "Level",
    "is_weak": "Weak CO",
    "suggested_action": "Suggested action",
    "students_with_data": "Students with data",
    "po_code": "PO/PSO",
    "attainment_pct": "Attainment %",
    "level": "Level",
    "cos_contributing": "COs contributing",
    "weight": "Weight",
}

# Title-block fields stored in the DB config table (report_* keys).
# (config key, display label)
TITLE_BLOCK_FIELDS = [
    ("report_institution", "Institution"),
    ("report_department", "Department"),
    ("report_program", "Program"),
    ("report_faculty_name", "Faculty name"),
    ("report_regulation", "Regulation"),
]
REPORT_SETTING_KEYS = [k for k, _label in TITLE_BLOCK_FIELDS]

SIGNATURE_LINES = ["Faculty", "HoD", "IQAC"]

# This export is a working format only — never claim it is official.
FORMAT_NOTE = "Format to be aligned with AITAM IQAC template"
