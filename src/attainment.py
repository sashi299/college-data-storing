"""CO / PO / PSO attainment — deterministic calculations only.

====================================================================
FORMULAS (this is the contract; tests/test_attainment_known_answer.py
documents the same formulas with a hand-calculated example)
====================================================================
1. Per-student CO score (direct):
     score_pct(student, CO) =
         100 * SUM(marks of questions mapped to CO)
               / SUM(max_marks of questions mapped to CO)

2. Direct attainment for a CO (method is configurable):
   - "pct_students_meet_target" (default):
         direct_pct(CO) = 100 * (#students with score_pct >= target_percent)
                          / (#students who have marks for that CO)
   - "class_average":
         direct_pct(CO) = MEAN(score_pct(student, CO))

3. Indirect attainment for a CO:
         indirect_pct(CO) = MEAN(score_percent in indirect_scores for CO)
   If no indirect data exists: indirect is missing -> combined uses
   direct only and the result is flagged incomplete_indirect=True.
   The system must say "incomplete", never invent a value.

4. Combined CO attainment:
         combined_pct(CO) = (w_direct*direct_pct + w_indirect*indirect_pct)
                            / (w_direct + w_indirect)   [weights renormalised]

5. Attainment LEVEL from any pct, using configurable cutoffs + inclusivity:
         pct >= level3_cutoff -> 3   (or > when level_inclusivity="gt")
         pct >= level2_cutoff -> 2
         pct >= level1_cutoff -> 1
         otherwise -> 0
   Cutoffs come from the DB config table (src.settings) — NBA thresholds
   differ by institution; there are no hardcoded defaults here.

6. PO/PSO attainment:
         po_pct(PO) = SUM(weight(CO->PO) * combined_pct(CO)) / SUM(weight)
   over COs mapped to that PO. Level from the same cutoffs.

7. Weak CO: combined_pct < level2_cutoff (level 0 or 1). Suggested
   actions are rule-based text (see suggest_action), never LLM-generated
   numbers.

8. Rounding (rounding_mode / rounding_decimals from DB config):
   - "final_only" (default): full precision flows through direct ->
     combined -> PO; values are rounded only for the returned/displayed
     fields. Levels are taken from the unrounded values.
   - "every_stage": direct and indirect are rounded first, combined is
     computed (and rounded) from those, PO uses the rounded combined
     values; levels are taken from the rounded stage values.
   Python round() (banker's rounding on floats) is used in both modes.

Settings have ONE source of truth: the `config` table in the DB, loaded via
src.settings.load_attainment_settings(). This module has NO hardcoded
fallback defaults — missing settings raise ValueError.

No LLM is used anywhere in this module.
"""
import io

import pandas as pd


REQUIRED_SETTINGS = (
    "target_percent", "level3_cutoff", "level2_cutoff", "level1_cutoff",
    "direct_weight", "indirect_weight", "attainment_method",
    "rounding_mode", "rounding_decimals", "level_inclusivity",
)


def _validate_settings(config):
    """Settings must come from the DB config table — no fallback exists."""
    if not isinstance(config, dict):
        raise ValueError(
            "Attainment settings are required and must be loaded from the DB "
            "config table via src.settings.load_attainment_settings().")
    missing = [k for k in REQUIRED_SETTINGS if k not in config]
    if missing:
        raise ValueError(
            "Missing attainment setting(s): " + ", ".join(missing)
            + " — load settings from the DB config table "
              "(src.settings.load_attainment_settings); no defaults are assumed.")
    cfg = {}
    for k in ("target_percent", "level3_cutoff", "level2_cutoff",
              "level1_cutoff", "direct_weight", "indirect_weight"):
        cfg[k] = float(config[k])
    cfg["attainment_method"] = str(config["attainment_method"])
    cfg["level_inclusivity"] = str(config.get("level_inclusivity", "ge"))
    if cfg["level_inclusivity"] not in ("ge", "gt"):
        raise ValueError("level_inclusivity must be 'ge' (>=) or 'gt' (>) "
                         f"(got {cfg['level_inclusivity']!r}) — from DB config.")
    cfg["rounding_mode"] = str(config["rounding_mode"])
    cfg["rounding_decimals"] = int(float(config["rounding_decimals"]))
    if cfg["rounding_mode"] not in ("final_only", "every_stage"):
        raise ValueError("rounding_mode must be 'final_only' or 'every_stage' "
                         f"(got {cfg['rounding_mode']!r}) — from DB config.")
    if cfg["attainment_method"] not in ("pct_students_meet_target", "class_average"):
        raise ValueError("attainment_method must be 'pct_students_meet_target' or "
                         f"'class_average' (got {cfg['attainment_method']!r}) — from DB config.")
    if cfg["direct_weight"] + cfg["indirect_weight"] <= 0:
        raise ValueError("direct_weight + indirect_weight must be > 0 (from DB config).")
    for k in ("settings_status",):
        if k in config:
            cfg[k] = config[k]
    return cfg


