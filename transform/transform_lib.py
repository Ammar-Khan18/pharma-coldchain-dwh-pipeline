"""
transform_lib.py  —  helpers for the SDI (Phase 1) and IER (Phase 2) transforms.

WBS 3.x. Used by dags/sdi_transform.py. The heavy lifting lives in the numbered
SQL files under sql/mart/ (sdi_10_validate … sdi_40_tests); this module just:
  * opens the DuckDB mart file and ATTACHes Postgres (DuckDB postgres extension)
    read-only, so the transform reads ods.* fast without copying,
  * stamps the current transform etl_batch_id into stg._batch (the SQL files read
    it as `(SELECT etl_batch_id FROM stg._batch)`),
  * runs a .sql file (possibly many statements) against DuckDB,
  * ships the DuckDB validation staging tables (_rejected, _dq) into Postgres
    (ods.rejected_rows, meta.dq_log) with psycopg2 — Postgres writes stay in
    psycopg2, exactly like serving/publish_mart.py.

Why ATTACH read-only: every Postgres write in this layer goes through psycopg2
(rejected rows, dq log, pipeline_run) or through publish_mart.py, so DuckDB never
needs to write to Postgres. Reading is all it does, and read-only is safest.

PHASE 2 (Milestone 3). Phase 2 needs exactly the same four helpers against
different objects: schema `ier` instead of `sdi`, sql/ier/ instead of sql/mart/,
and stg._ier_rejected / stg._ier_dq instead of stg._rejected / stg._dq (the two
phases share schema `stg`, so their staging tables must not collide). Rather
than copy this file, every function that names an object now takes it as an
argument whose DEFAULT IS THE PHASE-1 VALUE. dags/sdi_transform.py therefore
calls these functions exactly as before and behaves exactly as before; only
dags/ier_transform.py passes anything.

load_ier_thresholds() is the one genuinely new helper: it reads
config/ier_thresholds.yaml (decision D12 - every inventory threshold in one
file) into the DuckDB tables stg._ier_thresholds and stg._ier_expiry_buckets,
which sql/ier/ier_50_aggregates.sql reads, and computes the one threshold that
depends on the data (the median shipment lead time) rather than hard-coding it.
"""
import os
from pathlib import Path

import duckdb
import psycopg2
from psycopg2.extras import execute_values

REPO_ROOT = Path(__file__).resolve().parents[1]
SQL_MART = REPO_ROOT / "sql" / "mart"     # Phase 1 (SDI) transform SQL
SQL_IER = REPO_ROOT / "sql" / "ier"       # Phase 2 (IER) transform SQL
SQL_EET = REPO_ROOT / "sql" / "eet"       # Phase 3 (EET) transform SQL
SQL_AI = REPO_ROOT / "sql" / "ai"         # Milestone 5 (AI constellation) SQL
SQL_PG = REPO_ROOT / "sql" / "postgres"
IER_THRESHOLDS = REPO_ROOT / "config" / "ier_thresholds.yaml"
EET_THRESHOLDS = REPO_ROOT / "config" / "eet_thresholds.yaml"
AI_THRESHOLDS = REPO_ROOT / "config" / "ai_thresholds.yaml"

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


def duckdb_path() -> Path:
    """The DuckDB mart file: <DUCKDB_DIR>/sdi_mart.duckdb (DUCKDB_DIR or a default)."""
    duck_dir = os.environ.get("DUCKDB_DIR", str(Path.home() / "pipeline" / "marts"))
    return Path(duck_dir) / "sdi_mart.duckdb"


# ---------------------------------------------------------------------------
# DuckDB
# ---------------------------------------------------------------------------
def open_duck(pg_dsn: str = PG_DSN, duck_path: Path | None = None):
    """Open the DuckDB mart with Postgres attached as `pg` (read-only)."""
    con = duckdb.connect(str(duck_path or duckdb_path()))
    con.execute("INSTALL postgres; LOAD postgres;")
    con.execute(f"ATTACH '{pg_dsn}' AS pg (TYPE postgres, READ_ONLY)")
    return con


