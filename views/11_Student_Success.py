"""Phase 2 Student Success — backlog-risk ESTIMATE for mentor conversation.

Roles: mentor (assigned students only) · hod (department) · iqac
(aggregates only, NO student rows). Every view is audit-logged.
Features: internal marks + attendance + previous results ONLY
(src/risk.py whitelist). Wording: "needs a conversation" — never a label.
"""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import page_setup, load_df, how_calculated, kpi_cards  # noqa: E402
from src.db import get_connection, get_config, write_audit  # noqa: E402
from src.i18n import t  # noqa: E402
from src.risk import FEATURES, build_features, fairness_report, top_factors, train_risk_model  # noqa: E402

user = page_setup("Student Success", "An explainable backlog-risk estimate to prioritise mentor conversations")
lang = st.session_state.get("lang", "en")
role = user["role"]
if role not in ("mentor", "hod", "director_iqac"):
    st.error("Student Success is for mentor / HoD / IQAC roles only.")
    st.stop()

cfg = get_config()
try:
    _pass_pct = float(cfg.get("pass_percent", "40"))
except ValueError:
    _pass_pct = 40.0
thresholds = {
    "min_train_rows": int(float(cfg.get("risk_min_train_rows", "60"))),
    "min_class_rows": int(float(cfg.get("risk_min_class_rows", "10"))),
    "band_low_max": float(cfg.get("risk_band_low_max", "0.20")),
    "band_medium_max": float(cfg.get("risk_band_medium_max", "0.50")),
}

st.warning(f"⚠️ {t('risk_estimate_note', lang)} "
           "Support priority: low / medium / high need for a conversation. English/Telugu factors below.")
if role == "director_iqac":
    st.caption("IQAC role: aggregates only — individual student rows are never shown to this role.")

results = load_df("SELECT * FROM subject_results")
attendance = load_df("SELECT * FROM attendance")
assignments = load_df("SELECT * FROM mentor_assignments")

@st.cache_data(show_spinner="Training risk estimate (first load only)…", ttl=600)
def _cached_features_model(_results, _attendance, pass_pct,
                           min_train, min_class, band_low, band_med):
    _feat = build_features(_results, _attendance, pass_percent=pass_pct) if len(_results) else pd.DataFrame()
    _th = {"min_train_rows": min_train, "min_class_rows": min_class,
           "band_low_max": band_low, "band_medium_max": band_med}
    _model = train_risk_model(_feat, _th) if len(_feat) else {
        "status": "insufficient_data", "reason": "No results data loaded (incomplete).",
        "features_used": list(FEATURES)}
    return _feat, _model


feat, model = _cached_features_model(
    results, attendance, _pass_pct, thresholds["min_train_rows"],
    thresholds["min_class_rows"], thresholds["band_low_max"], thresholds["band_medium_max"])

# Scoped predictions (mentor: assigned only; hod: department; iqac: aggregates).
preds = model.get("latest_predictions", pd.DataFrame())
if role == "mentor" and len(preds) and len(assignments):
    mine = assignments.loc[assignments["mentor_username"] == user["username"], "demo_roll"].tolist()
    scoped = preds[preds["demo_roll"].isin(mine)].copy()
elif role == "hod" and len(preds):
    scoped = preds[preds["department_code"] == user.get("department_code", "CSD")].copy()
else:
    scoped = pd.DataFrame()

conn = get_connection()
try:
    write_audit(conn, user["username"], "view_risk_list", "student_success",
                f"role={role} rows={len(scoped) if role != 'director_iqac' else 'aggregate'} status={model.get('status')}")
finally:
    conn.close()

# ---------------- KPI cards (plain labels, scope + denominator) ----------------
risk_rows = preds if role == "director_iqac" else scoped
_n_risk = int(len(risk_rows))
_needs = (int(risk_rows["band"].isin(["medium", "high"]).sum())
          if _n_risk and "band" in risk_rows.columns else 0)
