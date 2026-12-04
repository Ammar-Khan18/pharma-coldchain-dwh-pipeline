"""IER Power BI model spec: the 7 import tables (mart_ier views) and the measures.
Measures follow Milestone.3.IER.PowerBI.Build.Guide.md section 4, plus the card /
footer measures the pages need (as-of date, rows loaded, hover text)."""

VIEWS = ["v_ier_kpi_latest", "v_ier_stock_status_day", "v_ier_warehouse_health",
         "v_ier_near_expiry", "v_ier_fefo_month", "v_ier_supply_month", "v_ier_refresh_status"]


def m_query(view):
    return ('let\n'
            '    Source = PostgreSQL.Database(PgServer, "ida_staging"),\n'
            f'    View = Source{{[Schema="mart_ier",Item="{view}"]}}[Data]\n'
            'in\n'
            '    View')


K = "v_ier_kpi_latest"
SD = "v_ier_stock_status_day"
NE = "v_ier_near_expiry"
FM = "v_ier_fefo_month"
SM = "v_ier_supply_month"
RS = "v_ier_refresh_status"
WH = "v_ier_warehouse_health"

# (table, name, expression, formatString, displayFolder)
MEASURES = [
    # ---- page 1: stock health (KPI cards read the single-row view) --------
    (K, "KPI On Hand Packs", f"SUM({K}[on_hand_packs])", "#,0", "Cards"),
    (K, "KPI Value At Cost", f"SUM({K}[value_at_cost_usd])", "\\$#,0", "Cards"),
    (K, "KPI Stockout Pairs", f"SUM({K}[stockout_pairs])", "#,0", "Cards"),
    (K, "KPI At Risk Pairs", f"SUM({K}[at_risk_pairs])", "#,0", "Cards"),
    (K, "KPI Overstock Pairs", f"SUM({K}[overstock_pairs])", "#,0", "Cards"),
    (K, "KPI Value Le 90d", f"SUM({K}[value_le_90d])", "\\$#,0", "Cards"),
    (K, "KPI On Hand Delta", f"SUM({K}[on_hand_packs_delta])", "+#,0;-#,0;0", "Cards"),
    (K, "Snapshot As Of",
     f'"As of " & FORMAT(MAX({K}[snapshot_date]), "d mmm yyyy")', None, "Cards"),
    (SD, "On Hand Packs (latest)",
     f"VAR d = MAX({SD}[snapshot_date]) RETURN CALCULATE(SUM({SD}[on_hand_packs]), {SD}[snapshot_date] = d)",
     "#,0", "Stock"),
    (SD, "Value At Cost (latest)",
     f"VAR d = MAX({SD}[snapshot_date]) RETURN CALCULATE(SUM({SD}[value_at_cost_usd]), {SD}[snapshot_date] = d)",
     "\\$#,0", "Stock"),
    (SD, "Stockout Days", f"SUM({SD}[stockout_day_count])", "#,0", "Stock"),
    (SD, "Stockout Rate %", f"DIVIDE([Stockout Days], COUNTROWS({SD})) * 100", "0.00", "Stock"),
    (SD, "Days Of Cover",
     f"VAR d = MAX({SD}[snapshot_date]) "
     f"VAR onHand = CALCULATE(SUM({SD}[on_hand_packs]), {SD}[snapshot_date] = d) "
     f"VAR dep = CALCULATE(SUM({SD}[avg_daily_depletion_30]), {SD}[snapshot_date] = d) "
     "RETURN DIVIDE(onHand, dep)", "#,0.0", "Stock"),
    (SD, "Pairs (latest)",
     f"VAR d = CALCULATE(MAX({SD}[snapshot_date]), ALL({SD})) RETURN CALCULATE(COUNTROWS({SD}), {SD}[snapshot_date] = d)",
     "#,0", "Stock"),
    (SD, "Rows Loaded P1",
     f'FORMAT(COUNTROWS({SD}), "#,0") & " stock-day rows"', None, "Cards"),
    # ---- page 2: expiry ------------------------------------------------
    (NE, "Value At Risk 90d",
     f"VAR d = CALCULATE(MAX({NE}[snapshot_date]), ALL({NE})) RETURN CALCULATE(SUM({NE}[value_at_risk_90d_usd]), {NE}[snapshot_date] = d)",
     "\\$#,0", "Expiry"),
    (NE, "Packs (latest)",
     f"VAR d = CALCULATE(MAX({NE}[snapshot_date]), ALL({NE})) RETURN CALCULATE(SUM({NE}[packs]), {NE}[snapshot_date] = d)",
     "#,0", "Expiry"),
    (NE, "Value (latest)",
     f"VAR d = CALCULATE(MAX({NE}[snapshot_date]), ALL({NE})) RETURN CALCULATE(SUM({NE}[value_at_cost_usd]), {NE}[snapshot_date] = d)",
     "\\$#,0", "Expiry"),
    (NE, "Packs Near Expiry",
     f"VAR d = CALCULATE(MAX({NE}[snapshot_date]), ALL({NE})) RETURN CALCULATE(SUM({NE}[packs]), {NE}[snapshot_date] = d, "
     f"{NE}[bucket_sort] <= 4)", "#,0", "Expiry"),
    (NE, "Lots Near Expiry",
     f"VAR d = CALCULATE(MAX({NE}[snapshot_date]), ALL({NE})) RETURN CALCULATE(SUM({NE}[lot_count]), {NE}[snapshot_date] = d, "
     f"{NE}[bucket_sort] <= 4)", "#,0", "Expiry"),
    (NE, "Rows Loaded P2",
     f'FORMAT(COUNTROWS({NE}), "#,0") & " expiry rows"', None, "Cards"),
    # ---- page 3: FEFO ----------------------------------------------------
    (FM, "FEFO Compliance % (source)",
     f"DIVIDE(SUM({FM}[src_compliant_lot_days]), SUM({FM}[src_total_lot_days])) * 100", "0.00", "FEFO"),
    (FM, "FEFO Compliance % (computed)",
     f"DIVIDE(SUM({FM}[applicable_lot_days]) - SUM({FM}[computed_violation_days]), "
     f"SUM({FM}[applicable_lot_days])) * 100", "0.00", "FEFO"),
    (FM, "FEFO Gap pp", "[FEFO Compliance % (source)] - [FEFO Compliance % (computed)]", "0.00", "FEFO"),
    (FM, "Applicable Share %",
     f"DIVIDE(SUM({FM}[applicable_lot_days]), SUM({FM}[src_total_lot_days])) * 100", "0.0", "FEFO"),
    (FM, "FEFO Violation Packs", f"SUM({FM}[fefo_violation_packs])", "#,0", "FEFO"),
    (FM, "Rows Loaded P3",
     f'FORMAT(SUM({FM}[src_total_lot_days]), "#,0") & " lot-days"', None, "Cards"),
    # ---- page 4: supply ------------------------------------------------
    (SM, "Released Packs", f"SUM({SM}[released_packs])", "#,0", "Supply"),
    (SM, "Shipped Packs", f"SUM({SM}[shipped_packs])", "#,0", "Supply"),
    (SM, "Batches Released", f"SUM({SM}[batches_released])", "#,0", "Supply"),
    (SM, "On Time %", f"DIVIDE(SUM({SM}[on_time_lines]), SUM({SM}[shipment_lines])) * 100", "0.0", "Supply"),
    (SM, "Avg Lead Time Days",
     f"DIVIDE(SUMX({SM}, {SM}[avg_lead_time_days] * {SM}[shipment_lines]), SUM({SM}[shipment_lines]))",
     "0.0", "Supply"),
    (SM, "Avg Delay Days",
     f"DIVIDE(SUMX({SM}, {SM}[avg_delay_days] * {SM}[shipment_lines]), SUM({SM}[shipment_lines]))",
     "0.0", "Supply"),
    (SM, "Shipment Lines", f"SUM({SM}[shipment_lines])", "#,0", "Supply"),
    (SM, "Rows Loaded P4",
     f'FORMAT(SUM({SM}[batches_released]), "#,0") & " batches · " & '
     f'FORMAT(SUM({SM}[shipment_lines]), "#,0") & " lines"', None, "Cards"),
    # ---- footer --------------------------------------------------------
    (RS, "Last Refresh",
     f'VAR t = CALCULATE(MAX({RS}[finished_at]), {RS}[dag_id] = "ier_transform", {RS}[status] = "SUCCESS") '
     f'RETURN "Refreshed " & FORMAT(t, "d mmm hh:nn")', None, "Cards"),
]

