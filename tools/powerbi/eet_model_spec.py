"""EET Power BI model spec: the import tables (mart_eet views), their columns,
one relationship and the measures. Same method as ier_model_spec.py: the model
is built over the Power BI Modeling MCP from these lists, then
build_eet_report.py writes the pages.

All tables read Postgres through the PgServer parameter ("localhost:5432").
Views are defined in sql/postgres/14_bi_views_eet.sql and re-created on every
eet_transform publish."""

SCHEMA = "mart_eet"

K = "v_eet_kpi_latest"          # one row: headline numbers
Z = "v_eet_excursion_zone"      # zone x day x hour (agg_excursion_heatmap_zone)
V = "v_eet_excursion_vehicle"   # shipment x day x hour (agg_excursion_heatmap_vehicle)
E = "v_eet_excursion_episode"   # one row per excursion episode
C = "v_eet_carrier_line"        # one row per shipment line (carrier OTIF / freight)
LT = "v_eet_lot_trace"          # one row per monitored lot: cold-chain verdict
J = "v_eet_batch_journey"       # one row per batch event (release .. excursion)
RS = "v_eet_refresh_status"     # last successful eet_transform

S, I, D, T = "String", "Int64", "Double", "DateTime"
COLUMNS = {
    K: [("readings_as_of", T), ("reading_rows", I), ("excursion_episodes", I),
        ("minutes_out_of_range_total", D), ("otif_pct", D), ("stream_avg_latency_sec", D),
        ("stream_events_total", D)],
    Z: [("DateKey", I), ("HourOfDay", I), ("ZoneKey", I), ("ZoneNaturalKey", S), ("WarehouseID", S),
        ("ZoneType", S), ("readings", D), ("readings_out_of_range", D), ("minutes_out_of_range", D),
        ("degree_minutes", D), ("peak_deviation_c", D), ("avg_temp_c", D), ("FullDate", T),
        ("warehouse_name", S), ("hour_label", S), ("zone_label", S), ("month_start", T)],
    V: [("DateKey", I), ("HourOfDay", I), ("VehicleKey", I), ("ShipmentID", S), ("CarrierID", S),
        ("TransportMode", S), ("readings", D), ("readings_out_of_range", D), ("minutes_out_of_range", D),
        ("degree_minutes", D), ("peak_deviation_c", D), ("avg_temp_c", D), ("FullDate", T),
        ("carrier_name", S), ("hour_label", S), ("month_start", T)],
    E: [("excursion_key", I), ("episode_start", T), ("start_date", T), ("start_hour", I),
        ("duration_minutes", D), ("peak_deviation_c", D), ("degree_minutes", D), ("severity", S),
        ("alerted_flag", S), ("breach_kind", S), ("location_type", S), ("location", S),
        ("warehouse_name", S), ("carrier_name", S), ("device_id", S), ("medicine_name", S),
        ("production_batch_id", S)],
    C: [("shipment_id", S), ("line_number", I), ("carrier_name", S), ("warehouse_name", S),
        ("dispatch_date", T), ("month_start", T), ("shipped_packs", I), ("freight_cost_usd", D),
        ("distance_miles", I), ("on_time", I), ("in_full", I), ("otif", I), ("delay_days", I)],
    LT: [("LotKey", I), ("WarehouseLotID", S), ("avg_mkt_c", D), ("total_minutes_out", D),
         ("excursion_count", I), ("critical_episodes", D), ("status", S), ("MedicineID", S),
         ("medicine_name", S), ("ProductionBatchID", S), ("ExpiryDate", T)],
    J: [("production_batch_id", S), ("medicine_id", S), ("medicine_name", S), ("stage_order", I),
        ("stage", S), ("event_ts", T), ("event_date", T), ("event_month", T), ("location", S), ("reference", S),
        ("carrier", S), ("quantity_packs", I), ("severity", S), ("detail", S)],
    RS: [("etl_batch_id", S), ("refresh_label", S), ("started_at", T), ("finished_at", T), ("status", S)],
}
VIEWS = list(COLUMNS)

# the batch slicer (lot table) filters the journey table
RELATIONSHIPS = [(J, "production_batch_id", LT, "ProductionBatchID")]   # many -> one


def m_query(view):
    return ('let\n'
            '    Source = PostgreSQL.Database(PgServer, "ida_staging"),\n'
            f'    View = Source{{[Schema="{SCHEMA}",Item="{view}"]}}[Data]\n'
            'in\n'
            '    View')


