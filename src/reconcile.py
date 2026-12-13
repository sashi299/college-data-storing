"""Reconciliation diff logic (pure, testable). Never adjusts values."""
import pandas as pd


def reconciliation_table(faculty_df: pd.DataFrame, app_values: dict, tolerance: float = 0.01):
    """Side-by-side faculty vs app values.

    faculty_df columns: [CO or PO, faculty_value] (first two columns used;
    a column literally named faculty_value is preferred for the value).
    app_values: {code: float} from src.attainment.compute_attainment.
    Returns DataFrame: code, faculty_value, app_value, abs_diff, status
    status in {match, mismatch, missing in app, missing faculty value}.
    """
    if faculty_df is None or len(faculty_df.columns) == 0:
        return pd.DataFrame(columns=["code", "faculty_value", "app_value", "abs_diff", "status"])
    code_col = faculty_df.columns[0]
    if "faculty_value" in faculty_df.columns:
        val_col = "faculty_value"
    elif len(faculty_df.columns) > 1:
        val_col = faculty_df.columns[1]
    else:
        val_col = code_col
    faculty = {}
    for _, r in faculty_df.iterrows():
        code = str(r[code_col]).strip()
        if not code or code.lower() == "nan":
            continue
        try:
            faculty[code] = float(r[val_col])
        except (TypeError, ValueError):
            faculty[code] = None
    rows = []
    codes = list(faculty.keys()) + [c for c in app_values if c not in faculty]
    for code in codes:
        fv = faculty.get(code)
        av = app_values.get(code)
        if fv is None and code in faculty:
            rows.append((code, None, av, None, "missing faculty value"))
        elif av is None:
            rows.append((code, fv, None, None, "missing in app"))
        elif fv is None:
            rows.append((code, None, av, None, "missing faculty value"))
        else:
            diff = abs(av - fv)
            rows.append((code, fv, av, diff, "match" if diff <= float(tolerance) else "mismatch"))
    return pd.DataFrame(rows, columns=["code", "faculty_value", "app_value", "abs_diff", "status"])


def parse_per_student_df(faculty_df):
    """Normalize a per-student faculty sheet to (roll, co_code, faculty_pct).

    Accepts columns containing roll/student, a CO column, and a
    percent/score/value column (case-insensitive). Returns None when the
    sheet does not look per-student. Values stay strings here; numeric
    conversion happens in per_student_comparison.
    """
    if faculty_df is None or len(faculty_df.columns) == 0:
        return None
    lower = {str(c).strip().lower(): c for c in faculty_df.columns}

    def pick(*needles):
        for low, orig in lower.items():
            if any(n in low for n in needles):
                return orig
        return None

    roll_col = pick("roll", "student")
    co_col = pick("co_code", "course outcome") or pick("co")
    val_col = pick("percent", "score", "faculty_value", "value", "pct")
    if not (roll_col and co_col and val_col) or len({roll_col, co_col, val_col}) < 3:
        return None
    out = pd.DataFrame({
        "roll": faculty_df[roll_col].astype(str).str.strip(),
        "co_code": faculty_df[co_col].astype(str).str.strip(),
        "faculty_pct": faculty_df[val_col],
    })
    out = out[(out["roll"] != "") & (out["co_code"] != "") & (out["co_code"].str.lower() != "nan")]
    return out.reset_index(drop=True)