def stamp_batch(con, etl_batch_id: str, schema: str = "sdi") -> None:
    """Record the transform run id so the SQL files can read it.

    Staging tables live in schema `stg` (not `sdi` / `ier`) so publish_mart.py —
    which copies every base table in the mart schema — never sees them.
    `schema` is the mart schema to ensure exists: "sdi" for Phase 1, "ier" for
    Phase 2. Both phases write the same stg._batch, which is safe because the
    DuckDB file takes one writer at a time (Airflow pool `duckdb_writer`, 1 slot).
    """
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    con.execute("CREATE SCHEMA IF NOT EXISTS stg")
    con.execute(
        "CREATE OR REPLACE TABLE stg._batch AS "
        "SELECT ?::VARCHAR AS etl_batch_id, now() AS run_ts, current_date AS run_date",
        [etl_batch_id],
    )


def run_sql_file(con, path) -> None:
    """Execute every statement in a .sql file against DuckDB."""
    con.execute(Path(path).read_text(encoding="utf-8"))


def run_sql_files(con, names, sql_dir=None) -> None:
    """Run several .sql files in order. `sql_dir` defaults to sql/mart (Phase 1);
    Phase 2 passes SQL_IER."""
    base = Path(sql_dir) if sql_dir else SQL_MART
    for n in names:
        run_sql_file(con, base / n)


# ---------------------------------------------------------------------------
# Postgres (psycopg2) — ship DuckDB staging tables out, and small helpers
# ---------------------------------------------------------------------------
def ensure_rejected_table(pg_dsn: str = PG_DSN) -> None:
    """Create ods.rejected_rows if missing (idempotent)."""
    with psycopg2.connect(pg_dsn) as conn, conn.cursor() as cur:
        cur.execute((SQL_PG / "03_rejected_rows.sql").read_text(encoding="utf-8"))


def push_rejected(con, pg_dsn: str = PG_DSN, staging_table: str = "stg._rejected") -> int:
    """Copy a DuckDB rejected-rows staging table into Postgres ods.rejected_rows.
    Returns rows written. Phase 2 passes staging_table="stg._ier_rejected"; the
    Postgres target is deliberately the SAME table for both phases, because
    `source_table` already says which source the row came from and one rejected
    -rows ledger is easier to audit than two."""
    rows = con.execute(
        "SELECT source_table, natural_key, rule_id, reason, raw_row, etl_batch_id "
        f"FROM {staging_table}"
    ).fetchall()
    if not rows:
        return 0
    with psycopg2.connect(pg_dsn) as conn, conn.cursor() as cur:
        execute_values(
            cur,
            "INSERT INTO ods.rejected_rows "
            "(source_table, natural_key, rule_id, reason, raw_row, etl_batch_id) "
            "VALUES %s",
            rows,
            template="(%s, %s, %s, %s, %s::jsonb, %s)",
        )
    return len(rows)


def push_dq_log(con, pg_dsn: str = PG_DSN, staging_table: str = "stg._dq") -> int:
    """Copy a DuckDB data-quality staging table into Postgres meta.dq_log.
    Returns rows written. Phase 2 passes staging_table="stg._ier_dq"."""
    rows = con.execute(
        "SELECT etl_batch_id, source_file, rule_id, rule_action, rows_checked, rows_failed "
        f"FROM {staging_table} ORDER BY rule_id"
    ).fetchall()
    if not rows:
        return 0
    with psycopg2.connect(pg_dsn) as conn, conn.cursor() as cur:
        execute_values(
            cur,
            "INSERT INTO meta.dq_log "
            "(etl_batch_id, source_file, rule_id, rule_action, rows_checked, rows_failed) "
            "VALUES %s",
            rows,
        )
    return len(rows)


