"""AI (Milestone 5) Power BI model spec: the import tables (mart_ai views), their
columns and the measures. Same method as eet_model_spec.py: the model is built
over the Power BI Modeling MCP from these lists, then build_ai_report.py writes
the five pages of the 360-Degree Inventory Intelligence report.

All tables read Postgres through the PgServer parameter. Views are defined in
sql/postgres/17_bi_views_ai.sql and re-created on every ai_transform publish.
No relationships: every page reads one view per visual, already at the grain
the visual needs (the drill-across happened in the mart, not in the model)."""

SCHEMA = "mart_ai"

O = "v_ai_overview_kpi"        # one row: the as-of day's headline numbers
A = "v_ai_action_list"         # medicine x warehouse on the as-of day, with ActionFlag
T = "v_ai_action_trend"        # day x ActionFlag (the trend across refreshes)
SD = "v_ai_supply_demand"      # month x medicine (x warehouse); GrainScope national|warehouse
X = "v_ai_expiry_risk"         # medicine x warehouse, as-of day: near-expiry vs velocity
CC = "v_ai_coldchain_impact"   # month x medicine x warehouse: excursions vs stock
BL = "v_ai_batch_lifecycle"    # one row per production batch (accumulating snapshot)
R = "v_ai_recall_exposure"     # excursion x batch -> pharmacies / packs exposed
RS = "v_ai_refresh_status"     # last successful ai_transform

S, I, D, T_ = "String", "Int64", "Double", "DateTime"
_TYPES = {"text": S, "integer": I, "bigint": I, "numeric": D, "double": D, "date": T_,
          "timestamp": T_}


def _cols(spec: str):
    out = []
    for item in spec.split(","):
        name, typ = item.split()
        out.append((name, _TYPES[typ]))
    return out