_trained = model.get("status") == "trained"
kpi_cards([
    {"label": "Model status", "value": "Trained" if _trained else "Insufficient data",
     "unit": "",
     "meta": (f"{model.get('train_rows', '—')} training rows · time-based split"
              if _trained else "guards not met — no estimate is shown"),
     "hint": "Logistic regression + depth-4 tree, internal marks/attendance/results only."},
    {"label": "Students for a conversation",
     "value": f"{_needs:,}" if _trained else "—", "unit": "students",
     "meta": (f"of {_n_risk:,} students in scope · "
              f"{(100.0 * _needs / _n_risk if _n_risk else 0):.1f}%"
              if _trained else "no scoped predictions"),
     "hint": "High or medium support priority is a prompt to talk, never a label on a student."},
    {"label": "Logistic precision", "value": (f"{100.0 * model['logistic']['precision']:.1f}"
                                               if _trained else "—"), "unit": "%",
     "meta": (f"on {model['logistic']['n_test']:,} latest-step test rows"
              if _trained else "model not trained"),
     "hint": "Share of flagged students who actually had a backlog in the test period."},
    {"label": "Logistic recall", "value": (f"{100.0 * model['logistic']['recall']:.1f}"
                                           if _trained else "—"), "unit": "%",
     "meta": (f"vs 'attendance < 75%' baseline recall "
              f"{100.0 * model['baseline_attendance75']['recall']:.1f}%"
              if _trained else "model not trained"),
     "hint": "Share of actual backlog cases the estimate caught; compare with the simple baseline."},
])

# ---------------- Model card ----------------
st.subheader("Model card (estimate — read before acting)")
if model.get("status") != "trained":
    st.error(f"**{t('insufficient_data', lang)}** {model.get('reason', '')}")
else:
    st.caption(
        f"Time-based split: trained on steps up to {model.get('train_step_max')} "
        f"({model.get('train_rows')} rows), tested on {', '.join(model.get('test_steps', []))}. "
        f"Tree: precision {model['tree']['precision']}, recall {model['tree']['recall']}. "
        f"Baselines — majority class: P {model['baseline_majority']['precision']} / R "
        f"{model['baseline_majority']['recall']}; 'attendance < 75%' rule: P "
        f"{model['baseline_attendance75']['precision']} / R {model['baseline_attendance75']['recall']}. "
        "Features (whitelist only): " + ", ".join(model["features_used"]) + ". "
        "No sensitive attribute is used.")
    st.markdown("**Calibration (logistic, test): predicted vs actual backlog rate**")
    st.dataframe(pd.DataFrame(model["calibration_logistic"]), use_container_width=True, hide_index=True)
    st.markdown("**Logistic coefficients (sign = direction of association, not causation)**")
    st.dataframe(pd.DataFrame(sorted(model["coefficients"].items(), key=lambda kv: kv[1]),
                              columns=["feature", "coefficient"]), use_container_width=True, hide_index=True)

# ---------------- Fairness / quality report (aggregate-safe) ----------------
st.subheader("Fairness & quality report (by batch/department only)")
fair = fairness_report(preds if len(preds) else (feat.dropna(subset=["target"]) if len(feat) else pd.DataFrame()))
if len(fair):
    st.dataframe(fair, use_container_width=True, hide_index=True)
    st.caption("Sensitive attributes (gender/caste/religion/region/income) are not collected in this "
               "system, so no such breakdown exists. Investigate any large batch/department gap with IQAC "
               "before acting on flags.")
else:
    st.caption("No predictions yet — fairness report incomplete.")

# ---------------- Student list (mentor/hod only) ----------------
if role == "director_iqac":
    if len(preds):
        agg = (preds.groupby(["department_code", "band"]).size().reset_index(name="students"))
        st.subheader("Aggregate support-priority counts (no student rows for IQAC role)")
        st.dataframe(agg, use_container_width=True, hide_index=True)
    else:
        st.info("No predictions available (incomplete).")
