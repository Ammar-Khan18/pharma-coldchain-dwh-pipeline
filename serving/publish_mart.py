"""
Publish the DuckDB mart to Postgres (schema `mart`) so Power BI can read it.
WBS 1.3.6 / 3.3. Later this runs as the last task of the transform DAG.

WHY
  DuckDB is a single file that only one program can write at a time, and it sits
  inside Linux. Power BI runs on Windows. So after each transform we place a copy
  of every mart table on a "serving shelf" in Postgres, which both Windows and
  Linux tools can read at the same time.
  DuckDB stays the OLAP engine: transformations and the query layer run there.

HOW
  For each table in DuckDB schema `sdi`: export it to CSV, then in ONE Postgres
  transaction, TRUNCATE the mart copy and COPY the new rows in. Power BI never sees
  a half-refreshed mart. Tables are created automatically, and recreated if their
  columns change.

TWO MARTS, ONE SCRIPT (Milestone 3, decision D1)
  Phase 2 (IER) publishes the same way, out of the same DuckDB file, so this
  script takes the pair of schemas as arguments instead of hard-coding them:

      duckdb schema `sdi`  ->  postgres schema `mart`      (Phase 1, default)
      duckdb schema `ier`  ->  postgres schema `mart_ier`   (Phase 2)

  The pairs are declared once in MARTS below and nothing else is accepted. The
  script can therefore only ever TRUNCATE / DROP inside the target schema it was
  asked for, and a typo cannot point it at `ods`, `meta`, `public` or the other
  mart: _check_pair() raises before a connection is opened. Each pair also names
  its own BI-views file, so publishing one mart never rebuilds the other's views.

WHERE TO RUN
  Ubuntu (WSL), venv active:
      python ~/pipeline/serving/publish_mart.py            # sdi  -> mart
      python ~/pipeline/serving/publish_mart.py ier        # ier  -> mart_ier
  Optional env vars: SDI_DUCKDB (path to .duckdb), IDA_PG_DSN (psycopg2 DSN).
"""
import os
import sys
import tempfile
import time
from pathlib import Path

import duckdb
import psycopg2

DUCKDB_PATH = Path(os.environ.get("SDI_DUCKDB", Path.home() / "pipeline" / "marts" / "sdi_mart.duckdb"))

def _default_pg_dsn() -> str:
    """Postgres DSN from the environment; never from the repo. See
    config/pg_dsn.example. IDA_PG_DSN is honoured if set; otherwise one is
    built from IDA_PG_PASSWORD (required) and optional IDA_PG_HOST / PORT /
    USER / DB. Raises if no password is set, so an unconfigured import
    fails loudly instead of falling back to a hardcoded password."""
    dsn = os.environ.get("IDA_PG_DSN")
    if dsn:
        return dsn
    pw = os.environ.get("IDA_PG_PASSWORD")
    if not pw:
        raise RuntimeError(
            "Set IDA_PG_PASSWORD (or IDA_PG_DSN directly) in the environment "
            "before using this module; see config/pg_dsn.example.")
    return (f"host={os.environ.get('IDA_PG_HOST','localhost')} "
            f"port={os.environ.get('IDA_PG_PORT','5432')} "
            f"dbname={os.environ.get('IDA_PG_DB','ida_staging')} "
            f"user={os.environ.get('IDA_PG_USER','ida_user')} "
            f"password={pw}")


PG_DSN = _default_pg_dsn()
SOURCE_SCHEMA = "sdi"
TARGET_SCHEMA = "mart"

SQL_PG = Path(__file__).resolve().parent.parent / "sql" / "postgres"