def _round_stage(value, cfg):
    """Round at this stage only in every_stage mode."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value
    if cfg["rounding_mode"] == "every_stage":
        return round(float(value), cfg["rounding_decimals"])
    return float(value)


def _round_final(value, cfg):
    """Always round for returned/displayed fields."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value
    return round(float(value), cfg["rounding_decimals"])


def _meets(pct, cutoff, cfg):
    """Cutoff inclusivity from DB settings: 'ge' (>=) or 'gt' (>)."""
    return pct > cutoff if cfg.get("level_inclusivity") == "gt" else pct >= cutoff


def _level(pct, cfg):
    if pct is None or pd.isna(pct):
        return None
    if _meets(pct, cfg["level3_cutoff"], cfg):
        return 3
    if _meets(pct, cfg["level2_cutoff"], cfg):
        return 2
    if _meets(pct, cfg["level1_cutoff"], cfg):
        return 1
    return 0


def _suggest_action(row):
    """Deterministic rule-based suggestion text for a weak CO."""
    notes = []
    if row.get("incomplete_indirect"):
        notes.append("Indirect data missing: collect student feedback for this CO before judging attainment.")
    if row.get("direct_pct") is not None and not row.get("incomplete_indirect"):
        if row["direct_pct"] < row.get("indirect_pct", 101):
            notes.append(
                "Direct scores are low while students rate themselves higher: "
                "review question difficulty/alignment for this CO and add a "
                "practice/tutorial session before the next assessment.")
        elif row.get("indirect_pct") is not None and row["indirect_pct"] < row["direct_pct"]:
            notes.append(
                "Students feel under-confident despite scores: add low-stakes "
                "formative practice and show CO-wise progress to students.")
    if not notes:
        notes.append(
            "Re-teach weak topics for this CO, add tutorial/practice questions "
            "mapped to this CO, and re-assess in the next internal test.")
    return " ".join(notes)


