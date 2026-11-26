"""Database connection and SQL runner helpers for Meridian Threads warehouse."""

import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


def get_connection(dbname: str | None = None):
    """Create a PostgreSQL connection using environment variables."""
    import psycopg2

    return psycopg2.connect(
        host=os.getenv("PGHOST", "localhost"),
        port=int(os.getenv("PGPORT", "5433")),
        dbname=dbname or os.getenv("PGDATABASE", "meridian_warehouse"),
        user=os.getenv("PGUSER", "postgres"),
        password=os.getenv("PGPASSWORD", ""),
    )


def ensure_database_exists():
    """Create target database if it does not exist yet."""
    target_db = os.getenv("PGDATABASE", "meridian_warehouse")
    conn = get_connection(dbname="postgres")
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target_db,))
            if cur.fetchone() is None:
                cur.execute(f'CREATE DATABASE "{target_db}"')
                print(f"Created database: {target_db}")
    finally:
        conn.close()


def execute_sql_file(conn, relative_path: str):
    """Execute a SQL file relative to repository root."""
    sql_path = ROOT_DIR / relative_path
    sql_text = sql_path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql_text)
    conn.commit()