# The ONLY schema pairs this script will publish, and the BI-views file that
# belongs to each. The Power BI views sit on top of the mart tables this script
# refreshes; a mart table whose columns changed is DROP+recreated below, which
# Postgres refuses while a view depends on it — so we drop that schema's views
# before touching its tables, then re-run its (idempotent CREATE + GRANT) file in
# the same transaction, so Power BI always sees fresh views over fresh data.
MARTS = {
    "sdi": {"target": "mart",     "views": SQL_PG / "07_bi_views.sql"},
    "ier": {"target": "mart_ier", "views": SQL_PG / "10_bi_views_ier.sql"},
    "eet": {"target": "mart_eet", "views": SQL_PG / "14_bi_views_eet.sql"},
    # Milestone 5: the All-Integrated constellation.
    "ai":  {"target": "mart_ai",  "views": SQL_PG / "17_bi_views_ai.sql"},
}

# Schemas this script must never be allowed to write to, whatever it is asked.
FORBIDDEN_TARGETS = {"ods", "meta", "stg", "public", "information_schema", "pg_catalog"}


def _check_pair(source_schema: str, target_schema: str) -> Path:
    """Validate the (duckdb schema -> postgres schema) pair and return its views
    file. Raises before anything is opened, because every destructive statement
    in publish() is aimed at target_schema."""
    spec = MARTS.get(source_schema)
    if spec is None:
        raise ValueError(
            f"unknown source schema {source_schema!r}; "
            f"declare it in MARTS first (known: {sorted(MARTS)})")
    if target_schema != spec["target"]:
        raise ValueError(
            f"refusing to publish duckdb schema {source_schema!r} into "
            f"{target_schema!r}: MARTS pairs it with {spec['target']!r} only")
    if target_schema.lower() in FORBIDDEN_TARGETS:
        raise ValueError(f"refusing to publish into protected schema {target_schema!r}")
    return spec["views"]


def pg_type(duck_type: str) -> str:
    """Translate a DuckDB column type into a Postgres one."""
    t = duck_type.upper()
    if t.startswith("DECIMAL") or t.startswith("NUMERIC"):
        return t.replace("DECIMAL", "NUMERIC")
    return {
        "TINYINT": "SMALLINT", "SMALLINT": "SMALLINT", "INTEGER": "INTEGER",
        "BIGINT": "BIGINT", "HUGEINT": "NUMERIC(38,0)", "DOUBLE": "DOUBLE PRECISION",
        "FLOAT": "REAL", "VARCHAR": "TEXT", "BOOLEAN": "BOOLEAN", "DATE": "DATE",
        "TIMESTAMP": "TIMESTAMP", "TIMESTAMP WITH TIME ZONE": "TIMESTAMPTZ",
        "TIME": "TIME", "UUID": "UUID",
    }.get(t, "TEXT")


