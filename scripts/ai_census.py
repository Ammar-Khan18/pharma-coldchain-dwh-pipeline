"""
ai_census.py  —  Milestone 5: one snapshot of the whole platform, for
before/after comparisons in the rehearsal and for proving a reset.

    python scripts/ai_census.py snap  <out.json>
    python scripts/ai_census.py diff  <before.json> <after.json>

`snap` records:
  * the row count of every table in the DuckDB schemas sdi, ier, eet, ai
  * the row count of every table in the Postgres schemas ods, mart, mart_ier,
    mart_eet, mart_ai (and meta, reported separately: meta only grows)
  * the latest test result per mart from meta.test_result_log
  * the AI 360 headline (mart_ai.v_ai_overview_kpi) and action-flag counts
  * file counts in the landing, archive and stream folders

Nothing is written anywhere except <out.json>. DuckDB is opened read-only, so
run it while no transform is writing.

Connection settings come from the environment only (scripts/airflow_env.sh):
IDA_PG_PASSWORD, and optionally IDA_PG_HOST / IDA_PG_PORT / IDA_PG_USER /
IDA_PG_DB; DUCKDB_DIR, LANDING_DIR, ARCHIVE_DIR, STREAM_LANDING_DIR.
"""
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

DUCK_SCHEMAS = ("sdi", "ier", "eet", "ai")
PG_SCHEMAS = ("ods", "mart", "mart_ier", "mart_eet", "mart_ai")


def _pg():
    import psycopg2
    return psycopg2.connect(
        host=os.environ.get("IDA_PG_HOST", "127.0.0.1"),
        port=int(os.environ.get("IDA_PG_PORT", "5432")),
        dbname=os.environ.get("IDA_PG_DB", "ida_staging"),
        user=os.environ.get("IDA_PG_USER", "ida_user"),
        password=os.environ["IDA_PG_PASSWORD"])


def _plain(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def _count_files(d):
    if not d or not Path(d).is_dir():
        return None
    return sum(1 for p in Path(d).rglob("*") if p.is_file())


def snap() -> dict:
    import duckdb
    out = {"taken_at": datetime.now().isoformat(timespec="seconds"),
           "duckdb": {}, "postgres": {}, "meta": {}, "tests": {},
           "ai_kpi": {}, "ai_action_flags": {}, "files": {}}

    db = Path(os.environ["DUCKDB_DIR"]) / "sdi_mart.duckdb"
    con = duckdb.connect(str(db), read_only=True)
    try:
        tables = con.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' AND table_schema IN "
            f"({','.join(repr(s) for s in DUCK_SCHEMAS)}) ORDER BY 1, 2").fetchall()
        for s, t in tables:
            out["duckdb"][f"{s}.{t}"] = con.execute(
                f'SELECT count(*) FROM {s}."{t}"').fetchone()[0]
    finally:
        con.close()

    with _pg() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' AND table_schema = ANY(%s) "
            "ORDER BY 1, 2", (list(PG_SCHEMAS) + ["meta"],))
        for s, t in cur.fetchall():
            cur.execute(f'SELECT count(*) FROM {s}."{t}"')
            n = cur.fetchone()[0]
            (out["meta"] if s == "meta" else out["postgres"])[f"{s}.{t}"] = n

        cur.execute(
            "SELECT DISTINCT ON (mart) mart, etl_batch_id, "
            "       count(*) FILTER (WHERE status = 'PASS')  OVER w, "
            "       count(*) FILTER (WHERE status = 'FAIL')  OVER w, "
            "       count(*) OVER w "
            "  FROM meta.test_result_log "
            "WINDOW w AS (PARTITION BY mart, etl_batch_id) "
            " ORDER BY mart, logged_at DESC")
        for mart, batch, p, f, n in cur.fetchall():
            out["tests"][mart] = {"etl_batch_id": batch, "pass": p,
                                  "fail": f, "total": n}

        cur.execute("SELECT * FROM mart_ai.v_ai_overview_kpi")
        row = cur.fetchone()
        if row:
            out["ai_kpi"] = {d.name: _plain(v)
                             for d, v in zip(cur.description, row)}
        cur.execute('SELECT "ActionFlag", count(*) FROM mart_ai.v_ai_action_list '
                    "GROUP BY 1 ORDER BY 1")
        out["ai_action_flags"] = dict(cur.fetchall())

    for k in ("LANDING_DIR", "ARCHIVE_DIR", "STREAM_LANDING_DIR"):
        out["files"][k] = _count_files(os.environ.get(k))
    return out


def diff(a: dict, b: dict) -> int:
    """Print every count that differs; return the number of differences."""
    n = 0
    for section in ("duckdb", "postgres", "meta", "ai_kpi",
                    "ai_action_flags", "files"):
        keys = sorted(set(a.get(section, {})) | set(b.get(section, {})))
        rows = [(k, a[section].get(k), b[section].get(k)) for k in keys
                if a[section].get(k) != b[section].get(k)]
        print(f"== {section}: {len(rows)} difference(s)")
        for k, x, y in rows:
            delta = ""
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                delta = f"  ({y - x:+,})" if isinstance(x, int) else f"  ({y - x:+,.2f})"
            print(f"   {k:<55} {x!s:>16} -> {y!s:<16}{delta}")
        if section != "meta":          # meta only grows; not a reset failure
            n += len(rows)
    print("== tests (latest per mart)")
    for m in sorted(set(a.get("tests", {})) | set(b.get("tests", {}))):
        x, y = a["tests"].get(m, {}), b["tests"].get(m, {})
        print(f"   {m:<6} {x.get('pass')}/{x.get('total')} -> "
              f"{y.get('pass')}/{y.get('total')}  fail={y.get('fail')}")
    return n


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "snap":
        Path(sys.argv[2]).write_text(json.dumps(snap(), indent=1, default=_plain))
        print(f"written {sys.argv[2]}")
    elif len(sys.argv) == 4 and sys.argv[1] == "diff":
        a, b = (json.loads(Path(p).read_text()) for p in sys.argv[2:4])
        sys.exit(1 if diff(a, b) else 0)
    else:
        print(__doc__)
        sys.exit(2)