def per_student_comparison(app_per_student: dict, faculty_df, tolerance: float = 0.01):
    """Compare faculty per-student CO% against app per-student CO%.

    app_per_student: {(roll, co_code): pct} built from attainment_trace.
    Returns (table, first_divergent) where table has roll, co_code,
    faculty_pct, app_pct, abs_diff, status and first_divergent is the
    first mismatching row (in faculty-sheet order) as a dict, or None.
    The per-student step is the FIRST step of the calculation chain, so
    the first divergent row locates the earliest divergence. Never
    adjusts any value.
    """
    norm = parse_per_student_df(faculty_df)
    if norm is None:
        return (pd.DataFrame(columns=["roll", "co_code", "faculty_pct", "app_pct",
                                       "abs_diff", "status"]), None)
    rows = []
    for _, r in norm.iterrows():
        key = (str(r["roll"]).strip(), str(r["co_code"]).strip())
        try:
            fv = float(r["faculty_pct"])
        except (TypeError, ValueError):
            fv = None
        av = app_per_student.get(key)
        if fv is None:
            rows.append((key[0], key[1], None, av, None, "missing faculty value"))
        elif av is None:
            rows.append((key[0], key[1], fv, None, None, "missing in app"))
        else:
            diff = abs(float(av) - fv)
            rows.append((key[0], key[1], fv, float(av), diff,
                         "match" if diff <= float(tolerance) else "mismatch"))
    table = pd.DataFrame(rows, columns=["roll", "co_code", "faculty_pct", "app_pct",
                                        "abs_diff", "status"])
    first = None
    mism = table[table["status"] == "mismatch"] if len(table) else table
    if len(mism):
        first = mism.iloc[0].to_dict()
    return table, first


def _fmt_pct(value, decimals=2):
    if value is None:
        return "—"
    try:
        return f"{float(value):.{int(decimals)}f}"
    except (TypeError, ValueError):
        return str(value)


TRACE_STEPS = ["Per-student CO %", "Students meeting target", "Direct %", "Indirect %",
               "Combined %", "Level", "PO roll-up"]