EXTRA = [
    (NE, "Value At Risk 90d (by day)", f"SUM({NE}[value_at_risk_90d_usd])", "\\$#,0", "Expiry"),
    (NE, "Lots (latest)",
     f"VAR d = CALCULATE(MAX({NE}[snapshot_date]), ALL({NE})) RETURN CALCULATE(SUM({NE}[lot_count]), {NE}[snapshot_date] = d)",
     "#,0", "Expiry"),
] + [
    # action list on page 2: blank for ">90 days", so those rows drop out of the table
    (NE, f"Action {n}",
     f"VAR d = CALCULATE(MAX({NE}[snapshot_date]), ALL({NE})) RETURN CALCULATE(SUM({NE}[{c}]), "
     f"{NE}[snapshot_date] = d, KEEPFILTERS({NE}[bucket_sort] <= 4))", fmt, "Expiry")
    for n, c, fmt in [("Lots", "lot_count", "#,0"), ("Packs", "packs", "#,0"),
                      ("Value", "value_at_cost_usd", "\\$#,0")]
] + [
    (FM, "Applicable Lot Days", f"SUM({FM}[applicable_lot_days])", "#,0", "FEFO"),
]
F = 'FORMAT('
HOVER = [
    (K, "Hover On Hand", f'FORMAT(SUM({K}[on_hand_packs_delta]), "+#,0;-#,0;0") & " packs vs previous day"'),
    (K, "Hover Value At Cost", f'FORMAT(SUM({K}[value_at_cost_usd_delta]), "+$#,0;-$#,0;$0") & " vs previous day"'),
    (K, "Hover Stockout", f'FORMAT(SUM({K}[stockout_pct]), "0.00") & "% of " & FORMAT(SUM({K}[tracked_pairs]), "#,0") & " pairs · " & FORMAT(SUM({K}[stockout_pairs_delta]), "+#,0;-#,0;0") & " vs prev day"'),
    (K, "Hover At Risk", f'FORMAT(SUM({K}[overstock_pairs]), "#,0") & " overstock · " & FORMAT(SUM({K}[healthy_pairs]), "#,0") & " healthy"'),
    (NE, "Hover Value At Risk", f'FORMAT(DIVIDE([Value At Risk 90d], [Value (latest)]), "0.00%") & " of stock value expires in 90 days"'),
    (NE, "Hover Packs Near Expiry", f'FORMAT(DIVIDE([Packs Near Expiry], [Packs (latest)]), "0.00%") & " of packs on hand"'),
    (NE, "Hover Lots Near Expiry", '"lots that need a sell / move / write-off decision"'),
    (NE, "Hover Total Value", f'FORMAT([Packs (latest)], "#,0") & " packs at batch cost"'),
    (FM, "Hover FEFO Source", f'FORMAT(SUM({FM}[src_total_lot_days]), "#,0") & " lot-days flagged by the WMS"'),
    (FM, "Hover FEFO Computed", f'FORMAT(SUM({FM}[computed_violation_days]), "#,0") & " violations in " & FORMAT([Applicable Lot Days], "#,0") & " lot-days"'),
    (FM, "Hover FEFO Gap", '"the WMS counts single-lot days as compliant"'),
    (FM, "Hover FEFO Applicable", '"only these lot-days can break FEFO"'),
    (SM, "Hover Batches", f'FORMAT([Released Packs], "#,0") & " packs released"'),
    (SM, "Hover Shipped", f'FORMAT([Shipment Lines], "#,0") & " lines"'),
    (SM, "Hover On Time", f'FORMAT(SUM({SM}[on_time_lines]), "#,0") & " of " & FORMAT([Shipment Lines], "#,0") & " lines on time"'),
    (SM, "Hover Lead Time", f'"average delay " & FORMAT([Avg Delay Days], "0.0") & " days"'),
]
MEASURES += [(t, n, e, f, d) for t, n, e, f, d in EXTRA]
MEASURES += [(t, n, e, None, "Hover text") for t, n, e in HOVER]


# number formats for import columns (table visuals show these)
USD = "\\$#,0"
COLUMN_FORMATS = {
    WH: {"on_hand_packs": "#,0", "utilisation_pct": "0.0", "value_at_cost_usd": USD, "capacity_packs": "#,0"},
    SD: {"on_hand_packs": "#,0", "available_packs": "#,0", "depletion_packs": "#,0",
         "avg_daily_depletion_30": "#,0.0", "days_of_cover": "#,0.0", "value_at_cost_usd": USD},
    NE: {"packs": "#,0", "value_at_cost_usd": USD, "value_at_risk_90d_usd": USD},
    FM: {"fefo_violation_packs": "#,0", "src_compliance_pct": "0.00", "computed_compliance_pct": "0.00",
         "compliance_gap_pct": "0.00", "applicable_share_pct": "0.0"},
    SM: {"released_packs": "#,0", "shipped_packs": "#,0", "received_packs": "#,0", "on_time_lines": "#,0",
         "on_time_pct": "0.0", "avg_lead_time_days": "0.0", "avg_delay_days": "0.0", "freight_cost_usd": USD},
    K: {"on_hand_packs": "#,0", "value_at_cost_usd": USD},
}
