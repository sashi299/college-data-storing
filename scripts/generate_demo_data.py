"""Generate reproducible DEMO data (seed=42). No real students anywhere.

Run from project root:
    python scripts/generate_demo_data.py

Creates / refreshes data/demo.db. Roll numbers look like DEMO-CSD-001.
Departments beyond CSE-DS exist only so the dashboard demo can compare
departments. Placement/research tables are DEMO aggregates.
"""
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.db import get_connection, init_schema, DB_PATH  # noqa: E402
# (no auth import in the public copy: no login users are created)

SEED = 42
random.seed(SEED)

DEPARTMENTS = [
    ("CSD", "Computer Science & Data Science (CSE-DS)"),
    ("CSE", "Computer Science & Engineering"),
    ("ECE", "Electronics & Communication"),
    ("EEE", "Electrical & Electronics"),
    ("ME", "Mechanical"),
    ("CE", "Civil"),
]
# dept -> (mean marks, sd) dummy distributions; CSD strongest in demo
ABILITY = {
    "CSD": (68, 14), "CSE": (64, 15), "ECE": (58, 16),
    "EEE": (55, 16), "ME": (52, 17), "CE": (50, 17),
}
SUBJECTS = [
    ("101", "Programming Fundamentals"), ("102", "Data Structures"),
    ("201", "DBMS"), ("202", "Operating Systems"),
    ("301", "Machine Learning"), ("302", "Computer Networks"),
]
BATCHES = ["2022-26", "2023-27", "2024-28"]
ACADEMIC_YEARS = ["2024-25", "2025-26"]
COMPANIES = ["TechNova", "DataSystems", "CloudWorks", "InfoEdge", "KernelSoft"]
DEMO_COURSE = "CSD301"


def clip_marks(mean, sd):
    return round(max(5.0, min(98.0, random.gauss(mean, sd))), 1)


