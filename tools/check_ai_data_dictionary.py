"""
check_ai_data_dictionary.py  -  Milestone 5: does docs/ai_data_dictionary.md
still describe what is really in Postgres?

    python tools/check_ai_data_dictionary.py                # compare with live mart_ai + meta
    python tools/check_ai_data_dictionary.py --types        # also print each column's live type
    python tools/check_ai_data_dictionary.py --parse-only   # no database: just parse the document

What it reads from the document: every `###` heading whose first backticked
token is `schema.table` (for example ### 3.1 `mart_ai.FactInventoryPosition360`)
opens a table section, and every table row below it whose FIRST cell holds
backticked column names documents those columns. A `##` heading closes the
section, so the index, the conventions and the view list are ignored.

What it checks, against information_schema.columns:
  ERROR    a column in the document that is not in the database
  ERROR    a column in the database that the document does not describe
  ERROR    a documented table that does not exist
  WARNING  the documented order differs from the database's column order
  WARNING  a mart_ai table or view that no section and no known list covers

Exit code 1 if there is any ERROR, 0 otherwise. Warnings never fail it.

Two tables are checked one way only (every documented column must exist, extra
live columns are fine) because their columns are driven by data, not by SQL:
mart_ai.thresholds_in_force has one column per leaf of config/ai_thresholds.yaml.

Connection settings come from the environment only, like scripts/ai_census.py:
IDA_PG_PASSWORD (required), and optionally IDA_PG_HOST / IDA_PG_PORT /
IDA_PG_USER / IDA_PG_DB.
"""
import os
import re
import sys
from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "docs" / "ai_data_dictionary.md"

# Documented in section 4.4 as a group (columns identical to the source mart).
DIM_COPIES = {"DimDate", "DimMedicine", "DimLocation", "DimPharmacy",
              "DimHospital", "DimWarehouse", "DimBatch", "DimPlant",
              "DimCarrier", "DimSeverity", "DimVehicle"}
# Documented in section 7 as a group (only what each view adds).
VIEW_PREFIX = "v_ai_"
# Checked documented-subset-of-live only.
ONE_WAY = {"mart_ai.thresholds_in_force"}

_HEAD = re.compile(r"^###\s+.*?`([a-z_]+\.[A-Za-z0-9_]+)`")
_ROW = re.compile(r"^\|\s*(`[^|]+?)\s*\|")
_TOKEN = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)`")


def parse(doc_text: str) -> dict:
    """{ 'schema.table': [columns in document order] }"""
    sections: dict[str, list[str]] = {}
    current = None
    for line in doc_text.splitlines():
        if line.startswith("## "):
            current = None
            continue
        m = _HEAD.match(line)
        if m:
            current = m.group(1)
            sections.setdefault(current, [])
            continue
        if line.startswith("### "):
            current = None
            continue
        if current is None:
            continue
        r = _ROW.match(line)
        if r:
            sections[current].extend(_TOKEN.findall(r.group(1)))
    return sections


def live_columns(cur, schema: str) -> dict:
    """{ 'schema.table': [(column, type), ...] } for tables and views."""
    cur.execute(
        "SELECT table_name, column_name, data_type, character_maximum_length, "
        "       numeric_precision, numeric_scale "
        "  FROM information_schema.columns WHERE table_schema = %s "
        " ORDER BY table_name, ordinal_position", (schema,))
    out: dict[str, list] = {}
    for t, c, dt, ln, pr, sc in cur.fetchall():
        if dt == "character varying" and ln:
            dt = f"varchar({ln})"
        elif dt == "numeric" and pr:
            dt = f"numeric({pr},{sc})"
        out.setdefault(f"{schema}.{t}", []).append((c, dt))
    return out


def main(argv) -> int:
    parse_only = "--parse-only" in argv
    show_types = "--types" in argv
    sections = parse(DOC.read_text(encoding="utf-8"))

    errors, warnings = 0, 0
    dup_msgs = []
    for t, cols in sections.items():
        dups = sorted({c for c in cols if cols.count(c) > 1})
        if dups:
            dup_msgs.append(f"  ERROR  {t}: documented twice: {', '.join(dups)}")
    for m in dup_msgs:
        print(m)
    errors += len(dup_msgs)

    if parse_only:
        print(f"{DOC.name}: {len(sections)} table section(s)")
        for t, cols in sections.items():
            print(f"  {t:<46} {len(cols):>4} column(s)")
        return 1 if errors else 0

    import psycopg2
    conn = psycopg2.connect(
        host=os.environ.get("IDA_PG_HOST", "127.0.0.1"),
        port=int(os.environ.get("IDA_PG_PORT", "5432")),
        dbname=os.environ.get("IDA_PG_DB", "ida_staging"),
        user=os.environ.get("IDA_PG_USER", "ida_user"),
        password=os.environ["IDA_PG_PASSWORD"])
    try:
        with conn.cursor() as cur:
            live = {}
            for schema in sorted({t.split(".")[0] for t in sections} | {"mart_ai"}):
                live.update(live_columns(cur, schema))
    finally:
        conn.close()

    for t, doc_cols in sections.items():
        if t not in live:
            print(f"  ERROR  {t}: documented but not in the database")
            errors += 1
            continue
        live_cols = [c for c, _ in live[t]]
        missing_live = [c for c in doc_cols if c not in live_cols]
        undocumented = [c for c in live_cols if c not in doc_cols]
        if missing_live:
            print(f"  ERROR  {t}: documented but not in the table: "
                  f"{', '.join(missing_live)}")
            errors += 1
        if undocumented and t not in ONE_WAY:
            print(f"  ERROR  {t}: in the table but not documented: "
                  f"{', '.join(undocumented)}")
            errors += 1
        common_doc = [c for c in doc_cols if c in live_cols]
        common_live = [c for c in live_cols if c in doc_cols]
        if common_doc != common_live:
            print(f"  WARN   {t}: documented order differs from the table's")
            warnings += 1
        if show_types:
            for c, dt in live[t]:
                print(f"           {t}.{c:<36} {dt}")

    known = set(sections)
    for t in sorted(live):
        schema, name = t.split(".", 1)
        if (schema != "mart_ai" or t in known or name in DIM_COPIES
                or name.startswith(VIEW_PREFIX)):
            continue
        print(f"  WARN   {t}: in mart_ai but not described in the dictionary")
        warnings += 1

    print(f"checked {len(sections)} table(s): {errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
