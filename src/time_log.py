"""Simple local time-saved tracker (time_log table). No external services."""
from datetime import datetime

import pandas as pd

from src.db import get_connection


def _now():
    return datetime.now().isoformat(timespec="seconds")


def start_log(task: str, course_code=None, user_name=None, rows_count=0, conn=None,
              method="app", note=None):
    """task: 'entry' or 'report'; method: 'app' (default) or 'manual_baseline'.
    Returns new log id."""
    close = conn is None
    conn = conn or get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO time_log (task, course_code, user_name, rows_count, started_at, ended_at, method, note) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (task, course_code, user_name, int(rows_count or 0), _now(), None,
             method or "app", note))
        conn.commit()
        return cur.lastrowid
    finally:
        if close:
            conn.close()


def stop_log(log_id, rows_count=None, conn=None):
    close = conn is None
    conn = conn or get_connection()
    try:
        if rows_count is None:
            conn.execute("UPDATE time_log SET ended_at=? WHERE id=?", (_now(), log_id))
        else:
            conn.execute("UPDATE time_log SET ended_at=?, rows_count=? WHERE id=?",
                         (_now(), int(rows_count), log_id))
        conn.commit()
    finally:
        if close:
            conn.close()


def load_time_log(conn=None):
    close = conn is None
    conn = conn or get_connection()
    try:
        return pd.read_sql_query("SELECT * FROM time_log ORDER BY id", conn)
    finally:
        if close:
            conn.close()


def _minutes(row):
    if pd.isna(row.get("ended_at")) or not row.get("ended_at"):
        return 0.0
    try:
        delta = datetime.fromisoformat(str(row["ended_at"])) - datetime.fromisoformat(str(row["started_at"]))
        return max(0.0, delta.total_seconds() / 60.0)
    except ValueError:
        return 0.0


def time_summary(df: pd.DataFrame = None, conn=None):
    """{entry_minutes, report_minutes, open} from finished rows only."""
    if df is None:
        df = load_time_log(conn)
    out = {"entry_minutes": 0.0, "report_minutes": 0.0, "open_tasks": 0}
    if len(df) == 0:
        return out
    df = df.copy()
    df["minutes"] = df.apply(_minutes, axis=1)
    # Manual-baseline rows are evidence about the OLD way of working; they
    # must not inflate 'app' totals.
    if "method" in df.columns:
        app_df = df[df["method"].fillna("app") == "app"]
    else:
        app_df = df
    out["open_tasks"] = int(app_df["ended_at"].isna().sum())
    for task, key in (("entry", "entry_minutes"), ("report", "report_minutes")):
        out[key] = round(float(app_df.loc[(app_df["task"] == task) & app_df["ended_at"].notna(), "minutes"].sum()), 2)
    return out


def record_manual_baseline(course_code, minutes, note=None, user_name=None, conn=None):
    """Record how long the same task took manually last time (self-reported).

    Stored as a finished entry-task row with method='manual_baseline' and
    the measurement note. `minutes` is what the faculty member reports.
    """
    from datetime import timedelta
    close = conn is None
    conn = conn or get_connection()
    try:
        start = datetime.now()
        end = start + timedelta(minutes=float(minutes))
        cur = conn.execute(
            "INSERT INTO time_log (task, course_code, user_name, rows_count, started_at, ended_at, method, note) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("entry", course_code, user_name, 0, start.isoformat(timespec="seconds"),
             end.isoformat(timespec="seconds"), "manual_baseline", note))
        conn.commit()
        return cur.lastrowid
    finally:
        if close:
            conn.close()


