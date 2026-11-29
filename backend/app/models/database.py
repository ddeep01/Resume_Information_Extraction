import sqlite3
from pathlib import Path

def get_db_connection(db_path: Path):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn

def init_db(db_path: Path):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = get_db_connection(db_path)
    try:
        cursor = conn.cursor()

        # 1. Sessions Table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            job_title TEXT NOT NULL,
            job_description TEXT,
            required_degree TEXT NOT NULL,
            required_specialization TEXT NOT NULL,
            minimum_experience REAL NOT NULL,
            minimum_publications INTEGER NOT NULL,
            publication_window_years INTEGER NOT NULL,
            top_n INTEGER NOT NULL,
            scoring_weights TEXT NOT NULL,
            processing_status TEXT NOT NULL,
            current_stage TEXT,
            total_candidates INTEGER DEFAULT 0,
            processed_candidates INTEGER DEFAULT 0,
            failed_candidates INTEGER DEFAULT 0,
            shortlisted_candidates INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            is_demo INTEGER DEFAULT 0
        )
        """)

        # Ensure is_demo column exists on legacy databases
        cursor.execute("PRAGMA table_info(sessions)")
        session_cols = {row["name"] for row in cursor.fetchall()}
        if "is_demo" not in session_cols:
            cursor.execute("ALTER TABLE sessions ADD COLUMN is_demo INTEGER DEFAULT 0")

        # 2. Candidates Table (composite primary key (session_id, candidate_id) so multiple sessions can share CAND-0001..N)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidates (
            candidate_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            source_file TEXT NOT NULL,
            full_name TEXT,
            current_designation TEXT,
            email TEXT,
            phone TEXT,
            education_json TEXT NOT NULL,
            publications_json TEXT NOT NULL,
            experience_json TEXT NOT NULL,
            shortlisting_json TEXT NOT NULL,
            eligible INTEGER DEFAULT 0,
            shortlisted INTEGER DEFAULT 0,
            final_score REAL DEFAULT 0.0,
            rank INTEGER,
            created_at TEXT NOT NULL,
            PRIMARY KEY (session_id, candidate_id),
            FOREIGN KEY (session_id) REFERENCES sessions (session_id) ON DELETE CASCADE
        )
        """)

        # Migrate legacy candidates table if it had single-column PK on candidate_id
        cursor.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='candidates'")
        cand_sql_row = cursor.fetchone()
        if cand_sql_row and "candidate_id TEXT PRIMARY KEY" in (cand_sql_row["sql"] or ""):
            cursor.execute("ALTER TABLE candidates RENAME TO candidates_legacy")
            cursor.execute("""
            CREATE TABLE candidates (
                candidate_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                source_file TEXT NOT NULL,
                full_name TEXT,
                current_designation TEXT,
                email TEXT,
                phone TEXT,
                education_json TEXT NOT NULL,
                publications_json TEXT NOT NULL,
                experience_json TEXT NOT NULL,
                shortlisting_json TEXT NOT NULL,
                eligible INTEGER DEFAULT 0,
                shortlisted INTEGER DEFAULT 0,
                final_score REAL DEFAULT 0.0,
                rank INTEGER,
                created_at TEXT NOT NULL,
                PRIMARY KEY (session_id, candidate_id),
                FOREIGN KEY (session_id) REFERENCES sessions (session_id) ON DELETE CASCADE
            )
            """)
            cursor.execute("""
            INSERT OR IGNORE INTO candidates
            SELECT candidate_id, session_id, source_file, full_name, current_designation,
                   email, phone, education_json, publications_json, experience_json,
                   shortlisting_json, eligible, shortlisted, final_score, rank, created_at
            FROM candidates_legacy
            """)
            cursor.execute("DROP TABLE candidates_legacy")

        # 2b. Flagged / Failed Candidates Table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS failed_candidates (
            candidate_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            source_file TEXT,
            error TEXT NOT NULL,
            raw_text TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (session_id, candidate_id),
            FOREIGN KEY (session_id) REFERENCES sessions (session_id) ON DELETE CASCADE
        )
        """)

        # 3. Institution Cache Table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS institution_cache (
            institution_name TEXT PRIMARY KEY,
            tier TEXT NOT NULL,
            score REAL NOT NULL,
            reason TEXT,
            updated_at TEXT NOT NULL
        )
        """)

        # 4. Publication Venue Cache Table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS publication_venue_cache (
            venue_name TEXT PRIMARY KEY,
            tier TEXT NOT NULL,
            score REAL NOT NULL,
            reason TEXT,
            updated_at TEXT NOT NULL
        )
        """)

        conn.commit()
    finally:
        conn.close()