def main():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = init_schema(get_connection(DB_PATH))
    cur = conn.cursor()

    # Public demo: no login users are created. app.py auto-signs-in a
    # read-only viewer; no credential material exists in this copy.
    cur.executemany("INSERT INTO departments VALUES (?,?)", DEPARTMENTS)

    # Attainment/dashboard settings are NOT defined here. init_schema() above
    # seeded the DB config table (src/db.py bootstrap seed, status
    # "demo_default"); that table is the single source of truth from now on
    # and is edited via the UI Settings section (src/settings.py).

    results, attendance, placements = [], [], []
    students_by_dept = {}
    roll_counter = {}
    for dept, _name in DEPARTMENTS:
        mean, sd = ABILITY[dept]
        students = []
        for batch in BATCHES:
            for i in range(1, 26):
                roll_counter[dept] = roll_counter.get(dept, 0) + 1
                roll = f"DEMO-{dept}-{roll_counter[dept]:03d}"
                students.append((roll, batch))
                s_mean = mean + random.gauss(0, 6)  # per-student ability offset
                for ay in ACADEMIC_YEARS:
                    for sem in (1, 2, 3, 4, 5, 6):
                        for sfx, sname in random.sample(SUBJECTS, 4):
                            code = f"{dept}{sfx}"
                            results.append(
                                (roll, dept, batch, ay, sem, code, sname,
                                 clip_marks(s_mean, sd), 100))
                        att_pct = max(45, min(98, random.gauss(78, 10)))
                        attendance.append(
                            (roll, dept, ay, sem, f"{dept}10{sem}",
                             int(60 * att_pct / 100), 60))
        students_by_dept[dept] = students

        # placements: final batch only, one furthest-stage row per student
        for roll, batch in students:
            if batch != "2022-26":
                continue
            company = random.choice(COMPANIES)
            r = random.random()
            base = {"CSD": 0.22, "CSE": 0.28, "ECE": 0.42, "EEE": 0.48, "ME": 0.55, "CE": 0.60}[dept]
            if r < base:
                stage, comp, pkg = "eligible", None, None
            elif r < base + 0.18:
                stage, comp, pkg = "attended", company, None
            elif r < base + 0.14:
                stage, comp, pkg = "selected", company, round(random.uniform(3.5, 7.0), 1)
            else:
                stage, comp, pkg = "joined", company, round(random.uniform(3.5, 9.0), 1)
            placements.append((roll, dept, batch, comp, stage, pkg))

    cur.executemany(
        "INSERT INTO subject_results (demo_roll, department_code, batch, academic_year,"
        " semester, subject_code, subject_name, marks_obtained, max_marks)"
        " VALUES (?,?,?,?,?,?,?,?,?)", results)
    cur.executemany(
        "INSERT INTO attendance (demo_roll, department_code, academic_year, semester,"
        " subject_code, attended_sessions, total_sessions) VALUES (?,?,?,?,?,?,?)",
        attendance)
    cur.executemany(
        "INSERT INTO placements (demo_roll, department_code, batch, company, stage, package_lpa)"
        " VALUES (?,?,?,?,?,?)", placements)

    research = []
    base_pub = {"CSD": 14, "CSE": 12, "ECE": 9, "EEE": 7, "ME": 6, "CE": 5}
    for dept, _ in DEPARTMENTS:
        for ay in ACADEMIC_YEARS:
            research.append((dept, ay, "publication", base_pub[dept] + random.randint(-2, 3)))
            research.append((dept, ay, "patent", random.randint(0, 3)))
    cur.executemany("INSERT INTO research_outputs (department_code, academic_year, output_type, count)"
                    " VALUES (?,?,?,?)", research)

    # --- Attainment demo course: CSD301, one course, question-wise marks ---
    cur.execute("INSERT INTO courses VALUES (?,?,?,?,?)",
                (DEMO_COURSE, "Machine Learning (DEMO course)", "CSD", 5, "2025-26"))
    demo_students = [r for r, b in students_by_dept["CSD"] if b == "2024-28"][:25]
    assessments = [
        ("mid1", [("Q1", 10, "CO1"), ("Q2", 10, "CO1"), ("Q3", 10, "CO2"), ("Q4", 10, "CO2"), ("Q5", 10, "CO3")]),
        ("mid2", [("Q1", 10, "CO2"), ("Q2", 10, "CO3"), ("Q3", 10, "CO3"), ("Q4", 10, "CO4"), ("Q5", 10, "CO4")]),
        ("assignment", [("Q1", 10, "CO4"), ("Q2", 10, "CO5")]),
        ("external", [("Q1", 20, "CO1"), ("Q2", 20, "CO3"), ("Q3", 20, "CO4"), ("Q4", 20, "CO5"), ("Q5", 20, "CO5")]),
    ]
    qmarks, cqmap = [], []
    for assessment, qs in assessments:
        for qid, mx, co in qs:
            cqmap.append((DEMO_COURSE, assessment, qid, co))
            for roll in demo_students:
                # CO4 is taught weaker in this demo -> visible weak-CO example
                mean = 48 if co == "CO4" else 74
                qmarks.append((roll, DEMO_COURSE, assessment, qid,
                               round(max(0.0, min(mx, random.gauss(mean * mx / 100, mx * 0.18))), 1), mx))
    cur.executemany(
        "INSERT INTO question_marks (demo_roll, course_code, assessment, question_id,"
        " marks_obtained, max_marks) VALUES (?,?,?,?,?,?)", qmarks)
    cur.executemany("INSERT INTO co_question_map VALUES (?,?,?,?)", cqmap)

    po_map = [
        (DEMO_COURSE, "CO1", "PO1", 3), (DEMO_COURSE, "CO1", "PO2", 2),
        (DEMO_COURSE, "CO2", "PO2", 3), (DEMO_COURSE, "CO2", "PO3", 1),
        (DEMO_COURSE, "CO3", "PO3", 3), (DEMO_COURSE, "CO3", "PO4", 2),
        (DEMO_COURSE, "CO4", "PO4", 2), (DEMO_COURSE, "CO4", "PO5", 3),
        (DEMO_COURSE, "CO5", "PO5", 2), (DEMO_COURSE, "CO5", "PO6", 3),
        (DEMO_COURSE, "CO1", "PSO1", 3), (DEMO_COURSE, "CO5", "PSO2", 2),
    ]
    cur.executemany("INSERT INTO co_po_map VALUES (?,?,?,?)", po_map)

    indirect = []
    for roll in demo_students:
        for co in ["CO1", "CO2", "CO3", "CO4", "CO5"]:
            base = 55 if co == "CO4" else 76
            indirect.append((roll, DEMO_COURSE, co,
                             round(max(30.0, min(100.0, random.gauss(base, 9))), 1)))
    cur.executemany(
        "INSERT INTO indirect_scores (demo_roll, course_code, co_code, score_percent)"
        " VALUES (?,?,?,?)", indirect)

    audit = [
        ("DEMO_results_2024-25_upload.xlsx", "results", "demo_seed", "2025-05-10", len(results) // 2, "ok"),
        ("DEMO_results_2025-26_upload.xlsx", "results", "demo_seed", "2026-05-10", len(results) // 2, "ok"),
        ("DEMO_placements_upload.xlsx", "placements", "demo_seed", "2026-04-15", len(placements), "ok"),
        ("DEMO_research_upload.xlsx", "research", "demo_seed", "2026-03-01", len(research), "ok"),
        ("DEMO_attendance_upload.xlsx", "attendance", "demo_seed", "2026-02-01", len(attendance), "ok"),
        ("DEMO_CSD301_questionwise.xlsx", "question_marks", "demo_seed", "2026-01-20", len(qmarks), "ok"),
    ]
    # Phase 2 demo: mentor assignments for CSD students (alternating).
    # DEMO rolls only; generated DB has no login users.
    assignments = [(roll, "demo_seed" if i % 2 == 0 else "demo_seed", "CSD")
                   for i, (roll, _b) in enumerate(students_by_dept["CSD"])]
    cur.executemany("INSERT INTO mentor_assignments VALUES (?,?,?)", assignments)

    cur.executemany(
        "INSERT INTO uploads_audit (source_file, dataset, uploaded_by, uploaded_at, row_count, status)"
        " VALUES (?,?,?,?,?,?)", audit)

    conn.commit()
    conn.close()
    print(f"DEMO DB created: {DB_PATH} (seed={SEED})")
    print(f"  students(dept x batch x 25): {sum(len(v) for v in students_by_dept.values())}")
    print(f"  subject_results={len(results)} attendance={len(attendance)} "
          f"placements={len(placements)} question_marks={len(qmarks)}")


if __name__ == "__main__":
    main()