COLUMNS = {
    O: _cols("as_of_date date, pairs_tracked bigint, medicines_tracked bigint, warehouses_tracked bigint, "
             "stockout_pairs bigint, below_reorder_pairs bigint, overstock_pairs bigint, "
             "expiry_risk_pairs bigint, quarantine_pairs bigint, action_required_pairs bigint, "
             "stock_value_usd numeric, overstock_value_usd numeric, near_expiry_90_value_usd numeric, "
             "quarantine_value_usd numeric, unmonitored_zone_value_usd numeric, "
             "suggested_reorder_packs double, expiry_waste_risk_packs double, avg_days_of_cover numeric, "
             "in_stock_pct numeric"),
    A: _cols("FullDate date, ActionPriority integer, ActionFlag text, ActionReason text, MedicineID text, "
             "MedName text, TherapeuticClass text, ColdChainFlag text, WarehouseID text, WarehouseName text, "
             "OnHandPacks numeric, AvailableForDecision numeric, InTransitPacks numeric, QuarantinePacks numeric, "
             "AvgDailyDemand30 double, DaysOfCover double, DaysOfCoverWithInbound double, "
             "ReorderPointPacks double, SafetyStockPacks double, SuggestedReorderPacks double, "
             "ProjectedStockoutDate date, NearExpiry90Packs numeric, ExpiryWasteRiskPacks double, "
             "NearExpiry90ValueUSD numeric, QuarantineCandidatePacks numeric, ColdChainFlaggedPacks numeric, "
             "ValueAtCostUSD numeric, ActionValueUSD numeric, IsStockoutFlag integer, "
             "IsBelowReorderPointFlag integer, IsOverstockFlag integer, IsExpiryRiskFlag integer, "
             "IsColdChainQuarantineFlag integer, HasEnoughHistoryFlag integer, IsCarriedFlag integer, "
             "warehouse_label text"),
    T: _cols("FullDate date, DateKey integer, ActionFlag text, ActionPriority integer, PairCount bigint, "
             "MedicineCount bigint, WarehouseCount bigint, value_at_cost_usd numeric, AvailablePacks numeric, "
             "SuggestedReorderPacks double, ExpiryWasteRiskPacks double, QuarantineCandidatePacks numeric, "
             "near_expiry_90_value_usd numeric, StockoutPairs numeric, BelowReorderPointPairs numeric, "
             "OverstockPairs numeric"),
    SD: _cols("MonthKey integer, month_start date, GrainScope text, MedicineID text, MedName text, "
              "TherapeuticClass text, ColdChainFlag text, WarehouseKey integer, WarehouseID text, "
              "WarehouseName text, warehouse_label text, UnitsSoldPacks numeric, HospitalConsumedPacks numeric, "
              "TotalDemandPacks numeric, HospitalForecastPacks numeric, HospitalUnfulfilledPacks numeric, "
              "ReleasedPacks numeric, ShippedPacks numeric, ReceivedPacks numeric, DepletionPacks numeric, "
              "EndOnHandPacks numeric, EndAvailablePacks numeric, EndInTransitPacks numeric, "
              "EndValueAtCostUSD numeric, EndDaysOfCover double, StockoutDays numeric, "
              "BelowReorderPointDays numeric, OverstockDays numeric, ActionRequiredDays numeric, "
              "DaysInPeriod bigint, SupplyDemandRatio double, OutflowDemandRatio double, "
              "ForecastAccuracyPct double, OTIFPct double, StockoutDayPct double, ServiceLevelPct double"),
    X: _cols("FullDate date, MedicineID text, MedName text, TherapeuticClass text, ColdChainFlag text, "
             "ShelfLife text, WarehouseID text, WarehouseName text, OnHandPacks numeric, "
             "AvailableForDecision numeric, ValueAtCostUSD numeric, ExpiredNowPacks numeric, "
             "NearExpiry30Packs numeric, NearExpiry60Packs numeric, NearExpiry90Packs numeric, "
             "NearExpiry90ValueUSD numeric, MinDaysToExpiry integer, AvgDailyDemand30 double, "
             "ExpectedDemand30Packs double, ExpectedDemand60Packs double, ExpectedDemand90Packs double, "
             "Waste30RiskPacks double, Waste60RiskPacks double, Waste90RiskPacks double, "
             "Waste90RiskValueUSD double, FEFOApplicableLots bigint, FEFOViolationLots bigint, "
             "FEFOCompliancePct double, DistinctBatches bigint, DaysOfCover double, ActionFlag text, "
             "expiry_bucket text, waste_verdict text"),
    CC: _cols("MonthKey integer, month_start date, MedicineID text, MedName text, TherapeuticClass text, "
              "ColdChainFlag text, WarehouseID text, WarehouseName text, ColdChainCapableFlag text, "
              "Excursions numeric, ExcursionsMajor numeric, ExcursionsCritical numeric, "
              "MinutesOutOfRange numeric, DegreeMinutes numeric, ReadingsCount numeric, "
              "ReadingsOutOfRange numeric, OutOfRangeReadingPct double, MinTempC numeric, MaxTempC numeric, "
              "PeakColdChainFlaggedPacks numeric, PeakColdChainFlaggedValueUSD numeric, "
              "PeakQuarantineCandidatePacks numeric, PeakQuarantineCandidateValueUSD numeric, "
              "PeakUnmonitoredZonePacks numeric, PeakUnmonitoredZoneValueUSD numeric, "
              "QuarantineFlagDays numeric, PeakBatchesMonitored bigint, PeakDistinctBatches bigint, "
              "ExposedEpisodes bigint, PharmaciesAffected bigint, ExposedPacks numeric, "
              "ExposedNetSalesUSD numeric"),
    BL: _cols("BatchKey integer, ProductionBatchID text, ManufacturingOrderID text, MedicineID text, "
              "MedName text, TherapeuticClass text, ColdChainFlag text, WarehouseID text, WarehouseName text, "
              "LifecycleStage text, MilestonesComplete integer, IsExpiredFlag integer, "
              "IsFullyShippedFlag integer, RecallExposureFlag integer, BatchStatus text, "
              "QualityTestStatus text, OrderDateKey integer, BatchReleaseDateKey integer, "
              "FirstDispatchDateKey integer, FirstStockedDateKey integer, FirstSaleDateKey integer, "
              "ExpiryDateKey integer, OrderToCompletionDays integer, CompletionToReleaseDays integer, "
              "ReleaseToDispatchDays integer, DispatchToDeliveryDays integer, DeliveryToStockedDays integer, "
              "ReleaseToFirstSaleDays integer, ShelfLifeRemainingAtStockDays integer, "
              "PlannedQuantityPacks integer, ReleasedQuantityPacks integer, RejectedQuantityPacks integer, "
              "ShippedQuantityPacks integer, ReceivedQuantityPacks integer, SoldQuantityPacks integer, "
              "CurrentOnHandPacks integer, ExpiredQuantityPacks integer, QuarantineQuantityPacks integer, "
              "TotalManufacturingCostUSD double, CostPerReleasedPackUSD double, ExcursionCount integer, "
              "ExcursionMinutes integer, ExcursionDegreeMinutes double, WorstSeverityBand text, "
              "MonitoredDays integer, unsold_packs integer, on_hand_value_usd numeric"),
    R: _cols("ExcursionKey integer, BatchKey integer, ProductionBatchID text, SeverityBand text, "
             "EpisodeStartDateKey integer, episode_start_date date, MedicineID text, MedName text, "
             "TherapeuticClass text, WarehouseID text, WarehouseName text, PharmaciesAffected bigint, "
             "SaleDaysAffected bigint, ExposedPacks numeric, ExposedNetSalesUSD numeric, "
             "ExposedTransactions numeric, FirstSaleDaysAfterEpisode integer, "
             "LastSaleDaysAfterEpisode integer, PriorSalePacks numeric, StillInStockPacks integer, "
             "LifecycleStage text"),
    RS: _cols("etl_batch_id text, refresh_label text, started_at timestamp, finished_at timestamp, "
              "status text"),
}
VIEWS = list(COLUMNS)
RELATIONSHIPS = []