USD = "\\$#,0"
USD2 = "\\$#,0.00"
# (table, name, expression, formatString, displayFolder)
MEASURES = [
    # ---- headline (single-row view) ---------------------------------------
    (K, "Readings As Of", f'"Readings to " & FORMAT(MAX({K}[readings_as_of]), "d mmm yyyy")', None, "Cards"),
    (K, "KPI Reading Rows", f"SUM({K}[reading_rows])", "#,0", "Cards"),
    (K, "KPI Stream Events", f"SUM({K}[stream_events_total])", "#,0", "Cards"),
    (K, "KPI Stream Latency", f"SUM({K}[stream_avg_latency_sec])", "0.0", "Cards"),
    (RS, "Last Refresh", f'"Refreshed " & FORMAT(MAX({RS}[finished_at]), "d mmm hh:nn")', None, "Cards"),
    # ---- page 1: storage zones --------------------------------------------
    (Z, "Zone Minutes Out", f"SUM({Z}[minutes_out_of_range])", "#,0", "Zones"),
    (Z, "Zone Readings", f"SUM({Z}[readings])", "#,0", "Zones"),
    (Z, "Zone Readings Out", f"SUM({Z}[readings_out_of_range])", "#,0", "Zones"),
    (Z, "Zone Breach Rate %", f"DIVIDE([Zone Readings Out], [Zone Readings]) * 100", "0.00", "Zones"),
    (Z, "Zone Degree Minutes", f"SUM({Z}[degree_minutes])", "#,0", "Zones"),
    (Z, "Zone Peak Deviation", f"MAX({Z}[peak_deviation_c])", "0.00", "Zones"),
    (Z, "Zones Breached",
     f"COUNTROWS(FILTER(VALUES({Z}[zone_label]), [Zone Readings Out] > 0))", "#,0", "Zones"),
    (Z, "Rows Loaded P1", f'FORMAT(COUNTROWS({Z}), "#,0") & " zone-hours"', None, "Cards"),
    # ---- page 2: in transit ------------------------------------------------
    (V, "Transit Minutes Out", f"SUM({V}[minutes_out_of_range])", "#,0", "Transit"),
    (V, "Transit Readings", f"SUM({V}[readings])", "#,0", "Transit"),
    (V, "Transit Readings Out", f"SUM({V}[readings_out_of_range])", "#,0", "Transit"),
    (V, "Transit Breach Rate %", f"DIVIDE([Transit Readings Out], [Transit Readings]) * 100", "0.00", "Transit"),
    (V, "Shipments Monitored", f"DISTINCTCOUNT({V}[ShipmentID])", "#,0", "Transit"),
    (V, "Shipments Breached",
     f"COUNTROWS(FILTER(VALUES({V}[ShipmentID]), [Transit Readings Out] > 0))", "#,0", "Transit"),
    (V, "Rows Loaded P2", f'FORMAT(COUNTROWS({V}), "#,0") & " shipment-hours"', None, "Cards"),
    # ---- episodes (used on pages 1 and 4) ---------------------------------
    (E, "Episodes", f"COUNTROWS({E})", "#,0", "Episodes"),
    (E, "Critical Episodes", f'CALCULATE(COUNTROWS({E}), {E}[severity] = "Critical") + 0', "#,0", "Episodes"),
    (E, "Alerted Episodes", f'CALCULATE(COUNTROWS({E}), {E}[alerted_flag] = "Y")', "#,0", "Episodes"),
    (E, "Episode Minutes", f"SUM({E}[duration_minutes])", "#,0", "Episodes"),
    # ---- page 3: carriers --------------------------------------------------
    (C, "Shipment Lines", f"COUNTROWS({C})", "#,0", "Carriers"),
    (C, "OTIF %", f"DIVIDE(SUM({C}[otif]), COUNTROWS({C})) * 100", "0.0", "Carriers"),
    (C, "On Time %", f"DIVIDE(SUM({C}[on_time]), COUNTROWS({C})) * 100", "0.0", "Carriers"),
    (C, "In Full %", f"DIVIDE(SUM({C}[in_full]), COUNTROWS({C})) * 100", "0.0", "Carriers"),
    (C, "Freight Cost", f"SUM({C}[freight_cost_usd])", USD, "Carriers"),
    (C, "Freight Per Pack", f"DIVIDE(SUM({C}[freight_cost_usd]), SUM({C}[shipped_packs]))", "\\$#,0.000", "Carriers"),
    (C, "Freight Per Mile", f"DIVIDE(SUM({C}[freight_cost_usd]), SUM({C}[distance_miles]))", USD2, "Carriers"),
    (C, "Rows Loaded P3", f'FORMAT(COUNTROWS({C}), "#,0") & " shipment lines"', None, "Cards"),
    # ---- page 4: traceability ---------------------------------------------
    (LT, "Lots Monitored", f"COUNTROWS({LT})", "#,0", "Lots"),
    (LT, "Quarantine Lots", f'CALCULATE(COUNTROWS({LT}), {LT}[status] = "Quarantine candidate") + 0', "#,0", "Lots"),
    (LT, "At Risk Lots", f'CALCULATE(COUNTROWS({LT}), {LT}[status] = "At risk") + 0', "#,0", "Lots"),
    (LT, "Lot Excursions", f"SUM({LT}[excursion_count]) + 0", "#,0", "Lots"),
    (LT, "Lot Minutes Out", f"SUM({LT}[total_minutes_out])", "#,0", "Lots"),
    (J, "Journey Events", f"COUNTROWS({J})", "#,0", "Lots"),
    (J, "Journey Packs", f"SUM({J}[quantity_packs])", "#,0", "Lots"),
    (J, "Rows Loaded P4", f'FORMAT(COUNTROWS({LT}), "#,0") & " lots · " & FORMAT(COUNTROWS({J}), "#,0") & " events"', None, "Cards"),
]
HOVER = [
    (Z, "Hover Zone Minutes", f'FORMAT([Zone Degree Minutes], "#,0") & " degree-minutes outside range"'),
    (Z, "Hover Zone Out", f'FORMAT([Zone Breach Rate %], "0.00") & "% of " & FORMAT([Zone Readings], "#,0") & " readings"'),
    (Z, "Hover Zones Breached", f'"of " & FORMAT(DISTINCTCOUNT({Z}[zone_label]), "#,0") & " zones had a reading out of range"'),
    (Z, "Hover Zone Peak", '"largest distance from the allowed range"'),
    (V, "Hover Transit Minutes", f'FORMAT(SUM({V}[degree_minutes]), "#,0") & " degree-minutes outside range"'),
    (V, "Hover Transit Out", f'FORMAT([Transit Breach Rate %], "0.00") & "% of " & FORMAT([Transit Readings], "#,0") & " readings"'),
    (V, "Hover Shipments", f'FORMAT([Shipments Breached], "#,0") & " had at least one reading out of range"'),
    (V, "Hover Transit Peak", f'"peak " & FORMAT(MAX({V}[peak_deviation_c]), "0.00") & " C outside range"'),
    (C, "Hover OTIF", f'FORMAT(SUM({C}[otif]), "#,0") & " of " & FORMAT([Shipment Lines], "#,0") & " lines on time and in full"'),
    (C, "Hover On Time", f'"in full: " & FORMAT([In Full %], "0.0") & "%"'),
    (C, "Hover Per Pack", f'FORMAT([Freight Cost], "$#,0") & " freight in total"'),
    (C, "Hover Per Mile", f'FORMAT(SUM({C}[distance_miles]), "#,0") & " miles driven"'),
    (LT, "Hover Lots", '"lots with sensor history in a storage zone"'),
    (LT, "Hover Quarantine", '"a Critical episode, or more than 120 minutes out of range"'),
    (LT, "Hover At Risk", '"any excursion, or more than 15 minutes out of range"'),
    (LT, "Hover Lot Excursions", f'FORMAT([Lot Minutes Out], "#,0") & " minutes out of range on these lots"'),
]
MEASURES += [(t, n, e, None, "Hover text") for t, n, e in HOVER]