def trace_table(trace, code, faculty_value=None, tolerance=0.01, per_student_divergent=None):
    """Readable step table for one mismatched CO/PO code.

    One row per calculation step (per-student -> count>=target -> direct ->
    indirect -> combined -> level -> PO), built only from the app trace
    (src.attainment.attainment_trace). Returns (table, first_divergent_step_no)
    where table columns are step_no, step, app_value, faculty_value, note.

    First divergent step: the per-student step when the faculty sheet gave
    per-student values that diverge for this code; otherwise the final-value
    step (Combined % for a CO, PO attainment % for a PO) — the earliest step
    for which a faculty value exists. Nothing is adjusted.
    """
    code = str(code)
    cfg = (trace or {}).get("config", {}) if isinstance(trace, dict) else {}
    dec = cfg.get("rounding_decimals", 2)
    target = cfg.get("target_percent", "")
    cos = (trace or {}).get("cos", {})
    pos = (trace or {}).get("pos", {})
    div = per_student_divergent or {}
    div_here = (str(div.get("co_code", "")) == code) if div else False

    def _per_student_note(co):
        info = cos.get(str(co), {})
        pcts = [v for v in (info.get("per_student_pct") or {}).values() if v is not None]
        if not pcts:
            return "no per-student data"
        return f"{len(pcts)} student(s), min {_fmt_pct(min(pcts), dec)}%, max {_fmt_pct(max(pcts), dec)}%"

    def _count_note(co):
        info = cos.get(str(co), {})
        if info.get("count_ge_target") is None:
            return "class-average method — count not used"
        return f"{info.get('count_ge_target')} of {info.get('students')} >= {_fmt_pct(target, 0)}% target"

    rows = []
    if code in cos:
        info = cos[code]
        po_parts = []
        for po, pinfo in sorted(pos.items()):
            for c in pinfo.get("contributions", []):
                if str(c.get("co")) == code:
                    po_parts.append(f"{po} {_fmt_pct(pinfo.get('attainment_pct'), dec)}% "
                                    f"(w{float(c.get('weight', 0)):g})")
        rows = [
            (1, TRACE_STEPS[0], _per_student_note(code),
             (f"{div.get('roll')}: faculty {_fmt_pct(div.get('faculty_pct'), dec)}% vs "
              f"app {_fmt_pct(div.get('app_pct'), dec)}%" if div_here else "not provided"),
             "earliest step — per-student faculty sheet needed"),
            (2, TRACE_STEPS[1], _count_note(code), "not provided", ""),
            (3, TRACE_STEPS[2], _fmt_pct(info.get("direct_stage"), dec), "not provided",
             "method: " + str(cfg.get("attainment_method", ""))),
            (4, TRACE_STEPS[3],
             _fmt_pct(info.get("indirect_stage"), dec) if info.get("indirect_stage") is not None
             else "missing — incomplete",
             "not provided", ""),
            (5, TRACE_STEPS[4], _fmt_pct(info.get("combined_pct"), dec),
             _fmt_pct(faculty_value, dec) if faculty_value is not None else "not provided",
             f"weights direct/indirect {cfg.get('direct_weight','')}/{cfg.get('indirect_weight','')}"),
            (6, TRACE_STEPS[5], str(info.get("level")) if info.get("level") is not None else "—",
             "not provided", f"cutoffs L3/L2/L1 = {cfg.get('level3_cutoff','')}/"
                              f"{cfg.get('level2_cutoff','')}/{cfg.get('level1_cutoff','')}"),
            (7, TRACE_STEPS[6], "; ".join(po_parts) if po_parts else "CO not mapped to any PO/PSO",
             "not provided", ""),
        ]
        final_step, final_app = 5, info.get("combined_pct")
    elif code in pos:
        info = pos[code]
        contrib_cos = [str(c.get("co")) for c in info.get("contributions", [])]
        div_contrib = div if (div and str(div.get("co_code", "")) in contrib_cos) else {}
        rows = [
            (1, TRACE_STEPS[0], "; ".join(f"{co}: {_per_student_note(co)}" for co in contrib_cos),
             (f"{div_contrib.get('roll')} ({div_contrib.get('co_code')}): faculty "
              f"{_fmt_pct(div_contrib.get('faculty_pct'), dec)}% vs app "
              f"{_fmt_pct(div_contrib.get('app_pct'), dec)}%" if div_contrib else "not provided"),
             "contributing COs: " + (", ".join(contrib_cos) or "none")),
            (2, TRACE_STEPS[1], "; ".join(f"{co}: {_count_note(co)}" for co in contrib_cos),
             "not provided", ""),
            (3, TRACE_STEPS[2],
             "; ".join(f"{co}: {_fmt_pct(cos.get(co, {}).get('direct_stage'), dec)}" for co in contrib_cos),
             "not provided", ""),
            (4, TRACE_STEPS[3],
             "; ".join(f"{co}: {_fmt_pct(cos.get(co, {}).get('indirect_stage'), dec)}" for co in contrib_cos),
             "not provided", ""),
            (5, TRACE_STEPS[4],
             "; ".join(f"{co}: {_fmt_pct(cos.get(co, {}).get('combined_pct'), dec)}" for co in contrib_cos),
             "not provided", ""),
            (6, TRACE_STEPS[5], str(info.get("level")) if info.get("level") is not None else "—",
             "not provided", "PO level from the same cutoffs"),
            (7, f"PO roll-up — {code} attainment %", _fmt_pct(info.get("attainment_pct"), dec),
             _fmt_pct(faculty_value, dec) if faculty_value is not None else "not provided",
             f"weighted numerator {info.get('weighted_numerator')} / weight sum {info.get('weight_sum')}"),
        ]
        final_step, final_app = 7, info.get("attainment_pct")
    else:
        return (pd.DataFrame(columns=["step_no", "step", "app_value", "faculty_value", "note"]), None)

    first_div = None
    if div_here or (code in pos and div
                    and str(div.get("co_code", "")) in [str(c.get("co")) for c in pos[code].get("contributions", [])]):
        first_div = 1
    elif faculty_value is not None and final_app is not None \
            and abs(float(final_app) - float(faculty_value)) > float(tolerance):
        first_div = final_step
    return (pd.DataFrame(rows, columns=["step_no", "step", "app_value", "faculty_value", "note"]),
            first_div)