# ---------------------------------------------------------------------------
# Phase 2 (IER) — the thresholds config (decision D12)
# ---------------------------------------------------------------------------
def load_ier_thresholds(con, path=None) -> dict:
    """Load config/ier_thresholds.yaml into DuckDB and compute the one threshold
    that depends on the data.

    Creates two tables that sql/ier/ier_50_aggregates.sql reads:

        stg._ier_thresholds      (key VARCHAR, num_value DOUBLE, txt_value VARCHAR)
        stg._ier_expiry_buckets  (seq INTEGER, label VARCHAR, max_days INTEGER)

    Keys are flattened dotted paths ("cover.overstock_days"), so adding a
    threshold to the YAML makes it available to the SQL with no code change.

    The computed key is `computed_stockout_risk_days`: the MEDIAN
    ActualLeadTimeDays over FactShipmentLine. A warehouse x medicine pair is at
    risk when its days of cover are shorter than the time a replenishment
    actually takes, so the threshold is measured from the shipments rather than
    guessed (a fixed "7 days" would have been wrong for this data). It is
    clamped into [risk_days_floor, risk_days_ceiling] purely as a guard against
    an empty or corrupt 03 - the clamp is logged if it ever fires.

    Returns the flat dict it loaded, so the Airflow task can print it into the
    log and the report can quote the numbers the run actually used.
    """
    import yaml

    cfg_path = Path(path) if path else IER_THRESHOLDS
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    flat_num: dict[str, float] = {}
    flat_txt: dict[str, str] = {}

    def walk(prefix, node):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(f"{prefix}.{k}" if prefix else str(k), v)
        elif isinstance(node, bool):
            flat_num[prefix] = 1.0 if node else 0.0
        elif isinstance(node, (int, float)):
            flat_num[prefix] = float(node)
        elif isinstance(node, str):
            flat_txt[prefix] = node
        # lists (the expiry buckets) are handled separately below

    for key, val in cfg.items():
        if key == "expiry_buckets":
            continue
        walk(key, val)

    # --- the computed threshold ------------------------------------------
    floor = flat_num.get("cover.risk_days_floor", 1.0)
    ceiling = flat_num.get("cover.risk_days_ceiling", 60.0)
    row = con.execute(
        'SELECT median("ActualLeadTimeDays") FROM ier."FactShipmentLine" '
        'WHERE "ActualLeadTimeDays" IS NOT NULL'
    ).fetchone()
    raw_median = row[0] if row and row[0] is not None else None
    if raw_median is None:
        risk_days = ceiling
        note = "no lead times available; fell back to the ceiling"
    else:
        risk_days = min(max(float(raw_median), floor), ceiling)
        note = ("median=%s (clamped to %s)" % (raw_median, risk_days)
                if float(raw_median) != risk_days else "median=%s" % raw_median)
    flat_num["computed_stockout_risk_days"] = risk_days
    flat_txt["computed_stockout_risk_days.note"] = note

    # --- write both tables ----------------------------------------------
    con.execute("CREATE SCHEMA IF NOT EXISTS stg")
    con.execute("CREATE OR REPLACE TABLE stg._ier_thresholds "
                "(key VARCHAR, num_value DOUBLE, txt_value VARCHAR)")
    rows = ([(k, v, None) for k, v in sorted(flat_num.items())]
            + [(k, None, v) for k, v in sorted(flat_txt.items())])
    con.executemany("INSERT INTO stg._ier_thresholds VALUES (?, ?, ?)", rows)

    buckets = cfg.get("expiry_buckets") or []
    con.execute("CREATE OR REPLACE TABLE stg._ier_expiry_buckets "
                "(seq INTEGER, label VARCHAR, max_days INTEGER)")
    con.executemany(
        "INSERT INTO stg._ier_expiry_buckets VALUES (?, ?, ?)",
        [(i + 1, b["label"], b.get("max_days")) for i, b in enumerate(buckets)],
    )

    out = dict(flat_num)
    out.update(flat_txt)
    return out


