"""Run Part A audit queries, Part D 8 analytical queries, and Part E EXPLAIN ANALYZE comparison."""

import argparse
from pathlib import Path
import re

from db import ROOT_DIR, get_connection


def split_sql_statements(sql_text: str) -> list[str]:
    """Split a SQL script on top-level semicolons while ignoring comments."""
    cleaned_lines = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        cleaned_lines.append(line)
    joined = "\n".join(cleaned_lines)
    return [stmt.strip() for stmt in joined.split(";") if stmt.strip()]


def print_rows(cur, limit: int = 8):
    if cur.description is None:
        return
    cols = [d[0] for d in cur.description]
    rows = cur.fetchmany(limit)
    print(" | ".join(cols))
    print("-" * (len(" | ".join(cols)) + 4))
    for row in rows:
        print(" | ".join(str(v) for v in row))


def run_audit(conn):
    print("\n================ PART A: LEGACY TABLE AUDIT ================")
    sql_text = (ROOT_DIR / "sql/01_audit_queries.sql").read_text(encoding="utf-8")
    stmts = split_sql_statements(sql_text)
    with conn.cursor() as cur:
        for i, stmt in enumerate(stmts, 1):
            print(f"\n--- Audit Query {i} ---")
            cur.execute(stmt)
            print_rows(cur, limit=10)


def run_analytical_queries(conn):
    print("\n================ PART D: 8 ANALYTICAL QUERIES ================")
    sql_text = (ROOT_DIR / "sql/03_queries.sql").read_text(encoding="utf-8")
    stmts = split_sql_statements(sql_text)
    with conn.cursor() as cur:
        for i, stmt in enumerate(stmts, 1):
            print(f"\n--- Query {i} (top 8 rows) ---")
            cur.execute(stmt)
            print_rows(cur, limit=8)


def run_explain_comparison(conn):
    print("\n================ PART E: EXPLAIN ANALYZE BEFORE VS AFTER ================")
    sql_text = (ROOT_DIR / "sql/04_indexes_and_explain.sql").read_text(encoding="utf-8")
    stmts = split_sql_statements(sql_text)
    # Statements 1-2 drop indexes, 3-4 are baseline EXPLAIN ANALYZE, 5-6 create indexes, 7-8 ANALYZE
    drop_stmts = [s for s in stmts if s.upper().startswith("DROP INDEX")]
    explain_stmts = [s for s in stmts if s.upper().startswith("EXPLAIN ANALYZE")]
    create_stmts = [s for s in stmts if s.upper().startswith("CREATE INDEX")]
    analyze_stmts = [s for s in stmts if s.upper().startswith("ANALYZE")]

    with conn.cursor() as cur:
        for s in drop_stmts:
            cur.execute(s)
        conn.commit()

        before_plans = []
        for idx, s in enumerate(explain_stmts, 1):
            cur.execute(s)
            plan_lines = [r[0] for r in cur.fetchall()]
            before_plans.append(plan_lines)
            print(f"\n--- Slow Query {idx} BEFORE Index ---")
            for line in plan_lines:
                print(line)

        for s in create_stmts:
            cur.execute(s)
        for s in analyze_stmts:
            cur.execute(s)
        conn.commit()

        after_plans = []
        for idx, s in enumerate(explain_stmts, 1):
            cur.execute(s)
            plan_lines = [r[0] for r in cur.fetchall()]
            after_plans.append(plan_lines)
            print(f"\n--- Slow Query {idx} AFTER Index ---")
            for line in plan_lines:
                print(line)

        # Print quick summary of execution times
        print("\n--- Execution Time Summary ---")
        for idx, (bp, ap) in enumerate(zip(before_plans, after_plans), 1):
            bt = next((l for l in bp if "Execution Time:" in l), "")
            at = next((l for l in ap if "Execution Time:" in l), "")
            print(f"Query {idx}: BEFORE -> {bt.strip()} | AFTER -> {at.strip()}")


def main():
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)

    parser = argparse.ArgumentParser(description="Run audit, analytical queries, and EXPLAIN ANALYZE")
    parser.add_argument("--part", choices=["audit", "queries", "explain", "all"], default="all")
    args = parser.parse_args()

    conn = get_connection()
    try:
        if args.part in ("audit", "all"):
            run_audit(conn)
        if args.part in ("explain", "all"):
            run_explain_comparison(conn)
        if args.part in ("queries", "all"):
            run_analytical_queries(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
