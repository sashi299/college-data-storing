"""Phase 2 Student Success — explainable backlog-risk ESTIMATE (ML, labelled).

Features come ONLY from internal marks + attendance + previous results
(WHITELIST below). No gender/caste/religion/region/income or any other
sensitive attribute is read, stored or used — enforced by
tests/test_risk_whitelist.py. Target: student has >=1 backlog in the NEXT
semester step. Time-based split (earliest steps train, latest steps test);
no leakage (features use only up to step t, target is step t+1).

Output is a support-priority BAND + top plain-language factors. Wording is
"needs a conversation" — this module never labels a student and never acts
automatically. If data is too small/imbalanced: "insufficient data".
"""
import numpy as np
import pandas as pd

# --- THE whitelist. Anything not listed here must never enter the model. ---
FEATURES = [
    "latest_avg_pct",
    "prev_avg_pct",
    "marks_trend",
    "attendance_pct_latest",
    "attendance_trend",
    "prev_backlog_count",
    "min_subject_pct_latest",
    "latest_backlog_count",
]
SENSITIVE_FORBIDDEN = (
    "gender", "caste", "religion", "region", "income", "category", "quota",
    "mother_tongue", "nationality", "disability", "marital",
)

DEFAULT_THRESHOLDS = {
    "min_train_rows": 60,
    "min_class_rows": 10,
    "band_low_max": 0.20,
    "band_medium_max": 0.50,
}


def build_features(results: pd.DataFrame, attendance: pd.DataFrame,
                   pass_percent=40.0) -> pd.DataFrame:
    """One row per (student, step t>=1): features up to t, target = backlog at t+1.

    Steps are ordered by (academic_year, semester) per student.
    Returns columns: demo_roll, department_code, batch, FEATURES..., target,
    step_index, academic_year, semester (the t step).
    """
    if results is None or len(results) == 0:
        return pd.DataFrame()
    r = results.copy()
    r["pct"] = 100.0 * r["marks_obtained"] / r["max_marks"]
    r["is_backlog"] = r["pct"] < float(pass_percent)
    att_map = {}
    if attendance is not None and len(attendance):
        a = attendance.copy()
        a["att_pct"] = 100.0 * a["attended_sessions"] / a["total_sessions"].replace(0, np.nan)
        g = a.groupby(["demo_roll", "academic_year", "semester"])["att_pct"].mean()
        att_map = g.to_dict()

    rows = []
    for roll, g in r.groupby("demo_roll"):
        steps = (g.groupby(["academic_year", "semester"])
                   .agg(avg_pct=("pct", "mean"), min_pct=("pct", "min"),
                        backlogs=("is_backlog", "sum"),
                        dept=("department_code", "first"), batch=("batch", "first"))
                   .reset_index().sort_values(["academic_year", "semester"]).reset_index(drop=True))
        for t in range(1, len(steps)):
            cur, prev = steps.iloc[t], steps.iloc[t - 1]
            nxt = steps.iloc[t + 1] if t + 1 < len(steps) else None
            row = {
                "demo_roll": roll,
                "department_code": cur["dept"],
                "batch": cur["batch"],
                "academic_year": cur["academic_year"],
                "semester": int(cur["semester"]),
                "step_index": t,
                "latest_avg_pct": float(cur["avg_pct"]),
                "prev_avg_pct": float(prev["avg_pct"]),
                "marks_trend": float(cur["avg_pct"] - prev["avg_pct"]),
                "attendance_pct_latest": att_map.get((roll, cur["academic_year"], int(cur["semester"])), np.nan),
                "attendance_trend": np.nan,
                "prev_backlog_count": int(prev["backlogs"]),
                "min_subject_pct_latest": float(cur["min_pct"]),
                "latest_backlog_count": int(cur["backlogs"]),
                "target": (int(nxt["backlogs"]) > 0) if nxt is not None else np.nan,
            }
            prev_att = att_map.get((roll, prev["academic_year"], int(prev["semester"])))
            if prev_att is not None and not pd.isna(row["attendance_pct_latest"]):
                row["attendance_trend"] = float(row["attendance_pct_latest"] - prev_att)
            rows.append(row)
    return pd.DataFrame(rows)