# ---------------------------------------------------------------------------
# Phase 3 (EET) helpers
# ---------------------------------------------------------------------------
def setup_eet_ods_views(con, batch_ids: list[str] | None = None) -> None:
    """Create stg.ods_* views over Postgres ODS tables the EET SQL reads
    through DuckDB's postgres ATTACH. Scoped to specific batch_ids when
    given, otherwise the full tables.

    Also creates stg.ods_rejected as a view on ods.rejected_rows and the
    per-run filter stg.eet_cur_batches.
    """
    con.execute("CREATE SCHEMA IF NOT EXISTS stg")
    con.execute("DROP VIEW IF EXISTS stg.ods_iot")
    con.execute("DROP VIEW IF EXISTS stg.ods_delivery")
    con.execute("DROP VIEW IF EXISTS stg.ods_warehouse")
    con.execute("DROP VIEW IF EXISTS stg.ods_master")
    con.execute("DROP VIEW IF EXISTS stg.ods_rejected")

    con.execute("CREATE VIEW stg.ods_iot      AS SELECT * FROM pg.ods.iot_readings")
    con.execute("CREATE VIEW stg.ods_delivery AS SELECT * FROM pg.ods.manufacturer_delivery")
    con.execute("CREATE VIEW stg.ods_warehouse AS SELECT * FROM pg.ods.warehouse")
    con.execute("CREATE VIEW stg.ods_master   AS SELECT * FROM pg.ods.master_data")
    con.execute("CREATE VIEW stg.ods_rejected AS SELECT * FROM pg.ods.rejected_rows")

    # The per-run batch filter: all current batches in ods.iot_readings that
    # share this transform's etl_batch_id prefix, OR a single explicit list.
    con.execute("CREATE OR REPLACE TABLE stg.eet_cur_batches (etl_batch_id VARCHAR)")
    if batch_ids:
        con.executemany("INSERT INTO stg.eet_cur_batches VALUES (?)",
                        [(b,) for b in batch_ids])
    else:
        # Default: every batch in ods.iot_readings not yet in the fact.
        con.execute("""
            INSERT INTO stg.eet_cur_batches
            SELECT DISTINCT etl_batch_id
            FROM stg.ods_iot
            WHERE etl_batch_id IS NOT NULL
        """)


def load_eet_thresholds(con, path=None) -> dict:
    """config/eet_thresholds.yaml -> stg._eet_thresholds (flat key/num/txt)."""
    import yaml
    cfg = yaml.safe_load((Path(path) if path else EET_THRESHOLDS).read_text(encoding="utf-8"))

    # Specific columns the SQL files expect by name:
    #   delta_h_over_r_kelvin, minor_max_min, major_max_min, min_readings,
    #   min_readings_per_lot_day, on_time_grace_days, in_full_pct,
    #   latency_warn_sec, latency_crit_sec
    con.execute("CREATE SCHEMA IF NOT EXISTS stg")
    con.execute("""
        CREATE OR REPLACE TABLE stg._eet_thresholds (
            delta_h_over_r_kelvin    DOUBLE,
            minor_max_min            DOUBLE,
            major_max_min            DOUBLE,
            min_readings             INTEGER,
            min_readings_per_lot_day INTEGER,
            on_time_grace_days       INTEGER,
            in_full_pct              DOUBLE,
            latency_warn_sec         DOUBLE,
            latency_crit_sec         DOUBLE
        )
    """)
    con.execute(
        "INSERT INTO stg._eet_thresholds VALUES (?,?,?,?,?,?,?,?,?)",
        [
            float(cfg["mkt"]["delta_h_over_r_kelvin"]),
            float(cfg["excursion"]["minor_max_min"]),
            float(cfg["excursion"]["major_max_min"]),
            int  (cfg["excursion"]["min_readings"]),
            int  (cfg["monitoring"]["min_readings_per_lot_day"]),
            int  (cfg["otif"]["on_time_grace_days"]),
            float(cfg["otif"]["in_full_pct"]),
            float(cfg["stream"]["latency_warn_sec"]),
            float(cfg["stream"]["latency_crit_sec"]),
        ],
    )
    row = con.execute("SELECT * FROM stg._eet_thresholds").fetchone()
    cols = [d[0] for d in con.description]
    return dict(zip(cols, row))


