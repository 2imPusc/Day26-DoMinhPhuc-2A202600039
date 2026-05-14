"""Create and seed the SQLite lab database.

Run once before starting the MCP server:

    python implementation/init_db.py

Safe to re-run: it drops and recreates every table so the dataset stays
deterministic for demos, verification, and Inspector testing.

Data model: a tiny relational school dataset so search / insert / aggregate
are all easy to demonstrate.

    students     - one row per student   (id, name, cohort, score)
    courses      - one row per course    (id, title, credits)
    enrollments  - links students/courses (id, student_id, course_id, grade)
"""

import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab.db")

SCHEMA_SQL = """
DROP TABLE IF EXISTS enrollments;
DROP TABLE IF EXISTS courses;
DROP TABLE IF EXISTS students;

CREATE TABLE students (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT    NOT NULL,
    cohort  TEXT    NOT NULL,           -- e.g. A1, A2, B1
    score   REAL    NOT NULL            -- overall score, 0-100
);

CREATE TABLE courses (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    title    TEXT    NOT NULL,
    credits  INTEGER NOT NULL           -- credit hours
);

CREATE TABLE enrollments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id  INTEGER NOT NULL REFERENCES students(id),
    course_id   INTEGER NOT NULL REFERENCES courses(id),
    grade       TEXT                    -- letter grade, NULL if not graded yet
);
"""

SEED_SQL = """
INSERT INTO students (name, cohort, score) VALUES
    ('Mai Anh',      'A1', 88.5),
    ('Bao Tran',     'A1', 72.0),
    ('Cuong Le',     'A2', 91.0),
    ('Diem Pham',    'A2', 65.5),
    ('Hoang Nguyen', 'B1', 79.0),
    ('Lan Vo',       'B1', 84.0);

INSERT INTO courses (title, credits) VALUES
    ('Intro to Databases',   3),
    ('Machine Learning',     4),
    ('Web Development',      3),
    ('Operating Systems',    4);

INSERT INTO enrollments (student_id, course_id, grade) VALUES
    (1, 1, 'A'),
    (1, 2, 'B'),
    (2, 1, 'C'),
    (2, 3, 'B'),
    (3, 2, 'A'),
    (3, 4, 'A'),
    (4, 1, 'D'),
    (4, 3, NULL),
    (5, 2, 'B'),
    (5, 4, 'C'),
    (6, 3, 'A'),
    (6, 4, NULL);
"""


def create_database(db_path: str = DB_PATH) -> str:
    """Open the SQLite file, build the schema, seed sample rows, and commit.

    Returns the absolute path to the database file.
    """
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.executescript(SEED_SQL)
        conn.commit()
    finally:
        conn.close()
    return db_path


if __name__ == "__main__":
    path = create_database()
    conn = sqlite3.connect(path)
    counts = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("students", "courses", "enrollments")
    }
    conn.close()
    print(f"Created database at {path}")
    print("Row counts:", counts)