def _metrics(y_true, y_pred):
    from sklearn.metrics import precision_score, recall_score
    return {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "n_test": int(len(y_true)),
        "positive_rate_test": round(float(np.mean(y_true)) if len(y_true) else 0.0, 4),
    }


def _calibration(y_true, proba):
    bins = []
    for lo in (0.0, 0.2, 0.4, 0.6, 0.8):
        hi = lo + 0.2
        m = (proba >= lo) & (proba < hi if hi < 1.0 else proba <= hi)
        bins.append({
            "range": f"{lo:.1f}-{hi:.1f}",
            "n": int(m.sum()),
            "mean_predicted": round(float(proba[m].mean()), 4) if m.sum() else None,
            "actual_rate": round(float(np.mean(y_true[m])), 4) if m.sum() else None,
        })
    return bins


def train_risk_model(feat: pd.DataFrame, thresholds=None) -> dict:
    """Train logistic regression + shallow tree with a TIME-based split.

    Split: distinct (academic_year, semester) steps sorted; earliest 60% of
    steps train, latest 40% test. Returns status='insufficient_data' with a
    reason when guards fail — never a fake model.
    """
    th = dict(DEFAULT_THRESHOLDS, **(thresholds or {}))
    out = {"status": "insufficient_data", "reason": "", "thresholds": th,
           "features_used": list(FEATURES), "note": "Estimate only — needs a conversation, never a label."}
    usable = feat.dropna(subset=["target"]) if feat is not None and len(feat) else pd.DataFrame()
    if len(usable) == 0:
        out["reason"] = "No student-semester rows with a next-semester outcome (incomplete)."
        return out
    steps = sorted(usable[["academic_year", "semester"]].drop_duplicates()
                   .itertuples(index=False, name=None))
    if len(steps) < 3:
        out["reason"] = f"Only {len(steps)} distinct semester step(s); need >=3 for a time split (incomplete)."
        return out
    cut = steps[: max(1, int(round(len(steps) * 0.6)))]
    train = usable[usable.apply(lambda r: (r["academic_year"], r["semester"]) in cut, axis=1)]
    test = usable[~usable.apply(lambda r: (r["academic_year"], r["semester"]) in cut, axis=1)]
    n_pos = int((train["target"] == 1).sum())
    n_neg = int((train["target"] == 0).sum())
    if len(train) < th["min_train_rows"] or n_pos < th["min_class_rows"] or n_neg < th["min_class_rows"]:
        out["reason"] = (f"Training rows={len(train)} (pos={n_pos}, neg={n_neg}); need >= "
                         f"{th['min_train_rows']} rows and >= {th['min_class_rows']} per class (incomplete).")
        out["train_rows"] = int(len(train))
        return out
    if len(test) == 0:
        out["reason"] = "Empty test split (incomplete)."
        return out

    from sklearn.linear_model import LogisticRegression
    from sklearn.tree import DecisionTreeClassifier

    Xtr = train[FEATURES].fillna(train[FEATURES].median()).values
    Xte = test[FEATURES].fillna(train[FEATURES].median()).values
    ytr, yte = train["target"].astype(int).values, test["target"].astype(int).values

    logreg = LogisticRegression(max_iter=1000, random_state=42)
    tree = DecisionTreeClassifier(max_depth=4, min_samples_leaf=10, random_state=42)
    logreg.fit(Xtr, ytr)
    tree.fit(Xtr, ytr)
    p_log = logreg.predict_proba(Xte)[:, 1]
    p_tree = tree.predict_proba(Xte)[:, 1]

    # Baselines: majority class + simple "attendance < 75%" rule.
    majority = np.full(len(yte), int(round(float(np.mean(ytr)))))
    att_rule = (pd.to_numeric(test["attendance_pct_latest"], errors="coerce").fillna(100) < 75).astype(int).values

    def band(p):
        return "low" if p < th["band_low_max"] else ("medium" if p < th["band_medium_max"] else "high")

    latest_step = steps[-1]
    latest = usable[(usable["academic_year"] == latest_step[0])
                    & (usable["semester"] == latest_step[1])].copy()
    if len(latest):
        med = train[FEATURES].median()
        latest["risk_prob"] = logreg.predict_proba(latest[FEATURES].fillna(med).values)[:, 1]
        latest["band"] = latest["risk_prob"].apply(band)
    else:
        latest["risk_prob"] = []
        latest["band"] = []

    out.update({
        "status": "trained",
        "train_step_max": str(cut[-1]),
        "test_steps": [str(s) for s in steps[len(cut):]],
        "train_rows": int(len(train)),
        "logistic": _metrics(yte, (p_log >= 0.5).astype(int)),
        "tree": _metrics(yte, (p_tree >= 0.5).astype(int)),
        "baseline_majority": _metrics(yte, majority),
        "baseline_attendance75": _metrics(yte, att_rule),
        "calibration_logistic": _calibration(yte, p_log),
        "coefficients": {f: round(float(c), 4) for f, c in zip(FEATURES, logreg.coef_[0])},
        "feature_means": {f: round(float(train[f].mean()), 4) for f in FEATURES},
        "feature_stds": {f: (round(float(train[f].std()), 4) or 1.0) for f in FEATURES},
        "latest_predictions": latest,
    })
    return out