def compute_attainment(question_marks: pd.DataFrame,
                         co_question_map: pd.DataFrame,
                         co_po_map: pd.DataFrame,
                         indirect_scores: pd.DataFrame,
                         config: dict = None):
    """Compute CO and PO/PSO attainment from tidy DataFrames.

    Expected columns:
      question_marks: demo_roll, assessment, question_id, marks_obtained, max_marks
      co_question_map: assessment, question_id, co_code
      co_po_map: co_code, po_code, weight
      indirect_scores: co_code, score_percent        (may be empty)
    Returns (co_df, po_df, meta) — meta flags incompleteness.
    """
    cfg = _validate_settings(config)
    w_total = cfg["direct_weight"] + cfg["indirect_weight"]

    meta = {"incomplete": False, "warnings": []}
    if question_marks is None or len(question_marks) == 0:
        meta["incomplete"] = True
        meta["warnings"].append("No question-wise marks: attainment cannot be calculated (incomplete).")
        return pd.DataFrame(), pd.DataFrame(), meta

    qm = question_marks.merge(co_question_map, on=["assessment", "question_id"], how="left")
    unmapped = qm["co_code"].isna().sum()
    if unmapped:
        meta["incomplete"] = True
        meta["warnings"].append(
            f"{int(unmapped)} question row(s) have no CO mapping — excluded and flagged incomplete.")
        qm = qm.dropna(subset=["co_code"])

    # 1. per-student CO score %
    per_student = (
        qm.groupby(["demo_roll", "co_code"], as_index=False)
          .agg(marks_sum=("marks_obtained", "sum"), max_sum=("max_marks", "sum"))
    )
    per_student["score_pct"] = [
        (100.0 * m / mx) if mx else None
        for m, mx in zip(per_student["marks_sum"], per_student["max_sum"])
    ]
    if per_student["score_pct"].isna().any():
        meta["incomplete"] = True
        meta["warnings"].append("Some COs have zero total max marks (incomplete).")

    # 2. direct attainment (stage value kept full-precision unless every_stage)
    rows = []
    for co, g in per_student.groupby("co_code"):
        if cfg["attainment_method"] == "class_average":
            direct_raw = float(g["score_pct"].mean())
        else:  # pct_students_meet_target
            direct_raw = float(100.0 * (g["score_pct"] >= cfg["target_percent"]).mean())
        rows.append({"co_code": co,
                     "direct_pct": _round_final(direct_raw, cfg),
                     "_direct_stage": _round_stage(direct_raw, cfg),
                     "students_with_data": int(len(g))})
    co_df = pd.DataFrame(rows)

    # 3. indirect (stage value kept full-precision unless every_stage)
    if indirect_scores is not None and len(indirect_scores):
        ind = (indirect_scores.groupby("co_code")["score_percent"].mean()
               .rename("_indirect_raw").reset_index())
        ind["_indirect_stage"] = ind["_indirect_raw"].apply(lambda v: _round_stage(v, cfg))
        ind["indirect_pct"] = ind["_indirect_raw"].apply(lambda v: _round_final(v, cfg))
        co_df = co_df.merge(ind[["co_code", "indirect_pct", "_indirect_stage"]],
                            on="co_code", how="left")
    else:
        co_df["indirect_pct"] = None
        co_df["_indirect_stage"] = None
    co_df["incomplete_indirect"] = co_df["_indirect_stage"].isna()
    if co_df["incomplete_indirect"].any():
        meta["incomplete"] = True
        meta["warnings"].append(
            "Indirect (student feedback) data missing for: "
            + ", ".join(co_df.loc[co_df["incomplete_indirect"], "co_code"]) + " (incomplete).")

    # 4. combined from STAGE values (weights renormalised when indirect missing)
    def _combine_stage(r):
        if r["incomplete_indirect"] or pd.isna(r["_indirect_stage"]):
            return r["_direct_stage"]
        return _round_stage(
            (cfg["direct_weight"] * r["_direct_stage"]
             + cfg["indirect_weight"] * r["_indirect_stage"]) / w_total, cfg)

    co_df["_combined_stage"] = co_df.apply(_combine_stage, axis=1)
    co_df["combined_pct"] = co_df["_combined_stage"].apply(lambda v: _round_final(v, cfg))
    co_df["combined_level"] = co_df["_combined_stage"].apply(lambda p: _level(p, cfg))
    co_df["direct_level"] = co_df["_direct_stage"].apply(lambda p: _level(p, cfg))
    co_df["is_weak"] = co_df["_combined_stage"].apply(lambda p: (_level(p, cfg) or 0) < 2)
    co_df["suggested_action"] = co_df.apply(
        lambda r: _suggest_action(r) if r["is_weak"] else "", axis=1)
    co_df = co_df.sort_values("co_code").reset_index(drop=True)

    # 6. PO/PSO from combined CO % (stage values; level from unrounded
    #    in final_only mode, from rounded in every_stage mode)
    if co_po_map is not None and len(co_po_map):
        mp = co_po_map.merge(co_df[["co_code", "_combined_stage"]], on="co_code", how="left")
        if mp["_combined_stage"].isna().any():
            meta["incomplete"] = True
            meta["warnings"].append("Some mapped COs have no attainment — PO calculation incomplete.")
        mp = mp.dropna(subset=["_combined_stage"])
        po_rows = []
        for po, g in mp.groupby("po_code"):
            w = g["weight"].astype(float)
            pct = float((w * g["_combined_stage"]).sum() / w.sum()) if w.sum() else None
            po_rows.append({"po_code": po, "attainment_pct": _round_final(pct, cfg),
                            "level": _level(pct, cfg),
                            "cos_contributing": ", ".join(sorted(g["co_code"]))})
        po_df = pd.DataFrame(po_rows).sort_values("po_code").reset_index(drop=True)
    else:
        po_df = pd.DataFrame()
        meta["incomplete"] = True
        meta["warnings"].append("No CO->PO mapping provided (incomplete).")

    # drop internal stage columns; returned fields are final-rounded
    co_df = co_df.drop(columns=[c for c in co_df.columns if c.startswith("_")])
    meta["config_used"] = cfg
    return co_df, po_df, meta