else:
    st.subheader(f"Students who need a conversation first ({role} scope)")
    if len(scoped) == 0:
        if model.get("status") != "trained":
            st.info("No trained model yet — showing rule observations from features is disabled until data "
                    "is sufficient. Import results/attendance first (incomplete).")
        else:
            st.info("No assigned/department students with predictions in the latest step (incomplete). "
                    "Check mentor assignments / results uploads.")
    else:
        show = scoped.copy()
        show["support_priority"] = show["band"].map(
            lambda b: {"low": "low", "medium": f"medium — {t('needs_conversation', lang)}",
                       "high": f"high — {t('needs_conversation', lang)}"}.get(b, b))
        show["top_factors"] = show.apply(
            lambda r: "; ".join(top_factors(r.to_dict(), model, lang)), axis=1)
        cols = [c for c in ["demo_roll", "department_code", "batch", "support_priority",
                            "risk_prob", "latest_avg_pct", "attendance_pct_latest",
                            "prev_backlog_count", "top_factors"] if c in show.columns]
        st.dataframe(show[cols].sort_values("risk_prob", ascending=False),
                     use_container_width=True, hide_index=True)
        st.caption("risk_prob is an ESTIMATE (logistic regression). Top factors are associations, "
                   "not causes. Mentor decides any action — nothing is automatic.")

        # ---------------- Mentor action log ----------------
        st.subheader("Mentor action log")
        acts = load_df("SELECT * FROM mentor_actions ORDER BY action_date DESC, id DESC")
        if len(acts):
            if role == "mentor":
                acts = acts[acts["mentor_username"] == user["username"]]
            st.dataframe(acts, use_container_width=True, hide_index=True)
        else:
            st.caption("No mentor actions recorded yet.")
        with st.form("add_action"):
            a_roll = st.selectbox("Student", sorted(show["demo_roll"].astype(str).unique().tolist()),
                                  help="Only students in your scope are listed.")
            a_date = st.date_input("Action date", value=date.today())
            a_type = st.selectbox("Type", ["conversation", "academic_support", "parent_meeting",
                                           "attendance_followup", "other"])
            a_note = st.text_input("Note (no sensitive attributes, please)")
            a_follow = st.date_input("Follow-up date", value=None)
            submitted = st.form_submit_button("Record action")
        if submitted:
            conn = get_connection()
            try:
                conn.execute(
                    "INSERT INTO mentor_actions (demo_roll, mentor_username, action_date, action_type, "
                    "note, followup_date, outcome_next_sem, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (a_roll, user["username"], str(a_date), a_type, a_note or None,
                     str(a_follow) if a_follow else None, None,
                     pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")))
                write_audit(conn, user["username"], "mentor_action", "mentor_actions",
                            f"{a_roll}:{a_type}")
                conn.commit()
                st.success("Mentor action recorded.")
                st.rerun()
            finally:
                conn.close()
        if st.button("Check next-semester outcomes for logged actions"):
            conn = get_connection()
            try:
                rows = conn.execute("SELECT id, demo_roll FROM mentor_actions").fetchall()
                updated = 0
                feat_by_roll = feat.groupby("demo_roll") if len(feat) else None
                for rec in rows:
                    outcome = None
                    if feat_by_roll is not None and rec["demo_roll"] in feat_by_roll.groups:
                        g = feat_by_roll.get_group(rec["demo_roll"]).sort_values("step_index")
                        with_target = g.dropna(subset=["target"])
                        if len(with_target):
                            last = with_target.iloc[-1]
                            outcome = "backlog_next_sem" if int(last["target"]) == 1 else "no_backlog_next_sem"
                    conn.execute("UPDATE mentor_actions SET outcome_next_sem=? WHERE id=?",
                                 (outcome, rec["id"]))
                    updated += 1
                write_audit(conn, user["username"], "check_outcomes", "mentor_actions", f"{updated} rows")
                conn.commit()
                st.success(f"Checked {updated} action(s). Refresh to see outcomes (blank = outcome semester not in data yet).")
            finally:
                conn.close()

how_calculated(
    "Features = latest/previous semester average %, marks trend, attendance % + trend, "
    "previous/latest backlog counts, minimum subject % (whitelist in src/risk.py). "
    "Target = >=1 backlog next semester. Logistic regression + depth-4 tree, time-split. "
    "Band thresholds + insufficiency guards from DB config (risk_* keys, demo defaults).",
    "subject_results + attendance", "results")