def saved_summary(df=None, conn=None):
    """Per-course manual vs app minutes + average saving per course.

    saved_minutes is only set when BOTH a manual baseline and app time
    exist for that course; otherwise None (never guessed).
    Self-reported, indicative evidence — see docs/HANDOFF.md.
    """
    if df is None:
        df = load_time_log(conn)
    cols = ["course_code", "manual_minutes", "app_minutes", "saved_minutes"]
    if df is None or len(df) == 0 or "minutes" not in df.columns and len(df) == 0:
        return {"per_course": pd.DataFrame(columns=cols), "avg_saved_per_course": None,
                "courses_with_both": 0}
    df = df.copy()
    if "minutes" not in df.columns:
        df["minutes"] = df.apply(_minutes, axis=1)
    if "method" not in df.columns:
        df["method"] = "app"
    rows = []
    for course, g in df.groupby(df["course_code"].fillna("(no course)")):
        manual = float(g.loc[g["method"] == "manual_baseline", "minutes"].sum())
        app = float(g.loc[(g["method"] != "manual_baseline") & g["ended_at"].notna(), "minutes"].sum())
        saved = round(manual - app, 2) if (manual > 0 and app > 0) else None
        rows.append({"course_code": course, "manual_minutes": round(manual, 2),
                     "app_minutes": round(app, 2), "saved_minutes": saved})
    per_course = pd.DataFrame(rows, columns=cols)
    both = per_course.dropna(subset=["saved_minutes"]) if len(per_course) else per_course
    avg = round(float(both["saved_minutes"].mean()), 2) if len(both) else None
    return {"per_course": per_course, "avg_saved_per_course": avg,
            "courses_with_both": int(len(both))}


def projected_saved_minutes(summary: dict, n_courses) -> float:
    """avg saved per course x N courses (labelled indicative in UI/PDF)."""
    avg = summary.get("avg_saved_per_course") if summary else None
    if avg is None:
        return 0.0
    try:
        return round(float(avg) * float(n_courses), 2)
    except (TypeError, ValueError):
        return 0.0


def build_pilot_results_pdf_bytes(summary: dict, n_courses=1) -> bytes:
    """One-page PDF: manual vs app minutes per course + projection.

    Labelled 'self-reported, indicative' — this is pilot evidence, not a
    measured productivity claim."""
    import io as _io
    import xml.sax.saxutils as _sax

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib import colors

    buf = _io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title="Pilot results — time saved (indicative)")
    styles = getSampleStyleSheet()

    def esc(t):
        return _sax.escape(str(t))

    story = [Paragraph("Pilot results — time saved (self-reported, indicative)", styles["Title"]),
             Spacer(1, 3 * mm),
             Paragraph("Manual-baseline minutes are self-reported by faculty (method noted in the "
                       "time log). App minutes are measured with the in-app timers. Treat the "
                       "projection as indicative, not a measured productivity claim.", styles["Normal"]),
             Spacer(1, 4 * mm)]
    per_course = summary.get("per_course") if summary else None
    if per_course is not None and len(per_course):
        data = [[esc("Course"), esc("Manual minutes"), esc("App minutes"), esc("Saved minutes")]]
        for _, r in per_course.iterrows():
            data.append([esc(r["course_code"]), esc(r["manual_minutes"]), esc(r["app_minutes"]),
                         esc("" if pd.isna(r["saved_minutes"]) else r["saved_minutes"])])
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9E2F3")),
                               ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                               ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        story.append(t)
    else:
        story.append(Paragraph("No time-log data yet (incomplete).", styles["Normal"]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        esc(f"Average saved per course with both measurements: "
            f"{summary.get('avg_saved_per_course') if summary else None} minutes. "
            f"Projected saved per semester for {n_courses} course(s): "
            f"{projected_saved_minutes(summary, n_courses)} minutes (self-reported, indicative)."),
        styles["Normal"]))
    doc.build(story)
    return buf.getvalue()


def export_csv_bytes(df: pd.DataFrame = None, conn=None) -> bytes:
    if df is None:
        df = load_time_log(conn)
    if len(df):
        df = df.copy()
        df["minutes"] = df.apply(_minutes, axis=1)
    return df.to_csv(index=False).encode("utf-8")