def attainment_trace(question_marks, co_question_map, co_po_map, indirect_scores, config):
    """Step-by-step intermediates for reconciliation mismatches.

    Returns {"config": cfg, "cos": {CO: {per_student_pct, students,
    count_ge_target, direct_raw, direct_stage, indirect_scores,
    indirect_raw, combined_stage, combined_pct, level}},
    "pos": {PO: {contributions:[{co,weight,combined_stage}],
    weighted_numerator, weight_sum, pct_raw, attainment_pct, level}}}.
    Uses exactly the same stage logic as compute_attainment.
    """
    cfg = _validate_settings(config)
    w_total = cfg["direct_weight"] + cfg["indirect_weight"]
    trace = {"config": cfg, "cos": {}, "pos": {}}
    if question_marks is None or len(question_marks) == 0 or co_question_map is None \
            or len(co_question_map) == 0:
        trace["warnings"] = ["No marks/mapping: trace incomplete."]
        return trace
    qm = question_marks.merge(co_question_map, on=["assessment", "question_id"], how="inner")
    per_student = (qm.groupby(["demo_roll", "co_code"], as_index=False)
                   .agg(marks_sum=("marks_obtained", "sum"), max_sum=("max_marks", "sum")))
    per_student["score_pct"] = [100.0 * m / mx if mx else None
                                for m, mx in zip(per_student["marks_sum"], per_student["max_sum"])]
    ind_map = {}
    if indirect_scores is not None and len(indirect_scores):
        for co, g in indirect_scores.groupby("co_code"):
            ind_map[str(co)] = [float(x) for x in g["score_percent"].tolist()]
    combined_stage = {}
    for co, g in per_student.groupby("co_code"):
        if cfg["attainment_method"] == "class_average":
            direct_raw = float(g["score_pct"].mean())
            count_ge = None
        else:
            count_ge = int((g["score_pct"] >= cfg["target_percent"]).sum())
            direct_raw = float(100.0 * count_ge / len(g)) if len(g) else None
        direct_stage = _round_stage(direct_raw, cfg) if direct_raw is not None else None
        scores = ind_map.get(str(co), [])
        indirect_raw = float(sum(scores) / len(scores)) if scores else None
        indirect_stage = _round_stage(indirect_raw, cfg) if indirect_raw is not None else None
        if indirect_stage is None:
            comb_stage = direct_stage
        else:
            comb_stage = _round_stage((cfg["direct_weight"] * direct_stage
                                       + cfg["indirect_weight"] * indirect_stage) / w_total, cfg)
        combined_stage[str(co)] = comb_stage
        trace["cos"][str(co)] = {
            "per_student_pct": {str(r): (round(float(p), 4) if p is not None else None)
                                for r, p in zip(g["demo_roll"], g["score_pct"])},
            "students": int(len(g)),
            "count_ge_target": count_ge,
            "target_percent": cfg["target_percent"],
            "direct_raw": direct_raw, "direct_stage": direct_stage,
            "indirect_scores": scores, "indirect_raw": indirect_raw,
            "indirect_stage": indirect_stage,
            "combined_stage": comb_stage,
            "combined_pct": _round_final(comb_stage, cfg) if comb_stage is not None else None,
            "level": _level(comb_stage, cfg),
        }
    if co_po_map is not None and len(co_po_map):
        for po, g in co_po_map.groupby("po_code"):
            contribs, num, den = [], 0.0, 0.0
            for _, r in g.iterrows():
                cs = combined_stage.get(str(r["co_code"]))
                if cs is None:
                    continue
                w = float(r["weight"])
                contribs.append({"co": str(r["co_code"]), "weight": w, "combined_stage": cs})
                num += w * cs
                den += w
            pct_raw = (num / den) if den else None
            trace["pos"][str(po)] = {
                "contributions": contribs, "weighted_numerator": num, "weight_sum": den,
                "pct_raw": pct_raw,
                "attainment_pct": _round_final(pct_raw, cfg) if pct_raw is not None else None,
                "level": _level(pct_raw, cfg),
            }
    return trace


def _data_label(mode=None):
    from src.report import data_label
    return data_label(mode)


