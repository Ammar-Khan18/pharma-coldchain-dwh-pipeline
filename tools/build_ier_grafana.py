#!/usr/bin/env python3
"""
Generate the Phase-2 (IER) Grafana dashboards into bi/grafana/dashboards/.

Run:  ~/ida-project/.venv/bin/python tools/build_ier_grafana.py
Then: bash bi/grafana/import_dashboards.sh      (imports every *.json, both phases)

WHY A GENERATOR
The five dashboards share one panel shape, one datasource and one filter
convention. Writing 1,500 lines of JSON by hand invites exactly the Milestone-2
problem - a panel that silently reads the wrong table - so the SQL is written
once here, next to the comment that explains it.

HOW THE TWO PHASES ARE KEPT APART IN SHARED TABLES
  meta.query_log / meta.storage_snapshot carry a `mart` column
      (sql/postgres/11_query_storage_ier.sql)      -> filter mart = 'ier'
  meta.generation_log carries one too
      (sql/postgres/08_generation_log_ier.sql)     -> filter mart = 'ier'
  meta.batch_log / meta.dq_log do NOT have one, so they are filtered on the
      etl_batch_id prefix: every Phase-2 run id starts with 'ie'
      (ier_ ingest, iet_ transform, ieq_ query, iestor_ storage) and no
      Phase-1 or manual id does (sdi_, sdt_, sdq_, sstor_, manual_).
The Phase-1 dashboards were given the mirror-image filter at the same time, so
neither phase's panels can be polluted by the other's runs.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(os.path.dirname(HERE), "bi", "grafana", "dashboards")

DS = {"type": "grafana-postgresql-datasource", "uid": "ida_postgres"}
IE = "etl_batch_id LIKE 'ie%'"      # every Phase-2 run id starts with 'ie'


def panel(pid, ptype, title, desc, sql, x, y, w, h, unit="short", opts=None):
    return {
        "id": pid, "type": ptype, "title": title, "description": desc,
        "datasource": DS,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "targets": [{"refId": "A", "datasource": DS, "format": "table",
                     "rawQuery": True, "editorMode": "code", "rawSql": sql}],
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": opts or {"showHeader": True, "cellHeight": "sm"},
    }


BAR = {"orientation": "auto", "showValue": "auto", "stacking": "none",
       "groupWidth": 0.7, "barWidth": 0.9,
       "legend": {"displayMode": "list", "placement": "bottom"},
       "tooltip": {"mode": "single"}}
TS = {"legend": {"displayMode": "list", "placement": "bottom"},
      "tooltip": {"mode": "single"}}
STAT = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
        "textMode": "auto", "colorMode": "value", "graphMode": "none"}


def dashboard(uid, title, tags, panels, refresh="30s", frm="now-30d"):
    return {"uid": uid, "title": title, "tags": tags, "timezone": "browser",
            "schemaVersion": 39, "version": 1, "refresh": refresh,
            "editable": True, "time": {"from": frm, "to": "now"},
            "templating": {"list": []}, "annotations": {"list": []},
            "panels": panels}


# =====================================================================
# 1. IER — Batch Ingestion
# =====================================================================
ingestion = dashboard(
    "ier-batch-ingestion", "IER \u2014 Batch Ingestion", ["ier", "phase2", "ingestion"],
    [
        panel(1, "barchart", "Rows loaded per source file (latest load)",
              "02 / 03 / 04: rows that reached the ODS on the most recent load of each file.",
              "SELECT source_file, rows_loaded\n"
              "FROM (SELECT source_file, rows_loaded,\n"
              "             row_number() OVER (PARTITION BY source_file ORDER BY batch_log_id DESC) rn\n"
              f"      FROM meta.batch_log WHERE status='SUCCESS' AND {IE}) x\n"
              "WHERE rn=1 ORDER BY rows_loaded DESC;",
              0, 0, 12, 8, unit="short", opts=BAR),
        panel(2, "barchart", "Load duration per source file (latest load)",
              "COPY time per file. 04_warehouse_data is ~33 MB, so it dominates.",
              "SELECT source_file, duration_sec\n"
              "FROM (SELECT source_file, duration_sec,\n"
              "             row_number() OVER (PARTITION BY source_file ORDER BY batch_log_id DESC) rn\n"
              f"      FROM meta.batch_log WHERE status='SUCCESS' AND {IE}) x\n"
              "WHERE rn=1 ORDER BY duration_sec DESC;",
              12, 0, 12, 8, unit="s", opts=BAR),
        panel(3, "stat", "IER batch success rate",
              "Share of Phase-2 batch_log rows that succeeded.",
              "SELECT round(100.0*count(*) FILTER (WHERE status='SUCCESS')/nullif(count(*),0),1)"
              " AS success_rate_pct\n"
              f"FROM meta.batch_log WHERE {IE};",
              0, 8, 6, 6, unit="percent", opts=STAT),
        panel(4, "stat", "Rows in the IER ODS",
              "Rows in the three Phase-2 ODS tables. The ODS is append-only, so this is "
              "the sum of every successful IER load in meta.batch_log (bi_reader has no "
              "access to ods by design - see sql/postgres/00_bi_access.sql).",
              "SELECT coalesce(sum(rows_loaded), 0) AS ods_rows\n"
              f"FROM meta.batch_log WHERE status='SUCCESS' AND {IE}\n"
              "  AND target_table IN ('ods.manufacturing','ods.manufacturer_delivery','ods.warehouse');",
              6, 8, 6, 6, opts=STAT),
        panel(5, "table", "Generated refreshes (02 / 03 / 04)",
              "meta.generation_log, mart='ier': what the generator produced per period.",
              "SELECT created_at AS \"time\", period, source_file AS \"file\",\n"
              "       rows_generated AS \"rows\", bad_rows AS \"bad\", notes\n"
              "FROM meta.generation_log WHERE mart='ier'\n"
              "ORDER BY generation_log_id DESC LIMIT 20;",
              12, 8, 12, 6),
        panel(6, "table", "Last 15 IER pipeline runs",
              "meta.pipeline_run for phase P2_IER: ingest, transform, query and storage runs.",
              "SELECT started_at AS \"time\", dag_id, refresh_label AS \"refresh\", status,\n"
              "       round(EXTRACT(EPOCH FROM (finished_at - started_at))::numeric,1) AS \"sec\",\n"
              "       notes\n"
              "FROM meta.pipeline_run WHERE phase='P2_IER'\n"
              "ORDER BY started_at DESC LIMIT 15;",
              0, 14, 24, 9),
    ])

# =====================================================================
# 2. IER — Data Quality
# =====================================================================
quality = dashboard(
    "ier-data-quality", "IER \u2014 Data Quality", ["ier", "phase2", "quality"],
    [
        panel(1, "stat", "Rows rejected (window)",
              "REJECT rules B*/D*/W*: the row never entered the mart.",
              "SELECT COALESCE(sum(rows_failed) FILTER (WHERE rule_action='REJECT'),0) AS rejected\n"
              f"FROM meta.dq_log WHERE {IE} AND $__timeFilter(logged_at);",
              0, 0, 6, 5, opts=STAT),
        panel(2, "stat", "Rows warned (window)",
              "WARN rules: the row loaded, and the count was logged.",
              "SELECT COALESCE(sum(rows_failed) FILTER (WHERE rule_action='WARN'),0) AS warned\n"
              f"FROM meta.dq_log WHERE {IE} AND $__timeFilter(logged_at);",
              6, 0, 6, 5, opts=STAT),
        panel(3, "stat", "Rules evaluated (window)",
              "49 validation rules are defined across 02 / 03 / 04.",
              "SELECT count(DISTINCT rule_id) AS rules\n"
              f"FROM meta.dq_log WHERE {IE} AND $__timeFilter(logged_at);",
              12, 0, 6, 5, opts=STAT),
        panel(4, "stat", "Validation runs (window)",
              "Distinct Phase-2 transform runs that logged data quality.",
              "SELECT count(DISTINCT etl_batch_id) AS runs\n"
              f"FROM meta.dq_log WHERE {IE} AND $__timeFilter(logged_at);",
              18, 0, 6, 5, opts=STAT),
        panel(5, "table", "Per-rule checked / failed (latest IER run)",
              "Every rule reports a count on every run, pass or fail - so a rule that "
              "stopped firing is visible, not silent.",
              "SELECT rule_id AS \"rule\", rule_action AS \"action\",\n"
              "       sum(rows_checked) AS \"checked\", sum(rows_failed) AS \"failed\"\n"
              f"FROM meta.dq_log WHERE {IE}\n"
              f"  AND etl_batch_id=(SELECT etl_batch_id FROM meta.dq_log WHERE {IE}\n"
              "                    ORDER BY logged_at DESC LIMIT 1)\n"
              "GROUP BY rule_id, rule_action ORDER BY rule_id;",
              0, 5, 12, 11),
        panel(6, "table", "Rejected rows by source and rule",
              "Rows that failed a rule, per source file and rule, across all IER runs "
              "(meta.dq_log; the rejected rows themselves stay in ods.rejected_rows, "
              "which bi_reader cannot read by design). Empty means nothing was rejected.",
              "SELECT source_file AS \"source\", rule_id AS \"rule\", rule_action AS \"action\",\n"
              "       sum(rows_failed) AS \"rows\", max(logged_at) AS \"last seen\"\n"
              f"FROM meta.dq_log WHERE {IE} AND rows_failed > 0\n"
              "GROUP BY source_file, rule_id, rule_action ORDER BY sum(rows_failed) DESC;",
              12, 5, 12, 11),
    ])

# =====================================================================
# 3. IER — Query Performance
# =====================================================================
perf = dashboard(
    "ier-query-performance", "IER \u2014 Query Performance", ["ier", "phase2", "query"],
    [
        panel(1, "barchart", "Avg execution time per widget: base vs aggregate",
              "The four IER widgets, fact scan vs pre-aggregate. Both variants are "
              "verified to return identical rows before they are timed.",
              "SELECT widget,\n"
              "       round(avg(duration_ms) FILTER (WHERE query_name LIKE '%\\_base'),2) AS base_ms,\n"
              "       round(avg(duration_ms) FILTER (WHERE query_name LIKE '%\\_agg'),2)  AS agg_ms\n"
              "FROM meta.query_log\n"
              "WHERE mart='ier' AND status='SUCCESS'\n"
              "  AND (query_name LIKE '%\\_agg' OR query_name LIKE '%\\_base')\n"
              "  AND query_name NOT LIKE '%month\\_base'\n"
              "  AND $__timeFilter(executed_at)\n"
              "GROUP BY widget ORDER BY widget;",
              0, 0, 16, 9, unit="ms", opts=dict(BAR, xField="widget")),
        panel(2, "stat", "IER queries (window)",
              "Phase-2 executions logged in the window.",
              "SELECT count(*) AS queries\n"
              "FROM meta.query_log WHERE mart='ier' AND $__timeFilter(executed_at);",
              16, 0, 4, 4, opts=STAT),
        panel(3, "stat", "IER query error rate",
              "Share of Phase-2 executions that failed (the injected-failure test makes "
              "this non-zero on demand).",
              "SELECT round(100.0*count(*) FILTER (WHERE status='FAILED')/nullif(count(*),0),2)"
              " AS error_rate_pct\n"
              "FROM meta.query_log WHERE mart='ier' AND $__timeFilter(executed_at);",
              20, 0, 4, 4, unit="percent", opts=STAT),
        panel(4, "barchart", "Single-month on-hand: DuckDB table vs Parquet partition",
              "The SAME query over one month, against the indexed DuckDB fact and against "
              "that month's Parquet partition. Published whichever wins: on WSL/DrvFS the "
              "partition is SLOWER, and it is kept for selective access and footprint, "
              "not speed.",
              "SELECT CASE query_name\n"
              "         WHEN 'i1_on_hand_month_base' THEN 'DuckDB table (indexed)'\n"
              "         WHEN 'i1_on_hand_month_partitioned' THEN 'Parquet partition (storage/access, not faster)'\n"
              "       END AS access_path,\n"
              "       round(avg(duration_ms)::numeric,2) AS avg_ms, count(*) AS runs\n"
              "FROM meta.query_log\n"
              "WHERE mart='ier' AND status='SUCCESS'\n"
              "  AND query_name IN ('i1_on_hand_month_base','i1_on_hand_month_partitioned')\n"
              "GROUP BY query_name ORDER BY avg_ms;",
              16, 4, 8, 5, unit="ms", opts=dict(BAR, xField="access_path")),
        panel(5, "timeseries", "IER queries per hour",
              "Execution volume over time - the benchmark reps are visible as spikes.",
              "SELECT date_trunc('hour', executed_at) AS time, count(*) AS queries\n"
              "FROM meta.query_log WHERE mart='ier' AND $__timeFilter(executed_at)\n"
              "GROUP BY 1 ORDER BY 1;",
              0, 9, 12, 8, opts=TS),
        panel(6, "table", "Recent IER query errors",
              "The last 20 failed Phase-2 executions, with the engine's own message.",
              "SELECT executed_at AS \"time\", widget, query_name AS \"query\",\n"
              "       error_message AS \"error\"\n"
              "FROM meta.query_log WHERE mart='ier' AND status='FAILED'\n"
              "ORDER BY executed_at DESC LIMIT 20;",
              12, 9, 12, 8),
    ])

# =====================================================================
# 4. IER — Storage
# =====================================================================
storage = dashboard(
    "ier-storage", "IER \u2014 Storage", ["ier", "phase2", "storage"],
    [
        panel(1, "piechart", "Storage share (MB) by source domain",
              "Latest Phase-2 census: how the footprint splits between 02 manufacturing, "
              "03 delivery, 04 warehouse, the conformed dimensions and the query layer.",
              "SELECT source_domain, sum(size_mb) AS mb\n"
              "FROM meta.storage_snapshot\n"
              "WHERE mart='ier' AND size_mb IS NOT NULL\n"
              "  AND etl_batch_id=(SELECT etl_batch_id FROM meta.storage_snapshot\n"
              "                    WHERE mart='ier' ORDER BY snapshot_at DESC LIMIT 1)\n"
              "GROUP BY source_domain ORDER BY mb DESC;",
              0, 0, 8, 9, unit="decmbytes",
              opts={"legend": {"displayMode": "list", "placement": "right"},
                    "pieType": "donut", "reduceOptions":
                        {"calcs": ["lastNotNull"], "fields": "", "values": True}}),
        panel(2, "barchart", "Rows per layer",
              "ODS (raw TEXT) vs mart_ier (published) vs the DuckDB star vs the Parquet "
              "partition files - the same data, four times, each for a reason.",
              "SELECT layer, sum(row_count) AS rows\n"
              "FROM meta.storage_snapshot\n"
              "WHERE mart='ier' AND row_count IS NOT NULL\n"
              "  AND etl_batch_id=(SELECT etl_batch_id FROM meta.storage_snapshot\n"
              "                    WHERE mart='ier' ORDER BY snapshot_at DESC LIMIT 1)\n"
              "GROUP BY layer ORDER BY rows DESC;",
              8, 0, 8, 9, opts=dict(BAR, xField="layer")),
        panel(3, "stat", "mart_ier size (MB)",
              "The Postgres serving copy Power BI reads.",
              "SELECT sum(size_mb) AS mb\n"
              "FROM meta.storage_snapshot\n"
              "WHERE mart='ier' AND layer='mart'\n"
              "  AND etl_batch_id=(SELECT etl_batch_id FROM meta.storage_snapshot\n"
              "                    WHERE mart='ier' ORDER BY snapshot_at DESC LIMIT 1);",
              16, 0, 4, 5, unit="decmbytes", opts=STAT),
        panel(4, "stat", "Parquet partitions (MB)",
              "The partitioned FactInventorySnapshot export, measured - not estimated.",
              "SELECT sum(size_mb) AS mb\n"
              "FROM meta.storage_snapshot\n"
              "WHERE mart='ier' AND layer='parquet'\n"
              "  AND etl_batch_id=(SELECT etl_batch_id FROM meta.storage_snapshot\n"
              "                    WHERE mart='ier' ORDER BY snapshot_at DESC LIMIT 1);",
              20, 0, 4, 5, unit="decmbytes", opts=STAT),
        panel(5, "table", "Per-table rows & size (latest IER census)",
              "Every Phase-2 table in every layer.",
              "SELECT layer, source_domain AS domain, table_name, row_count AS rows,\n"
              "       size_mb AS \"size (MB)\"\n"
              "FROM meta.storage_snapshot\n"
              "WHERE mart='ier'\n"
              "  AND etl_batch_id=(SELECT etl_batch_id FROM meta.storage_snapshot\n"
              "                    WHERE mart='ier' ORDER BY snapshot_at DESC LIMIT 1)\n"
              "ORDER BY layer, table_name;",
              0, 9, 14, 11),
        panel(6, "table", "IER fact date coverage",
              "The span each fact covers, and how many year-months it spans. This is the "
              "panel that shows a monthly refresh actually extended the data.",
              "SELECT table_name, min_date AS \"min date\", max_date AS \"max date\",\n"
              "       distinct_year_months AS \"year-months\"\n"
              "FROM meta.storage_snapshot\n"
              "WHERE mart='ier' AND distinct_year_months IS NOT NULL\n"
              "  AND etl_batch_id=(SELECT etl_batch_id FROM meta.storage_snapshot\n"
              "                    WHERE mart='ier' ORDER BY snapshot_at DESC LIMIT 1)\n"
              "ORDER BY table_name;",
              14, 9, 10, 11),
    ])

# =====================================================================
# 5. IER — Inventory Operations (the business dashboard, read from mart_ier)
# =====================================================================
ops = dashboard(
    "ier-inventory-ops", "IER \u2014 Inventory Operations", ["ier", "phase2", "business"],
    [
        panel(1, "stat", "On-hand packs (latest snapshot)",
              "Pinned to the latest snapshot date. A stock balance must never be summed "
              "across dates, so the card reads one day only.",
              "SELECT on_hand_packs FROM mart_ier.v_ier_kpi_latest;",
              0, 0, 5, 5, opts=STAT),
        panel(2, "stat", "Value at cost (latest snapshot)",
              "On-hand packs x the batch's CostPerReleasedPackUSD.",
              "SELECT value_at_cost_usd FROM mart_ier.v_ier_kpi_latest;",
              5, 0, 5, 5, unit="currencyUSD", opts=STAT),
        panel(3, "stat", "Stocked-out pairs",
              "Warehouse x medicine pairs at zero on hand - visible only because the dense "
              "aggregate manufactures the rows the sparse fact does not have.",
              "SELECT stockout_pairs FROM mart_ier.v_ier_kpi_latest;",
              10, 0, 5, 5, opts=STAT),
        panel(4, "stat", "Value expiring within 90 days",
              "Write-off exposure: everything in the Expired / 0-30 / 31-60 / 61-90 buckets.",
              "SELECT value_le_90d FROM mart_ier.v_ier_kpi_latest;",
              15, 0, 5, 5, unit="currencyUSD", opts=STAT),
        panel(5, "stat", "Stockout rate",
              "Stocked-out pairs as a share of all tracked pairs on the latest day.",
              "SELECT stockout_pct FROM mart_ier.v_ier_kpi_latest;",
              20, 0, 4, 5, unit="percent", opts=STAT),
        panel(6, "timeseries", "Stockout days per day (all warehouses)",
              "Counts stockout DAYS, not balances - a count is fully additive, a balance "
              "is not.",
              "SELECT snapshot_date AS time, sum(stockout_day_count) AS stockout_pairs\n"
              "FROM mart_ier.v_ier_stock_status_day\n"
              "GROUP BY 1 ORDER BY 1;",
              0, 5, 12, 9, opts=TS),
        panel(7, "barchart", "Packs near expiry by bucket (latest snapshot)",
              "The 30 / 60 / 90-day write-off ladder, in the configured bucket order.",
              "SELECT expiry_bucket, sum(packs) AS packs,\n"
              "       round(sum(value_at_cost_usd),2) AS value_usd\n"
              "FROM mart_ier.v_ier_near_expiry\n"
              "WHERE snapshot_date = (SELECT max(snapshot_date) FROM mart_ier.v_ier_near_expiry)\n"
              "GROUP BY expiry_bucket, bucket_sort ORDER BY bucket_sort;",
              12, 5, 12, 9, opts=dict(BAR, xField="expiry_bucket")),
        panel(8, "table", "Warehouse health (latest snapshot)",
              "Utilisation against each warehouse's own capacity, with its stockout, "
              "at-risk and overstock medicine counts.",
              "SELECT warehouse_name AS \"warehouse\", warehouse_city AS \"city\",\n"
              "       on_hand_packs AS \"on hand\", capacity_packs AS \"capacity\",\n"
              "       utilisation_pct AS \"util %\", stockout_medicines AS \"stockout\",\n"
              "       at_risk_medicines AS \"at risk\", overstock_medicines AS \"overstock\"\n"
              "FROM mart_ier.v_ier_warehouse_health\n"
              "ORDER BY utilisation_pct DESC NULLS LAST;",
              0, 14, 12, 9),
        panel(9, "table", "FEFO: what the WMS says vs what we measure",
              "Two compliance percentages with two denominators (decision D7). The source "
              "flag is set on every lot-day, including the ~70% where FEFO cannot be "
              "violated at all; ours counts only the days with a choice of lot.",
              "SELECT year, month, warehouse_name AS \"warehouse\",\n"
              "       src_compliance_pct AS \"source %\",\n"
              "       computed_compliance_pct AS \"computed %\",\n"
              "       compliance_gap_pct AS \"gap\",\n"
              "       applicable_lot_days AS \"applicable days\",\n"
              "       fefo_violation_packs AS \"packs out of order\"\n"
              "FROM mart_ier.v_ier_fefo_month\n"
              "ORDER BY year DESC, month DESC, warehouse_name LIMIT 30;",
              12, 14, 12, 9),
    ])


DASHBOARDS = {
    "ier_batch_ingestion.json": ingestion,
    "ier_data_quality.json": quality,
    "ier_query_performance.json": perf,
    "ier_storage.json": storage,
    "ier_inventory_ops.json": ops,
}

if __name__ == "__main__":
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, model in DASHBOARDS.items():
        path = os.path.join(OUT_DIR, name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(model, indent=2, ensure_ascii=False) + "\n")
        print("wrote %s  (%d panels)" % (path, len(model["panels"])))