def publish(duckdb_path=DUCKDB_PATH, pg_dsn=PG_DSN, source_schema=SOURCE_SCHEMA,
            target_schema=TARGET_SCHEMA) -> list[dict]:
    """Copy every table of duckdb `source_schema` into postgres `target_schema`.
    Returns one dict per table: table, rows, seconds.

    The pair must be one declared in MARTS, so this function can only ever drop
    or truncate tables inside the target schema it is paired with."""
    bi_views_sql = _check_pair(source_schema, target_schema)
    duck = duckdb.connect(str(duckdb_path), read_only=True)
    tables = [r[0] for r in duck.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = ? "
        "AND table_type = 'BASE TABLE' ORDER BY table_name", [source_schema]).fetchall()]
    # Do NOT publish the seed_* lookup tables to the serving layer.
    tables = [t for t in tables if not t.startswith("seed_")]
    if not tables:
        sys.exit(f"No tables in DuckDB schema '{source_schema}' ({duckdb_path}). Run the schema DDL first.")

    pg = psycopg2.connect(pg_dsn)
    results = []
    try:
        with pg, pg.cursor() as cur, tempfile.TemporaryDirectory() as tmp:
            # Drop the BI views first: they depend on the mart tables, and the
            # DROP TABLE below (for a changed column list) would fail otherwise.
            # They are recreated from BI_VIEWS_SQL after the tables are refreshed.
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {target_schema}")
            cur.execute("SELECT table_name FROM information_schema.views "
                        "WHERE table_schema = %s", (target_schema,))
            for (view,) in cur.fetchall():
                cur.execute(f'DROP VIEW IF EXISTS {target_schema}."{view}" CASCADE')
            # Drop any mart table that no longer exists in the DuckDB mart (old
            # lowercase fact_sales / dim_channel / … and any un-published seed_*),
            # in the SAME transaction as the republish, so Power BI never sees them.
            cur.execute("SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = %s AND table_type = 'BASE TABLE'", (target_schema,))
            keep = set(tables)
            for (stale,) in [r for r in cur.fetchall() if r[0] not in keep]:
                cur.execute(f'DROP TABLE IF EXISTS {target_schema}."{stale}" CASCADE')
            for tbl in tables:
                t0 = time.time()
                cols = duck.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_catalog = current_database() AND table_schema = ? AND table_name = ? "
                    "ORDER BY ordinal_position", [source_schema, tbl]).fetchall()
                wanted = [(c, pg_type(t)) for c, t in cols]

                # Does the Postgres copy exist with the same columns? If not, rebuild it.
                cur.execute("SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
                            (target_schema, tbl))
                existing = [r[0] for r in cur.fetchall()]
                if existing != [c for c, _ in wanted]:
                    cur.execute(f'DROP TABLE IF EXISTS {target_schema}."{tbl}"')
                    col_sql = ", ".join(f'"{c}" {t}' for c, t in wanted)
                    cur.execute(f'CREATE TABLE {target_schema}."{tbl}" ({col_sql})')

                csv_path = Path(tmp) / f"{tbl}.csv"
                duck.execute(f"COPY (SELECT * FROM {source_schema}.\"{tbl}\") "
                             f"TO '{csv_path.as_posix()}' (FORMAT csv, HEADER true)")
                cur.execute(f'TRUNCATE {target_schema}."{tbl}"')
                with open(csv_path, encoding="utf-8") as fh:
                    cur.copy_expert(f'COPY {target_schema}."{tbl}" FROM STDIN WITH (FORMAT csv, HEADER true)', fh)
                cur.execute(f'SELECT COUNT(*) FROM {target_schema}."{tbl}"')
                n = cur.fetchone()[0]
                results.append({"table": f"{target_schema}.{tbl}", "rows": n,
                                "seconds": round(time.time() - t0, 3)})
            # Re-apply read-only grants so bi_reader (Power BI / Grafana) can SELECT
            # every mart table, including any just (re)created. Same transaction.
            cur.execute(f"GRANT USAGE ON SCHEMA {target_schema} TO bi_reader")
            cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {target_schema} TO bi_reader")
            # Recreate the Power BI views over the freshly-published tables (same
            # transaction, so Power BI never sees tables without their views). The
            # file is idempotent (DROP VIEW IF EXISTS ... CREATE ... GRANT).
            if bi_views_sql.exists():
                cur.execute(bi_views_sql.read_text(encoding="utf-8"))
            else:
                print(f"WARNING: {bi_views_sql} not found; BI views NOT recreated.",
                      file=sys.stderr)
            # leaving the `with pg` block commits everything at once
        with pg, pg.cursor() as cur:
            for r in results:
                cur.execute(f"ANALYZE {r['table'].split('.')[0]}.\"{r['table'].split('.')[1]}\"")
    finally:
        pg.close()
        duck.close()
    return results


if __name__ == "__main__":
    # one optional argument: the DuckDB schema to publish (default sdi).
    src = sys.argv[1] if len(sys.argv) > 1 else SOURCE_SCHEMA
    if src not in MARTS:
        sys.exit(f"usage: publish_mart.py [{' | '.join(sorted(MARTS))}]")
    tgt = MARTS[src]["target"]
    out = publish(source_schema=src, target_schema=tgt)
    for r in out:
        print(f"{r['table']:<35} {r['rows']:>10,} rows  {r['seconds']:>7.3f} s")
    print(f"Published {len(out)} tables from DuckDB '{src}' to Postgres schema '{tgt}'.")