def export_excel_bytes(co_df, po_df, meta, course_code="", mode=None):
    """Excel report (openpyxl via pandas). Deterministic content only."""
    from src.security import sanitize_df
    label = _data_label(mode)

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        sheet_co = co_df if co_df is not None and len(co_df) else pd.DataFrame(
            {"note": ["No CO attainment calculated — data incomplete."]})
        sanitize_df(sheet_co).to_excel(xl, sheet_name="CO_Attainment", index=False)
        sheet_po = po_df if po_df is not None and len(po_df) else pd.DataFrame(
            {"note": ["No PO/PSO attainment calculated — data incomplete."]})
        sanitize_df(sheet_po).to_excel(xl, sheet_name="PO_PSO_Attainment", index=False)
        info = pd.DataFrame([
            ("course_code", course_code),
            ("status", "INCOMPLETE" if meta.get("incomplete") else "complete"),
            ("warnings", " | ".join(meta.get("warnings", []))),
            ("target_percent", meta.get("config_used", {}).get("target_percent", "")),
            ("level_cutoffs_L3_L2_L1", "/".join(str(meta.get("config_used", {}).get(k, ""))
                                                 for k in ("level3_cutoff", "level2_cutoff", "level1_cutoff"))),
            ("direct_indirect_weights", "/".join(str(meta.get("config_used", {}).get(k, ""))
                                                  for k in ("direct_weight", "indirect_weight"))),
            ("method", meta.get("config_used", {}).get("attainment_method", "")),
            ("rounding", f"{meta.get('config_used', {}).get('rounding_mode','')} "
                          f"({meta.get('config_used', {}).get('rounding_decimals','')} dp)"),
            ("settings_status", meta.get("config_used", {}).get("settings_status", "")),
            ("settings_version", meta.get("settings_version", "")),
            ("data_label", label),
        ], columns=["field", "value"])
        sanitize_df(info).to_excel(xl, sheet_name="About_and_Assumptions", index=False)
        for ws in xl.book.worksheets:
            ws.oddFooter.center.text = label
            ws.oddFooter.center.size = 9
    return buf.getvalue()


def export_pdf_bytes(co_df, po_df, meta, course_code="", mode=None):
    """Simple PDF report with reportlab. Deterministic content only."""
    label = _data_label(mode)
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    from src.security import sanitize_cell as _sc

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    y = height - 20 * mm
    c.setFont("Helvetica-Bold", 14)
    c.drawString(15 * mm, y, f"CO/PO Attainment Report — {_sc(str(course_code))} ({label})")
    y -= 8 * mm
    c.setFont("Helvetica", 10)
    status = "INCOMPLETE" if meta.get("incomplete") else "complete"
    c.drawString(15 * mm, y, f"Status: {status}   Method: {meta.get('config_used', {}).get('attainment_method','')}")
    y -= 6 * mm
    for w in meta.get("warnings", []):
        c.drawString(15 * mm, y, f"Warning: {_sc(str(w))[:110]}")
        y -= 5 * mm

    def _footer():
        c.setFont("Helvetica-Bold", 9)
        c.drawString(15 * mm, 12 * mm, label)
        c.setFont("Helvetica", 9)
        c.drawRightString(width - 15 * mm, 12 * mm, f"Page {c.getPageNumber()}")

    def _table(title, df, cols):
        nonlocal y
        y -= 4 * mm
        c.setFont("Helvetica-Bold", 11)
        c.drawString(15 * mm, y, title)
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        if df is None or len(df) == 0:
            c.drawString(15 * mm, y, "No data (incomplete).")
            y -= 5 * mm
            return
        header = "  |  ".join(cols)
        c.drawString(15 * mm, y, header[:130])
        y -= 5 * mm
        for _, r in df.iterrows():
            line = "  |  ".join(str(r.get(col, "")) for col in cols)
            c.drawString(15 * mm, y, line[:130])
            y -= 5 * mm
            if y < 20 * mm:
                _footer()
                c.showPage()
                y = height - 20 * mm
                c.setFont("Helvetica", 9)

    _table("CO Attainment", co_df,
           ["co_code", "direct_pct", "indirect_pct", "combined_pct", "combined_level", "is_weak"])
    _table("PO/PSO Attainment", po_df, ["po_code", "attainment_pct", "level"])
    weak = co_df[co_df["is_weak"]] if co_df is not None and len(co_df) else pd.DataFrame()
    if len(weak):
        y -= 4 * mm
        c.setFont("Helvetica-Bold", 11)
        c.drawString(15 * mm, y, "Weak COs — suggested actions")
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        for _, r in weak.iterrows():
            c.drawString(15 * mm, y, f"{r['co_code']}: {str(r.get('suggested_action',''))[:110]}")
            y -= 5 * mm
    _footer()
    c.showPage()
    c.save()
    return buf.getvalue()