COLUMN_FORMATS = {
    Z: {"minutes_out_of_range": "#,0", "readings": "#,0", "avg_temp_c": "0.00", "month_start": "mmm yyyy"},
    E: {"duration_minutes": "#,0", "peak_deviation_c": "0.00", "degree_minutes": "#,0"},
    C: {"freight_cost_usd": USD2, "shipped_packs": "#,0"},
    LT: {"avg_mkt_c": "0.00", "total_minutes_out": "#,0", "critical_episodes": "0"},
    V: {"minutes_out_of_range": "#,0", "readings": "#,0", "avg_temp_c": "0.00", "month_start": "mmm yyyy"},
    J: {"quantity_packs": "#,0", "event_ts": "yyyy-mm-dd hh:nn", "event_month": "mmm yyyy"},
}

# sort orders: hour labels by hour, journey stage by stage order
SORT_BY = [(Z, "hour_label", "HourOfDay"), (V, "hour_label", "HourOfDay")]


def table_definitions():
    """Payload for table_operations Create (one entry per view)."""
    out = []
    for v, cols in COLUMNS.items():
        fm = COLUMN_FORMATS.get(v, {})
        out.append({"name": v, "mode": "Import", "mExpression": m_query(v), "columns": [
            dict({"name": c, "sourceColumn": c, "dataType": t, "summarizeBy": "None"},
                 **({"formatString": fm[c]} if c in fm else {}))
            for c, t in cols]})
    return out


def measure_definitions():
    return [dict({"tableName": t, "name": n, "expression": e, "displayFolder": d},
                 **({"formatString": f} if f else {})) for t, n, e, f, d in MEASURES]


if __name__ == "__main__":
    import json, sys
    what = sys.argv[1] if len(sys.argv) > 1 else "tables"
    print(json.dumps(table_definitions() if what == "tables" else measure_definitions()))