def top_factors(row: dict, model: dict, lang="en", n=3) -> list:
    """Top risk-raising plain-language factors (EN/TE) for one student row."""
    from src.i18n import factor_text

    if model and model.get("status") == "trained":
        coefs, means, stds = model["coefficients"], model["feature_means"], model["feature_stds"]
        contrib = {}
        for f in FEATURES:
            v = row.get(f)
            if v is None or (isinstance(v, float) and pd.isna(v)):
                continue
            z = (float(v) - means.get(f, 0.0)) / (stds.get(f) or 1.0)
            contrib[f] = coefs.get(f, 0.0) * z
        ranked = sorted(contrib.items(), key=lambda kv: -kv[1])
        picked = [f for f, c in ranked if c > 0][:n]
    else:
        picked = []
    if len(picked) < n:  # deterministic rule observations fill the rest
        rules = []
        if row.get("attendance_pct_latest") is not None and not pd.isna(row.get("attendance_pct_latest", np.nan)) \
                and float(row["attendance_pct_latest"]) < 75:
            rules.append("attendance_pct_latest")
        if row.get("marks_trend") is not None and not pd.isna(row.get("marks_trend", np.nan)) \
                and float(row["marks_trend"]) < -5:
            rules.append("marks_trend")
        if row.get("prev_backlog_count") and int(row["prev_backlog_count"]) > 0:
            rules.append("prev_backlog_count")
        if row.get("latest_backlog_count") and int(row["latest_backlog_count"]) > 0:
            rules.append("latest_backlog_count")
        if row.get("min_subject_pct_latest") is not None and not pd.isna(row.get("min_subject_pct_latest", np.nan)) \
                and float(row["min_subject_pct_latest"]) < 40:
            rules.append("min_subject_pct_latest")
        for r_ in rules:
            if r_ not in picked:
                picked.append(r_)
            if len(picked) >= n:
                break
    return [factor_text(f, lang) for f in picked[:n]]


def fairness_report(predictions: pd.DataFrame) -> pd.DataFrame:
    """Flag rates by NON-sensitive groups only (batch / department).

    Sensitive attributes are never in the data model, so no such breakdown
    can be produced — that absence is itself the fairness safeguard.
    """
    if predictions is None or len(predictions) == 0 or "band" not in predictions.columns:
        return pd.DataFrame()
    out = (predictions.groupby(["department_code", "batch"], as_index=False)
           .agg(students=("demo_roll", "count"),
                high=("band", lambda s: int((s == "high").sum())),
                medium=("band", lambda s: int((s == "medium").sum()))))
    out["high_rate_pct"] = 100.0 * out["high"] / out["students"].replace(0, np.nan)
    return out