def m_query(view):
    return ('let\n'
            '    Source = PostgreSQL.Database(PgServer, "ida_staging"),\n'
            f'    View = Source{{[Schema="{SCHEMA}",Item="{view}"]}}[Data]\n'
            'in\n'
            '    View')


USD = "\\$#,0"
NAT = f'{SD}[GrainScope] = "national"'
LATEST_SD = f"CALCULATE(MAX({SD}[month_start]), ALLSELECTED({SD}))"
LATEST_CC = f"CALCULATE(MAX({CC}[month_start]), ALLSELECTED({CC}))"
# (table, name, expression, formatString, displayFolder)
MEASURES = [
    # ---- footer cards -----------------------------------------------------
    (O, "Data As Of", f'"Data as of " & FORMAT(MAX({O}[as_of_date]), "d mmm yyyy")', None, "Cards"),
    (RS, "Last Refresh", f'"Refreshed " & FORMAT(MAX({RS}[finished_at]), "d mmm hh:nn")', None, "Cards"),
    # ---- page 1: overview -------------------------------------------------
    (O, "KPI Stockout Pairs", f"SUM({O}[stockout_pairs])", "#,0", "Overview"),
    (O, "KPI Overstock Value", f"SUM({O}[overstock_value_usd])", USD, "Overview"),
    (O, "KPI Expiry Value At Risk", f"SUM({O}[near_expiry_90_value_usd])", USD, "Overview"),
    (O, "KPI Unmonitored Zone Value", f"SUM({O}[unmonitored_zone_value_usd])", USD, "Overview"),
    (A, "Pairs", f"COUNTROWS({A})", "#,0", "Overview"),
    (A, "Stock Value", f"SUM({A}[ValueAtCostUSD])", USD, "Overview"),
    (T, "Trend Pairs", f"SUM({T}[PairCount])", "#,0", "Overview"),
    (T, "Rows Loaded P1", f'FORMAT(COUNTROWS({T}), "#,0") & " day-flag rows"', None, "Cards"),
    # ---- page 2: supply vs demand vs stock ---------------------------------
    (SD, "Demand Packs", f"CALCULATE(SUM({SD}[TotalDemandPacks]), {NAT})", "#,0", "Supply demand"),
    (SD, "Received Packs", f"CALCULATE(SUM({SD}[ReceivedPacks]), {NAT})", "#,0", "Supply demand"),
    (SD, "Released Packs", f"CALCULATE(SUM({SD}[ReleasedPacks]), {NAT})", "#,0", "Supply demand"),
    (SD, "Closing Stock Packs", f"CALCULATE(SUM({SD}[EndOnHandPacks]), {NAT})", "#,0", "Supply demand"),
    (SD, "Closing Stock (latest month)",
     f"VAR m = {LATEST_SD} RETURN CALCULATE(SUM({SD}[EndOnHandPacks]), {NAT}, {SD}[month_start] = m)",
     "#,0", "Supply demand"),
    (SD, "Supply Demand Ratio", "DIVIDE([Received Packs], [Demand Packs])", "0.00", "Supply demand"),
    (SD, "Rows Loaded P2", f'FORMAT(COUNTROWS({SD}), "#,0") & " month rows"', None, "Cards"),
    (A, "Pairs Below Reorder", f"SUM({A}[IsBelowReorderPointFlag]) + 0", "#,0", "Supply demand"),
    # ---- page 3: expiry vs velocity -----------------------------------------
    (X, "Near Expiry 90 Packs", f"SUM({X}[NearExpiry90Packs]) + 0", "#,0", "Expiry"),
    (X, "Near Expiry 90 Value", f"SUM({X}[NearExpiry90ValueUSD]) + 0", USD, "Expiry"),
    (X, "Waste Risk Packs", f"SUM({X}[Waste90RiskPacks]) + 0", "#,0", "Expiry"),
    (X, "FEFO Compliance %",
     f"DIVIDE(SUM({X}[FEFOApplicableLots]) - SUM({X}[FEFOViolationLots]), SUM({X}[FEFOApplicableLots])) * 100",
     "0.0", "Expiry"),
    (X, "On Hand Packs", f"SUM({X}[OnHandPacks])", "#,0", "Expiry"),
    (X, "Expected Demand 90", f"SUM({X}[ExpectedDemand90Packs])", "#,0", "Expiry"),
    (X, "Rows Loaded P3", f'FORMAT(COUNTROWS({X}), "#,0") & " medicine-warehouse rows"', None, "Cards"),
    # ---- page 4: cold-chain risk ------------------------------------------
    (CC, "Excursion Count", f"SUM({CC}[Excursions]) + 0", "#,0", "Cold chain"),
    (CC, "Minutes Out Of Range", f"SUM({CC}[MinutesOutOfRange]) + 0", "#,0", "Cold chain"),
    (CC, "At Risk Stock Value (latest month)",
     f"VAR m = {LATEST_CC} RETURN CALCULATE(SUM({CC}[PeakColdChainFlaggedValueUSD]), {CC}[month_start] = m) + 0",
     USD, "Cold chain"),
    (R, "Exposed Packs", f"SUM({R}[ExposedPacks]) + 0", "#,0", "Cold chain"),
    (R, "Pharmacies Affected", f"SUM({R}[PharmaciesAffected]) + 0", "#,0", "Cold chain"),
    (BL, "Batches", f"COUNTROWS({BL})", "#,0", "Cold chain"),
    (CC, "Rows Loaded P4",
     f'FORMAT(COUNTROWS({CC}), "#,0") & " month rows · " & FORMAT(COUNTROWS({BL}), "#,0") & " batches"',
     None, "Cards"),
    # ---- page 5: action list ------------------------------------------------
    (A, "Action Required Pairs", f'CALCULATE(COUNTROWS({A}), {A}[ActionFlag] <> "OK") + 0', "#,0", "Actions"),
    (A, "Reorder Now Pairs", f'CALCULATE(COUNTROWS({A}), {A}[ActionFlag] = "Reorder now") + 0', "#,0", "Actions"),
    (A, "Suggested Reorder Packs", f"SUM({A}[SuggestedReorderPacks]) + 0", "#,0", "Actions"),
    (A, "Action Value", f'CALCULATE(SUM({A}[ActionValueUSD]), {A}[ActionFlag] <> "OK") + 0', USD, "Actions"),
    (A, "Rows Loaded P5", f'FORMAT(COUNTROWS({A}), "#,0") & " medicine-warehouse pairs"', None, "Cards"),
]
HOVER = [
    (O, "Hover Stockout", f'FORMAT(SUM({O}[below_reorder_pairs]), "#,0") & " pairs below reorder point; in stock " & FORMAT(MAX({O}[in_stock_pct]), "0.0") & "%"'),
    (O, "Hover Overstock", f'FORMAT(SUM({O}[overstock_pairs]), "#,0") & " pairs above the days-of-cover policy"'),
    (O, "Hover Expiry", f'FORMAT(SUM({O}[expiry_waste_risk_packs]), "#,0") & " packs will expire before they sell"'),
    (O, "Hover Unmonitored", '"stock in zones with no temperature logger"'),
    (SD, "Hover Demand", f'"sales + hospital consumption; received " & FORMAT([Received Packs], "#,0")'),
    (SD, "Hover Received", f'"released by plants: " & FORMAT([Released Packs], "#,0")'),
    (SD, "Hover Closing", '"on hand at the end of the latest month"'),
    (SD, "Hover Ratio", '"received / demand; below 1 means stock is being drawn down"'),
    (X, "Hover Near Expiry", f'FORMAT(SUM({X}[NearExpiry30Packs]) + 0, "#,0") & " of them within 30 days"'),
    (X, "Hover Expiry Value", '"cost value of the packs expiring within 90 days"'),
    (X, "Hover Waste", '"near-expiry packs above the expected 90-day demand"'),
    (X, "Hover FEFO", f'FORMAT(SUM({X}[FEFOViolationLots]) + 0, "#,0") & " lots picked out of FEFO order"'),
    (CC, "Hover Excursions", f'FORMAT(SUM({CC}[ExcursionsCritical]) + 0, "#,0") & " critical"'),
    (CC, "Hover Minutes", f'FORMAT(SUM({CC}[DegreeMinutes]) + 0, "#,0") & " degree-minutes"'),
    (R, "Hover Exposed", f'FORMAT(SUM({R}[ExposedNetSalesUSD]) + 0, "$#,0") & " net sales after the excursion"'),
    (R, "Hover Pharmacies", '"pharmacies that sold packs of an exposed batch"'),
    (A, "Hover Action Pairs", f'"of " & FORMAT(COUNTROWS({A}), "#,0") & " medicine-warehouse pairs"'),
    (A, "Hover Reorder", '"available stock + inbound below the reorder point"'),
    (A, "Hover Suggested", '"packs to order to get back to the target cover"'),
    (A, "Hover Action Value", '"cost value of the stock behind the actions"'),
]
MEASURES += [(t, n, e, None, "Hover text") for t, n, e in HOVER]

COLUMN_FORMATS = {
    A: {"DaysOfCover": "#,0.0", "ReorderPointPacks": "#,0", "SuggestedReorderPacks": "#,0",
        "AvailableForDecision": "#,0", "OnHandPacks": "#,0", "ActionValueUSD": USD,
        "ValueAtCostUSD": USD, "ProjectedStockoutDate": "yyyy-mm-dd", "AvgDailyDemand30": "#,0.0"},
    SD: {"month_start": "mmm yyyy"},
    T: {"FullDate": "yyyy-mm-dd"},
    X: {"NearExpiry90Packs": "#,0", "ExpectedDemand90Packs": "#,0", "Waste90RiskPacks": "#,0",
        "Waste90RiskValueUSD": USD, "OnHandPacks": "#,0", "NearExpiry90ValueUSD": USD},
    CC: {"month_start": "mmm yyyy"},
    R: {"ExposedNetSalesUSD": USD, "ExposedPacks": "#,0", "episode_start_date": "yyyy-mm-dd"},
    BL: {"on_hand_value_usd": USD},
}
SORT_BY = [(A, "ActionFlag", "ActionPriority"), (T, "ActionFlag", "ActionPriority")]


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