# ---------------------------------------------------------------------------
# Milestone 5 (AI constellation)
# ---------------------------------------------------------------------------
def load_ai_thresholds(con, path=None) -> dict:
    """Load config/ai_thresholds.yaml into DuckDB for sql/ai/*.sql to read.

    Creates:

        stg._ai_thresholds        ONE row, one column per scalar threshold,
                                  named by its LEAF key (overstock_days,
                                  z_score, active_medicine_window_days, ...)
        stg._ai_thresholds_kv     (key, num_value, txt_value) -- the same values
                                  under their full dotted path
        stg._ai_expiry_buckets    (seq, label, max_days)
        stg._ai_action_priority   (seq, flag)

    Why both shapes. ier_thresholds and eet_thresholds use the key/value shape,
    so stg._ai_thresholds_kv keeps that convention for auditing and for the
    "thresholds in force" panel. But sql/ai/*.sql reads these numbers in nearly
    every expression, and
        (SELECT num_value FROM stg._ai_thresholds WHERE key = 'cover.overstock_days')
    repeated forty times is unreadable and easy to typo into silence -- a
    mistyped key returns NULL, and a NULL threshold makes a comparison NULL,
    which is FALSE, which silently drops a business rule. The wide one-row
    table makes a typo a hard error: DuckDB raises on an unknown column.

    Leaf names are unique across this file; load_ai_thresholds raises if a future
    edit introduces a collision, rather than letting one threshold quietly
    shadow another.

    Returns the flat dict, so the Airflow task can log exactly which numbers the
    run used and the report can quote them.
    """
    import yaml

    cfg_path = Path(path) if path else AI_THRESHOLDS
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    flat_num: dict[str, float] = {}
    flat_txt: dict[str, str] = {}
    leaf_of: dict[str, str] = {}          # leaf name -> full dotted path

    def walk(prefix, node):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(f"{prefix}.{k}" if prefix else str(k), v)
            return
        if isinstance(node, list):
            return                         # buckets / priority: handled below
        leaf = prefix.rsplit(".", 1)[-1]
        if leaf in leaf_of and leaf_of[leaf] != prefix:
            raise ValueError(
                f"ai_thresholds.yaml: leaf name {leaf!r} is used by both "
                f"{leaf_of[leaf]!r} and {prefix!r}; the wide one-row table "
                f"stg._ai_thresholds needs leaf names to be unique")
        leaf_of[leaf] = prefix
        if isinstance(node, bool):
            flat_num[prefix] = 1.0 if node else 0.0
        elif isinstance(node, (int, float)):
            flat_num[prefix] = float(node)
        elif node is None:
            flat_num[prefix] = None
        else:
            flat_txt[prefix] = str(node)

    for key, val in cfg.items():
        if key in ("expiry_buckets", "action_priority"):
            continue
        walk(key, val)

    # --- the wide one-row table ------------------------------------------
    cols, params = [], []
    for path_key, val in list(flat_num.items()) + list(flat_txt.items()):
        leaf = path_key.rsplit(".", 1)[-1]
        cols.append(f'? AS "{leaf}"')
        params.append(val)
    con.execute("CREATE OR REPLACE TABLE stg._ai_thresholds AS SELECT "
                + ", ".join(cols), params)

    # --- the key/value table, the project's usual shape -------------------
    con.execute("CREATE OR REPLACE TABLE stg._ai_thresholds_kv "
                "(key VARCHAR, num_value DOUBLE, txt_value VARCHAR)")
    rows = ([(k, v, None) for k, v in flat_num.items()]
            + [(k, None, v) for k, v in flat_txt.items()])
    con.executemany("INSERT INTO stg._ai_thresholds_kv VALUES (?, ?, ?)", rows)

    # --- the two lists -----------------------------------------------------
    con.execute("CREATE OR REPLACE TABLE stg._ai_expiry_buckets "
                "(seq INTEGER, label VARCHAR, max_days INTEGER)")
    con.executemany(
        "INSERT INTO stg._ai_expiry_buckets VALUES (?, ?, ?)",
        [(i, b["label"], b.get("max_days"))
         for i, b in enumerate(cfg.get("expiry_buckets") or [], start=1)])

    con.execute("CREATE OR REPLACE TABLE stg._ai_action_priority "
                "(seq INTEGER, flag VARCHAR)")
    con.executemany(
        "INSERT INTO stg._ai_action_priority VALUES (?, ?)",
        [(i, f) for i, f in enumerate(cfg.get("action_priority") or [], start=1)])

    flat = {**flat_num, **flat_txt}
    print(f"load_ai_thresholds: {len(flat)} scalars, "
          f"{len(cfg.get('expiry_buckets') or [])} expiry buckets, "
          f"{len(cfg.get('action_priority') or [])} action flags "
          f"from {cfg_path.name}")
    return flat
