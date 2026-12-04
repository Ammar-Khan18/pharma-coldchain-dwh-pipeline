"""
ier_model.py  —  THE single source of truth for the Phase 2 (IER) design.

Milestone 3. Every Phase-2 design artifact is generated from the lists in this
module, so the graded workbook, the design document and the DDL cannot drift
apart (Milestone-1 lesson: docs/milestone3_discovery.md section C.2 —
"design-vs-code drift, repeatedly").

Consumers
    tools/build_ier_dwh_excel.py   -> Milestone-3-Deliverables/Milestone.3.IER.DWH.Excel.xlsx
    tools/build_ier_design_md.py   -> docs/ier_design.md  (+ mermaid ER diagram)
    tools/draw_ier_star.py         -> docs/ier_star_schema.png (embedded in the workbook)
    tools/check_model_vs_ddl.py    -> asserts sql/mart/ier_01_create_schema.sql matches this file

Column names are the REAL source column names from docs/milestone3_discovery.md.
Physical identifiers are quoted PascalCase, exactly as in Phase 1 (SDI).
"""

# =====================================================================
# 0. Project constants
# =====================================================================
GROUP_MEMBERS = "Zainab Irfan Ansari - 29091 \nAmmar Khan - 29296\nSumaiya Batool - 29295"

MART = "IER"
MART_LONG = "Inventory, Expiry & Replenishment"
DUCKDB_SCHEMA = "ier"
PG_SCHEMA = "mart_ier"
SOURCES = "02_manufacturing_data, 03_manufacturer_delivery_data, 04_warehouse_data"

SOURCE_ROWS = {
    "02_manufacturing_data": 561,
    "03_manufacturer_delivery_data": 999,
    "04_warehouse_data": 112184,
}

# ODS landing tables (all columns TEXT, append-only)
ODS_TABLES = {
    "02_manufacturing_data": "ods.manufacturing",
    "03_manufacturer_delivery_data": "ods.manufacturer_delivery",
    "04_warehouse_data": "ods.warehouse",
}

# =====================================================================
# 1. Business.Req.XRay  (same question labels as the Milestone-1 workbook)
# =====================================================================
BUSINESS_XRAY = [
    ("Name of business domain of DWH",
     "Pharmaceutical supply chain, for inventory, expiry and replenishment "
     "intelligence across six distribution centres."),
    ("Name of business process within the domain",
     "Make-to-stock replenishment: a batch is manufactured and QA-released, shipped "
     "from a plant to a distribution centre, received as a warehouse lot, and then "
     "drawn down day by day until it is depleted or it expires."),
    ("How does this business process run? (show ur knowledge and understanding) ",
     "Planning raises a manufacturing order (demand signal: forecast, safety stock, "
     "hospital plan or pharmacy orders)\n"
     " Plant produces the batch; QA samples it and releases it, which sets its expiry date\n"
     " Released packs are loaded onto one or more shipment lines and dispatched by a carrier\n"
     " The distribution centre receives the shipment line; it becomes ONE warehouse lot in a storage zone\n"
     " The lot is put away, quarantined, released to Available, then picked and shipped out daily\n"
     " Each lot is counted every day until it reaches zero stock (or is written off at expiry)\n"
     " Days of cover, near-expiry value and FEFO compliance drive the next replenishment order"),
    ("List of Stakeholders who will use the DWH",
     "Executives:\nCOO\nCFO\nVP Supply Chain\nHead of Quality (QA/RA)\n"
     "Supporting users: distribution-centre managers, replenishment planners, "
     "cold-chain compliance officers, plant production managers."),
    ("How are your competitors faring?\n(those with and without DWH) ",
     "With DWH:\n"
     " McKesson - inventory and expiry analytics across distribution centres; reports lower write-offs\n"
     " Cencora (AmerisourceBergen) - unified supply-chain data platform for lot-level traceability\n"
     " Pfizer - batch genealogy and cold-chain visibility from plant to point of care\n"
     " Getz Pharma (Pakistan) - stock and expiry analytics at distributor level, fewer stockouts\n"
     "Without DWH:\n"
     " Smaller distributors run FEFO off WMS screens and spreadsheets: expiry is found at the bin, "
     "not in a report, and write-offs are only visible after the fact\n"
     " The Searle Company (Pakistan) - fragmented legacy systems, no single stock-and-expiry view"),
    ("List and Summarize Case Studies with Successful DWH solutions",
     "McKesson (inventory and expiry): consolidated distribution-centre stock data into one "
     "analytics layer.\n"
     "Takeaway: keep the LOT as the grain - a medicine-level stock figure cannot show expiry risk, "
     "because expiry belongs to the batch, not to the product.\n\n"
     "Cencora / AmerisourceBergen (traceability): lot and serial data (GTIN / SSCC) kept end to "
     "end for DSCSA compliance.\n"
     "Takeaway: conform the batch, warehouse and zone keys once, so traceability and cold-chain "
     "analysis reuse them instead of re-sourcing them.\n\n"
     "Novartis / AWS (manufacturing and supply chain): enterprise data capability across "
     "manufacturing, supply chain and delivery.\n"
     "Takeaway: hold the manufacturing -> delivery -> warehouse chain in one star so yield, lead "
     "time and stock cover can be read together. This is an announcement, not a quantified saving."),
    ("What are the analytical (OLAP) requirements that the stakeholders expect the DWH to fulfill?\n\n"
     "[One team member can become a stakeholder temporarily]",
     "1. Stockout and overstock monitor\n"
     "   - On-hand packs per warehouse x medicine per day, days of cover, stockout days\n"
     "   - Which warehouse x medicine combinations are at risk, healthy or overstocked\n"
     "2. Expiry risk and value at risk\n"
     "   - Packs and USD value within 30 / 60 / 90 days of expiry, by warehouse and medicine\n"
     "   - Packs actually written off to expiry\n"
     "3. FEFO compliance per warehouse\n"
     "   - The WMS-reported compliance rate, and an independently computed violation measure\n"
     "4. Replenishment and supply pipeline\n"
     "   - Batches released, packs shipped, on-time delivery %, average lead time per month\n"
     "   - In-transit tail: lines delivered but not yet stocked\n"
     "5. Manufacturing quality and yield\n"
     "   - Yield %, rejected packs, deviations and delay reasons by plant and medicine"),
    ("Use AI to find out more and list all standard analytical requirements which were not specified by stakeholders",
     "1. Inventory turns and days-of-inventory-on-hand (DIOH) per warehouse and medicine\n"
     "2. Capacity utilisation: packs on hand against allocated bin and warehouse capacity\n"
     "3. Lot age profile (days since receipt) and slow-moving-lot detection\n"
     "4. Perfect-order / OTIF decomposition: on-time vs in-full vs both\n"
     "5. Plant (supplier) performance: yield, deviation rate, lead-time variability\n"
     "6. Cold-chain exposure as a share of stock (feeds the Phase 3 breach rates)\n"
     "7. Expiry write-off cost as a % of the inventory value carried\n"
     "8. Shrinkage: damage, adjustments and cycle-count variance as a % of throughput\n"
     "9. Depletion volatility per warehouse x medicine, for forecastability (Phase 4, needs SDI demand)"),
    ("From your searches above, extract all KPIs related to business requirements and global trends \n"
     "(use standard/global KPI names)",
     "On-hand Inventory (packs), Inventory Value at Cost (USD), Days of Cover / DIOH, Stockout "
     "Rate %, Stockout Days, Overstock Rate %, Near-Expiry Inventory %, Value at Risk (USD), "
     "Expiry Write-off (packs / USD), FEFO Compliance %, Inventory Accuracy % (cycle-count "
     "variance), Dock-to-Stock Hours, On-Time Delivery %, In-Full %, OTIF %, Average Order Lead "
     "Time (days), Delivery Delay Days, Freight Cost per Pack (USD), Production Yield %, Batch "
     "Rejection Rate %, Deviation Rate %, Capacity Utilisation %, Damage Rate %."),
    ("The reason I am building the DWH:",
     "We are building an Inventory, Expiry & Replenishment data mart so management can see, in one "
     "place, how much stock each distribution centre holds, how long it will last, how much of it "
     "is about to expire and what that stock is worth - and can trace every pack back through the "
     "shipment and the manufacturing batch that produced it."),
]

# =====================================================================
# 2. OLTP.XRay  (one block per source file; D = dim attributes, E = facts/KPIs)
# =====================================================================
# (sno, oltp_table, [ (dim_table, [(attr, comment), ...], [(fact_attr, comment), ...]) ])
OLTP_XRAY = [
    (1, "02_manufacturing_data", [
        ("DimBatch", [
            ("ProductionBatchID", "[NaturalKey] one batch per manufacturing order"),
            ("ManufacturingOrderID", "To maintain relationship with OLTP"),
            ("MedicineID", "[For matching in fact table]"),
            ("GTIN14", "Keep as TEXT, lpad to 14 - leading zero"),
            ("PlantID", "Embedded in ProductionBatchID as B<YY>-<PlantID>-<seq>"),
            ("BatchReleaseDate", "Start of the batch's shelf life"),
            ("ExpiryDate", "[ROLE-PLAYING DimDate] reaches 2029 - DimDate must be extended"),
            ("BatchStatus", "Released (556) / Rejected (5)"),
            ("QualityTestStatus", "Passed / Conditional pass / Failed"),
            ("ReleasedQuantityPacks", "How many packs this batch can ship"),
            ("CostPerReleasedPackUSD", "[VALUE AT RISK BASIS] 5 NULLs on rejected batches"),
        ], []),
        ("DimPlant", [
            ("PlantID", "[NaturalKey] 4 plants; conformed, Phase 3 reuses it"),
            ("PlantName", "From 03 OriginPlantName"),
            ("PlantGLN", "From 03 OriginPlantGLN, lpad 13"),
        ], []),
        ("DimMfgStatus (junk)", [
            ("PlanningRunType", "2 values"),
            ("ManufacturingPriority", "3 values"),
            ("DemandSignalSource", "6 values - why the batch was made"),
            ("DeviationFlag", "Y=119"),
            ("DeviationCategory", "literal 'None' x442 -> NULL -> 'N/A' member"),
            ("DelayReason", "literal 'None' x458 -> NULL -> 'N/A' member"),
        ], []),
        ("(facts)", [], [
            ("PlannedQuantityPacks", "[PRIMARY.FACT]"),
            ("ActualQuantityPacks", "Produced"),
            ("RejectedQuantityPacks", "QA rejects"),
            ("ReleasedQuantityPacks", "Shippable packs"),
            ("YieldPct", "Non-additive: recompute as SUM(Released)/SUM(Actual)"),
            ("SetupHours / RunHours / DowntimeHours", "Additive machine hours"),
            ("DelayDays", "= max(ActualCompletion - PlannedCompletion, 0), 561/561"),
            ("LaborCostUSD / MaterialCostUSD / OverheadCostUSD", "Additive; the three sum to Total, 561/561"),
            ("TotalManufacturingCostUSD", "Additive"),
            ("CostPerReleasedPackUSD", "Non-additive unit cost; the value-at-risk basis"),
            ("ManufacturingLeadTimeDays", "Non-additive policy value"),
            ("StandardBatchSizePacks", "Non-additive policy value"),
        ]),
    ]),
    (2, "03_manufacturer_delivery_data", [
        ("DimWarehouse", [
            ("DestinationWarehouseID", "[NaturalKey] 6 DCs; conformed for Phase 3"),
            ("DestinationWarehouseGLN", "Keep as TEXT, lpad 13 - leading zero"),
            ("DestinationWarehouseName", "[FILTER] | [CHART]"),
            ("WarehouseTotalCapacityPacks", "From 04 - one value per warehouse, NOT a measure"),
        ], []),
        ("DimLocation", [
            ("DestinationCity", "HEIRCHU: State=City. 4 of the 6 cities are NEW to DimLocation"),
            ("DestinationState", "Extends the conformed dim from 18 to 22 members"),
            ("DestinationCountryCode", "-> Country, constant 'US'"),
        ], []),
        ("DimCarrier", [
            ("CarrierID", "[NaturalKey] 5 carriers; conformed for Phase 3 telemetry"),
            ("CarrierName", "[FILTER] | [CHART]"),
        ], []),
        ("DimDeliveryStatus (junk)", [
            ("TransportMode", "Road / Refrigerated road / Air"),
            ("ColdChainRequiredFlag", "Y=24 - matches master ColdChainFlag 999/999"),
            ("TemperatureMonitoringRequiredFlag", "Y=24, identical split"),
            ("TemperatureExcursionFlag", "Constant N here; Phase 3 (07) carries real excursions"),
            ("OnTimeDeliveryFlag", "= (ActualDelivery <= PromisedDelivery), 999/999"),
            ("InFullDeliveryFlag", "= (Short=0 AND Damaged=0), 999/999"),
            ("OTIFFlag", "= OnTime AND InFull, 999/999"),
            ("ShipmentStatus / ProofOfDeliveryFlag", "Constants (Delivered / Y)"),
            ("DeliveryExceptionReason", "literal 'None' x890 -> NULL -> 'N/A' member"),
        ], []),
        ("(facts)", [], [
            ("ShipmentID + ShipmentLineNumber", "[DEGENERATE.DIMENSION] the PK of the fact"),
            ("SSCC18", "[DEGENERATE.DIMENSION] lpad 18; Phase-3 join key"),
            ("SealNumber", "[DEGENERATE.DIMENSION] 1:1 with ShipmentID"),
            ("ShippedQuantityPacks", "[PRIMARY.FACT]"),
            ("ReceivedQuantityPacks", "Additive"),
            ("DamagedQuantityPacks", "966 of 999 zero"),
            ("ShortQuantityPacks", "973 of 999 zero"),
            ("FreightCostUSD", "Additive"),
            ("FreightCostPerPackUSD", "= Freight/Shipped, 999/999 - non-additive"),
            ("DistanceMiles", "Additive over lines"),
            ("TransitHours", "Non-additive"),
            ("DispatchDate / PromisedDeliveryDate / ActualDeliveryDate",
             "[ROLE-PLAYING DimDate] x3 - accumulating-snapshot milestones"),
        ]),
    ]),
    (3, "04_warehouse_data", [
        ("DimStorageZone", [
            ("StorageZoneID", "[NaturalKey] 84 zones, WH<nnn>-{AMB|COLD}-<nn>; Phase-3 join key"),
            ("StorageCondition", "15-25 C (72 zones) / 2-8 C (12 zones, all in WH006)"),
            ("ZoneType", "AMB / COLD, parsed from the zone ID - 12 COLD zones, all in WH006"),
        ], []),
        ("DimInventoryStatus (junk)", [
            ("InventoryStatus", "Available / Near expiry / Quarantined / Depleted / Expired"),
            ("StockoutFlag", "Source flag: 'Y' implies Available=0 AND Closing=0 (not the converse)"),
            ("NearExpiryFlag", "Source flag: flat 180-day rule (= DaysToExpiry 1..180)"),
            ("FEFOComplianceFlag", "Source flag - NOT reproducible, carried as reported"),
            ("CycleCountPerformedFlag", "Y=3,902"),
            ("WarehouseActivityStatus", "5 values, collinear with the day's activity"),
        ], []),
        ("(facts)", [], [
            ("InventorySnapshotID", "[DEGENERATE.DIMENSION] PK of the snapshot fact"),
            ("WarehouseLotID", "[DEGENERATE.DIMENSION] 964 lots, 1:1 with a shipment line"),
            ("InboundShipmentID + InboundShipmentLineNumber", "[DEGENERATE.DIMENSION] lineage to 03"),
            ("OpeningQuantityPacks / ClosingQuantityPacks", "[PRIMARY.FACT] SEMI-ADDITIVE - never sum over dates"),
            ("AvailableQuantityPacks / ReservedQuantityPacks / QuarantineQuantityPacks",
             "Semi-additive; the three sum to Closing, 112,184/112,184"),
            ("PickedQuantityPacks / ShippedQuantityPacks", "Additive daily flows"),
            ("TransferInQuantityPacks / TransferOutQuantityPacks", "Additive daily flows"),
            ("DamagedQuantityPacks / ExpiredQuantityPacks / AdjustmentQuantityPacks", "Additive write-offs"),
            ("CycleCountVariancePacks", "Additive, can be negative"),
            ("DaysToExpiry", "= BatchExpiryDate - SnapshotDate, 112,184/112,184 - non-additive"),
            ("ReceivedQuantityPacks / PutawayQuantityPacks / DockToStockHours",
             "Receipt-day only (964 of 112,184 rows) -> own receipt fact"),
            ("OrderPickingAccuracyPct", "Non-additive, 1.75% NULL"),
            ("BatchExpiryDate", "[ROLE-PLAYING DimDate] constant per lot; = 02.ExpiryDate 538/538"),
            ("SnapshotDate", "[ROLE-PLAYING DimDate] 1,074 days, no gaps"),
        ]),
    ]),
    (4, "Phase-1 SDI mart (conformed reuse)", [
        ("DimMedicine", [
            ("MedicineKey", "Reused AS-IS, SCD2; point-in-time join on the fact's business date"),
            ("MedicineID / GTIN14", "Join keys: 100% match from 02, 03 and 04"),
        ], []),
        ("DimDate", [
            ("DateKey", "Reused AS-IS; EXTENDED to 2029 because expiry dates reach 2029-01-05"),
        ], []),
        ("DimLocation", [
            ("LocationKey", "Reused; 4 new City+State members added from 03"),
        ], []),
    ]),
]

# =====================================================================
# 3. Dimensions
# =====================================================================


class Dim:
    def __init__(self, name, pk, nk, dim_type, members, source, note, columns, conformance):
        self.name, self.pk, self.nk, self.dim_type = name, pk, nk, dim_type
        self.members, self.source, self.note = members, source, note
        self.columns = columns          # (attr, type, scd, hierarchy, comment)
        self.conformance = conformance  # free text: who else uses it


DIMS = [
    Dim("DimDate", "DateKey (YYYYMMDD)", "FullDate",
        "Conformed (reused from Phase 1) + Role-Playing x10",
        "1,461 -> 2,557 rows + (-1)",
        "sdi.DimDate (Phase 1), extended by ier_20",
        "EXTENDED to 31 Dec 2029: 02.ExpiryDate reaches 2029-01-05 and 04.BatchExpiryDate "
        "2028-12-12. DateKey is YYYYMMDD, so extending only INSERTS missing days and never "
        "re-keys an existing row - Phase 1 facts are unaffected.",
        [("DateKey", "INTEGER", "Type 0", "", "Surrogate key; -1 = Unknown"),
         ("FullDate", "DATE", "Type 0", "Day", "2023-01-01 .. 31 Dec of the latest date in ANY loaded date column"),
         ("Day", "INTEGER", "Type 0", "Day", ""),
         ("DayName", "VARCHAR", "Type 0", "", "Mon .. Sun"),
         ("Month", "INTEGER", "Type 0", "Month", ""),
         ("MonthName", "VARCHAR", "Type 0", "Month", "Jan .. Dec"),
         ("Quarter", "VARCHAR", "Type 0", "Quarter", "Q1 .. Q4"),
         ("Year", "INTEGER", "Type 0", "Year", "Year -> Quarter -> Month -> Day")],
        "Shared with Phase 1 (SalesDate, DemandMonth) and Phase 3 (EventTimestampUTC)."),

    Dim("DimMedicine", "MedicineKey", "InternalSKU",
        "Conformed (reused from Phase 1), SCD Type 2 on PresClass + ProductStatus",
        "63 current versions + history + (-1)",
        "sdi.DimMedicine (Phase 1) - NOT modified by IER",
        "Reused as-is. Every IER fact resolves MedicineKey with the SAME point-in-time SCD2 join "
        "Phase 1 uses: the version whose [EffectiveFrom, EffectiveTo] covers the fact's business "
        "date (SnapshotDate / DispatchDate / BatchReleaseDate), else the current version, else -1. "
        "IER adds no column and no SCD trigger to it.",
        [("MedicineKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("InternalSKU", "VARCHAR", "(key)", "", "Natural key"),
         ("MedicineID", "VARCHAR", "Type 1", "", "Join key from 02/03/04 - 100% match"),
         ("GTIN14", "VARCHAR", "Type 1", "", "14 digits, zero-padded - 100% match from 02/03/04"),
         ("MedName", "VARCHAR", "Type 1", "MedName", ""),
         ("TherapeuticClass", "VARCHAR", "Type 1", "TherapeuticClass", "TherapeuticClass -> MedName"),
         ("DiseaseCategory", "VARCHAR", "Type 1", "", ""),
         ("ICD10Category", "VARCHAR", "Type 1", "", ""),
         ("DosageStrength", "VARCHAR", "Type 1", "", ""),
         ("Route", "VARCHAR", "Type 1", "", ""),
         ("PackSize", "VARCHAR", "Type 1", "", "Large / Small"),
         ("BaseUOM", "VARCHAR", "Type 1", "", "Pack / Device"),
         ("PresClass", "VARCHAR", "Type 2", "", "SCD2 trigger (Phase 1)"),
         ("ColdChainFlag", "VARCHAR(1)", "Type 1", "", "Y=24 medicines - all stocked in WH006 only"),
         ("ControlledMedFlag", "VARCHAR(1)", "Type 1", "", ""),
         ("ShelfLife", "VARCHAR", "Type 1", "", "Short.SL / Long.SL"),
         ("ProductStatus", "VARCHAR", "Type 2", "", "SCD2 trigger (Phase 1)"),
         ("EffectiveFrom", "DATE", "Type 2", "", "Point-in-time join lower bound"),
         ("EffectiveTo", "DATE", "Type 2", "", "9999-12-31 while current"),
         ("IsCurrent", "VARCHAR(1)", "Type 2", "", "Y / N")],
        "Shared with Phase 1 (both facts) and Phase 3 (storage limits per medicine)."),

    Dim("DimLocation", "LocationKey", "City + State",
        "Conformed (reused from Phase 1) + Role-Playing (pharmacy / hospital / warehouse)",
        "18 -> 22 members + (-1)",
        "sdi.DimLocation (Phase 1), extended by ier_21",
        "IER INSERTS the 4 warehouse City+State pairs that are missing (Allentown PA, Joliet IL, "
        "Ontario CA, Worcester MA); Dallas TX and Atlanta GA already exist. Existing LocationKeys "
        "never change, so Phase 1 facts and slicers are unaffected.",
        [("LocationKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("City", "VARCHAR", "Type 1", "City", "HIERARCHY: Country -> State -> City"),
         ("State", "VARCHAR", "Type 1", "State", ""),
         ("Country", "VARCHAR", "Type 1", "Country", "From DestinationCountryCode")],
        "Shared with Phase 1 (pharmacy, hospital) and Phase 3 (warehouse)."),

    Dim("DimWarehouse", "WarehouseKey", "WarehouseID",
        "Normal (SCD Type 1), CONFORMED for Phase 3", "6 members + (-1)",
        "03 (ID/GLN/Name/City/State) + 04 (capacity, zones)",
        "04 has NO city/state column at all - the location comes from 03's DestinationCity / "
        "DestinationState, which is why 03 must load before DimWarehouse. "
        "WarehouseTotalCapacityPacks is a warehouse ATTRIBUTE (one value per warehouse), not a "
        "fact measure.",
        [("WarehouseKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("WarehouseID", "VARCHAR", "Type 0", "", "Natural key (WH001..WH006); Phase-3 join key"),
         ("WarehouseGLN", "VARCHAR", "Type 0", "", "13 digits, zero-padded"),
         ("WarehouseName", "VARCHAR", "Type 1", "WarehouseName", "[FILTER] | [CHART]"),
         ("LocationKey", "INTEGER", "Type 1", "", "FK to DimLocation (City+State from 03)"),
         ("WarehouseTotalCapacityPacks", "INTEGER", "Type 1", "", "Capacity-utilisation denominator"),
         ("StorageZoneCount", "INTEGER", "Type 1", "", "12 for five DCs, 24 for WH006"),
         ("ColdZoneCount", "INTEGER", "Type 1", "", "12 for WH006, 0 elsewhere"),
         ("ColdChainCapableFlag", "VARCHAR(1)", "Type 1", "", "Y only for WH006 (the cold-chain hub)")],
        "New in Phase 2. Phase 3 (07 IoT) joins on WarehouseID - built conformed now."),

    Dim("DimStorageZone", "StorageZoneKey", "StorageZoneID",
        "Normal (SCD Type 1), CONFORMED for Phase 3", "84 members + (-1)",
        "04 (StorageZoneID, StorageCondition)",
        "StorageZoneID is a derivable composite WH<nnn>-{AMB|COLD}-<nn>. All 12 COLD zones (2-8 C) "
        "are in WH006. Phase 3's 07_iot_streaming_data carries StorageZoneID, so this dimension is "
        "built now and reused rather than rebuilt.",
        [("StorageZoneKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("StorageZoneID", "VARCHAR", "Type 0", "StorageZoneID", "Natural key; Phase-3 join key"),
         ("WarehouseKey", "INTEGER", "Type 1", "WarehouseName", "FK to DimWarehouse (outrigger)"),
         ("ZoneType", "VARCHAR", "Type 1", "ZoneType", "AMB / COLD, parsed from the ID"),
         ("StorageCondition", "VARCHAR", "Type 1", "", "15-25 C / 2-8 C")],
        "New in Phase 2; conformed to Phase 3 (07.StorageZoneID)."),

    Dim("DimPlant", "PlantKey", "PlantID",
        "Normal (SCD Type 1), CONFORMED for Phase 3", "4 members + (-1)",
        "02 (PlantID) + 03 (OriginPlantGLN, OriginPlantName)",
        "Plants have no city/state anywhere in 01/02/03, so DimPlant carries no LocationKey (it "
        "would be -1 on every row). Recorded as an assumption.",
        [("PlantKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("PlantID", "VARCHAR", "Type 0", "", "Natural key (PLT01..PLT04)"),
         ("PlantGLN", "VARCHAR", "Type 0", "", "13 digits, zero-padded"),
         ("PlantName", "VARCHAR", "Type 1", "PlantName", "[FILTER] | [CHART]")],
        "New in Phase 2; conformed for Phase 3 (origin of a monitored shipment)."),

    Dim("DimCarrier", "CarrierKey", "CarrierID",
        "Normal (SCD Type 1), CONFORMED for Phase 3", "5 members + (-1)",
        "03 (CarrierID, CarrierName)",
        "TransportMode is NOT an attribute of the carrier (carriers run several modes), so it "
        "lives in the delivery junk dimension instead.",
        [("CarrierKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("CarrierID", "VARCHAR", "Type 0", "", "Natural key (CAR01..CAR05)"),
         ("CarrierName", "VARCHAR", "Type 1", "CarrierName", "[FILTER] | [CHART]")],
        "New in Phase 2; Phase 3 vehicle / asset telemetry hangs off the carrier."),

    Dim("DimBatch", "BatchKey", "ProductionBatchID",
        "Normal (SCD Type 0 / 1 - batch attributes are immutable), CONFORMED for Phase 3",
        "561 members + (-1)", "02 (one row per ManufacturingOrderID)",
        "The traceability spine: every shipment line and every warehouse lot carries BatchKey, so "
        "a pack can be traced warehouse -> shipment -> batch -> plant. CostPerReleasedPackUSD "
        "lives here, which is what makes ValueAtCost computable on the snapshot fact (04 has no "
        "money column at all).",
        [("BatchKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("ProductionBatchID", "VARCHAR", "Type 0", "ProductionBatchID", "Natural key, 561 unique"),
         ("ManufacturingOrderID", "VARCHAR", "Type 0", "", "1:1 with the batch"),
         ("MedicineID", "VARCHAR", "Type 0", "", "For traceability queries"),
         ("GTIN14", "VARCHAR", "Type 0", "", "14 digits, zero-padded"),
         ("PlantID", "VARCHAR", "Type 0", "PlantID", "Also embedded in the batch ID"),
         ("BatchReleaseDate", "DATE", "Type 0", "", "Start of shelf life"),
         ("ExpiryDate", "DATE", "Type 0", "", "= 04.BatchExpiryDate, 538/538"),
         ("ShelfLifeDays", "INTEGER", "Type 0", "", "ExpiryDate - BatchReleaseDate"),
         ("ReleasedQuantityPacks", "INTEGER", "Type 1", "", "0 on the 5 rejected batches"),
         ("CostPerReleasedPackUSD", "DECIMAL(12,4)", "Type 1", "",
          "VALUE-AT-RISK BASIS; NULL on the 5 rejected batches"),
         ("BatchStatus", "VARCHAR", "Type 1", "", "Released (556) / Rejected (5)"),
         ("QualityTestStatus", "VARCHAR", "Type 1", "", "Passed / Conditional pass / Failed")],
        "New in Phase 2; conformed for Phase 3 (SSCC18 -> shipment -> batch genealogy)."),

    Dim("DimMfgStatus", "MfgStatusKey", "the 8 flag values together",
        "JUNK dimension (SCD Type 1)", "<= 561 observed combos + (-1)", "02",
        "Sized from OBSERVED combinations, not the 2x3x2x3x2x6x7x6 = 18,144 cross-product. The "
        "literal string 'None' in DelayReason (458 rows) and DeviationCategory (442 rows) is "
        "normalised to NULL during validation and shown as the 'N/A' member here.",
        [("MfgStatusKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("PlanningRunType", "VARCHAR", "Type 1", "", "Weekly MRP run / Exception planning"),
         ("ManufacturingPriority", "VARCHAR", "Type 1", "", "High / Normal / Urgent"),
         ("DemandSignalSource", "VARCHAR", "Type 1", "", "6 values - why the batch was made"),
         ("BatchStatus", "VARCHAR", "Type 1", "", "Released / Rejected"),
         ("QualityTestStatus", "VARCHAR", "Type 1", "", "Passed / Conditional pass / Failed"),
         ("DeviationFlag", "VARCHAR(1)", "Type 1", "", "Y=119"),
         ("DeviationCategory", "VARCHAR", "Type 1", "", "'None' -> 'N/A'"),
         ("DelayReason", "VARCHAR", "Type 1", "", "'None' -> 'N/A'")],
        "Phase 2 only (manufacturing context)."),

    Dim("DimDeliveryStatus", "DeliveryStatusKey", "the 10 flag values together",
        "JUNK dimension (SCD Type 1)", "<= 999 observed combos + (-1)", "03",
        "The three OTIF flags are exactly derivable (999/999 each), so they are kept BOTH as junk "
        "attributes (for slicing) and as 1/0 count measures on the fact (so percentages are "
        "SUM/COUNT, never an average of percentages). 'None' in DeliveryExceptionReason (890 rows) "
        "-> NULL -> 'N/A'.",
        [("DeliveryStatusKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("ShipmentStatus", "VARCHAR", "Type 1", "", "Constant 'Delivered' in the baseline"),
         ("TransportMode", "VARCHAR", "Type 1", "TransportMode", "Road / Refrigerated road / Air"),
         ("ColdChainRequiredFlag", "VARCHAR(1)", "Type 1", "", "Y=24; Phase-3 breach denominator"),
         ("TemperatureMonitoringRequiredFlag", "VARCHAR(1)", "Type 1", "", "Y=24"),
         ("TemperatureExcursionFlag", "VARCHAR(1)", "Type 1", "", "Constant N here; real ones live in 07"),
         ("ProofOfDeliveryFlag", "VARCHAR(1)", "Type 1", "", "Constant Y"),
         ("OnTimeDeliveryFlag", "VARCHAR(1)", "Type 1", "", "Y=945"),
         ("InFullDeliveryFlag", "VARCHAR(1)", "Type 1", "", "Y=941"),
         ("OTIFFlag", "VARCHAR(1)", "Type 1", "", "Y=889"),
         ("DeliveryExceptionReason", "VARCHAR", "Type 1", "", "'None' -> 'N/A'")],
        "Phase 2 now; Phase 3 reuses the cold-chain flags as its breach denominator."),

    Dim("DimInventoryStatus", "InventoryStatusKey", "the 6 flag values together",
        "JUNK dimension (SCD Type 1)", "a few dozen observed combos + (-1)", "04",
        "WarehouseActivityStatus is collinear with the day's activity (964 'Receive and putaway' = "
        "the 964 receipt days; 16 'Expiry disposal pending' = the 16 expiry events), so the "
        "observed combination count is far below 5x2x2x2x2x5 = 800. These are the SOURCE-REPORTED "
        "flags; our own computed FEFO / expiry-bucket measures sit on the fact, never here.",
        [("InventoryStatusKey", "INTEGER", "-", "", "Surrogate key; -1 = Unknown"),
         ("InventoryStatus", "VARCHAR", "Type 1", "InventoryStatus",
          "Available / Near expiry / Quarantined / Depleted / Expired"),
         ("StockoutFlag", "VARCHAR(1)", "Type 1", "", "Source flag = (Available=0 AND Closing=0)"),
         ("NearExpiryFlag", "VARCHAR(1)", "Type 1", "", "Source flag = DaysToExpiry 1..180 (flat 180)"),
         ("FEFOComplianceFlag", "VARCHAR(1)", "Type 1", "", "Source-reported; NOT reproducible - see Assumptions"),
         ("CycleCountPerformedFlag", "VARCHAR(1)", "Type 1", "", "Y=3,902"),
         ("WarehouseActivityStatus", "VARCHAR", "Type 1", "", "5 values, collinear with activity")],
        "Phase 2 only (warehouse operational context)."),
]

# =====================================================================
# 4. Facts
# =====================================================================


class Fact:
    def __init__(self, name, grain, fact_type, pk, partitioning, indexing, source, rows, columns, note):
        self.name, self.grain, self.fact_type, self.pk = name, grain, fact_type, pk
        self.partitioning, self.indexing = partitioning, indexing
        self.source, self.rows, self.columns, self.note = source, rows, columns, note


# column tuple: (name, type, fk Y/N, measure type, degenerate Y/N, oltp source, comment)
FACTS = [
    Fact("FactManufacturingBatch",
         "One row per manufacturing order = one production batch (one ManufacturingOrderID)",
         "Transaction", "ManufacturingOrderID",
         "By year on BatchReleaseDateKey",
         "Index on the 9 FKs (5 date roles, MedicineKey, PlantKey, BatchKey, MfgStatusKey)",
         "02_manufacturing_data", 561,
         [("OrderDateKey", "INTEGER", "Y", "", "N", "02", "FK DimDate [ROLE: OrderDate]"),
          ("PlannedCompletionDateKey", "INTEGER", "Y", "", "N", "02", "FK DimDate [ROLE: PlannedCompletionDate]"),
          ("ActualCompletionDateKey", "INTEGER", "Y", "", "N", "02", "FK DimDate [ROLE: ActualCompletionDate]"),
          ("BatchReleaseDateKey", "INTEGER", "Y", "", "N", "02", "FK DimDate [ROLE: BatchReleaseDate] - the business date"),
          ("ExpiryDateKey", "INTEGER", "Y", "", "N", "02", "FK DimDate [ROLE: ExpiryDate] - needs DimDate to 2029"),
          ("MedicineKey", "INTEGER", "Y", "", "N", "02", "FK DimMedicine, point-in-time on BatchReleaseDate"),
          ("PlantKey", "INTEGER", "Y", "", "N", "02", "FK DimPlant"),
          ("BatchKey", "INTEGER", "Y", "", "N", "02", "FK DimBatch"),
          ("MfgStatusKey", "INTEGER", "Y", "", "N", "02", "FK DimMfgStatus (junk)"),
          ("ManufacturingOrderID", "VARCHAR", "N", "", "Y", "02", "[DEGENERATE.DIMENSION] PK, stops double loads"),
          ("ProductionBatchID", "VARCHAR", "N", "", "Y", "02", "[DEGENERATE.DIMENSION] also the DimBatch natural key"),
          ("PlannedQuantityPacks", "INTEGER", "N", "Fully", "N", "02", "Plan"),
          ("ActualQuantityPacks", "INTEGER", "N", "Fully", "N", "02", "Produced"),
          ("RejectedQuantityPacks", "INTEGER", "N", "Fully", "N", "02", "QA rejects"),
          ("ReleasedQuantityPacks", "INTEGER", "N", "Fully", "N", "02", "Shippable packs; 0 on the 5 rejected batches"),
          ("YieldPct", "DECIMAL(6,3)", "N", "Non", "N", "02",
           "= 100*Released/Actual (561/561). Aggregate as SUM/SUM, never an average of a %"),
          ("StandardBatchSizePacks", "INTEGER", "N", "Non", "N", "02", "Policy value, repeats per medicine - never SUM"),
          ("ManufacturingLeadTimeDays", "INTEGER", "N", "Non", "N", "02", "Policy value - AVG only"),
          ("SetupHours", "DECIMAL(8,2)", "N", "Fully", "N", "02", "Machine hours"),
          ("RunHours", "DECIMAL(8,2)", "N", "Fully", "N", "02", "Machine hours"),
          ("DowntimeHours", "DECIMAL(8,2)", "N", "Fully", "N", "02", "Machine hours"),
          ("DelayDays", "INTEGER", "N", "Non", "N", "02", "= max(ActualCompletion - PlannedCompletion, 0) - AVG only"),
          ("LaborCostUSD", "DECIMAL(12,2)", "N", "Fully", "N", "02", ""),
          ("MaterialCostUSD", "DECIMAL(12,2)", "N", "Fully", "N", "02", ""),
          ("OverheadCostUSD", "DECIMAL(12,2)", "N", "Fully", "N", "02", ""),
          ("TotalManufacturingCostUSD", "DECIMAL(12,2)", "N", "Fully", "N", "02", "= Labor+Material+Overhead (561/561)"),
          ("CostPerReleasedPackUSD", "DECIMAL(12,4)", "N", "Non", "N", "02", "Unit cost; the value-at-risk basis"),
          ("ShelfLifeDays", "INTEGER", "N", "Non", "N", "02", "ExpiryDate - BatchReleaseDate"),
          ("etl_batch_id", "VARCHAR", "N", "", "N", "audit", "Carried from the ODS"),
          ("loaded_at", "TIMESTAMP", "N", "", "N", "audit", "Audit")],
         "TRANSACTION fact: one immutable row per batch, appended once. 5 of the 561 batches are "
         "QA-failed with 0 released packs and never ship - expected, not a data error."),

    Fact("FactShipmentLine",
         "One row per shipment line (ShipmentID + ShipmentLineNumber)",
         "Accumulating snapshot", "ShipmentID + ShipmentLineNumber",
         "By year on DispatchDateKey",
         "Index on the 10 FKs; unique index on (ShipmentID, ShipmentLineNumber)",
         "03_manufacturer_delivery_data", 999,
         [("DispatchDateKey", "INTEGER", "Y", "", "N", "03", "FK DimDate [ROLE: DispatchDate] - milestone 1"),
          ("PromisedDeliveryDateKey", "INTEGER", "Y", "", "N", "03", "FK DimDate [ROLE: PromisedDeliveryDate] - milestone 2"),
          ("ActualDeliveryDateKey", "INTEGER", "Y", "", "N", "03", "FK DimDate [ROLE: ActualDeliveryDate] - milestone 3"),
          ("StockedDateKey", "INTEGER", "Y", "", "N", "03+04",
           "FK DimDate [ROLE: StockedDate] - milestone 4; -1 while still in transit"),
          ("MedicineKey", "INTEGER", "Y", "", "N", "03", "FK DimMedicine, point-in-time on DispatchDate"),
          ("PlantKey", "INTEGER", "Y", "", "N", "03", "FK DimPlant (OriginPlantID)"),
          ("WarehouseKey", "INTEGER", "Y", "", "N", "03", "FK DimWarehouse (DestinationWarehouseID)"),
          ("CarrierKey", "INTEGER", "Y", "", "N", "03", "FK DimCarrier"),
          ("BatchKey", "INTEGER", "Y", "", "N", "03", "FK DimBatch (ProductionBatchID)"),
          ("DeliveryStatusKey", "INTEGER", "Y", "", "N", "03", "FK DimDeliveryStatus (junk)"),
          ("ShipmentID", "VARCHAR", "N", "", "Y", "03", "[DEGENERATE.DIMENSION] Phase-3 join key"),
          ("ShipmentLineNumber", "INTEGER", "N", "", "Y", "03", "[DEGENERATE.DIMENSION] part of the PK"),
          ("SSCC18", "VARCHAR", "N", "", "Y", "03", "[DEGENERATE.DIMENSION] lpad 18; Phase-3 join key"),
          ("SealNumber", "VARCHAR", "N", "", "Y", "03", "[DEGENERATE.DIMENSION]"),
          ("ShippedQuantityPacks", "INTEGER", "N", "Fully", "N", "03", ""),
          ("ReceivedQuantityPacks", "INTEGER", "N", "Fully", "N", "03", ""),
          ("DamagedQuantityPacks", "INTEGER", "N", "Fully", "N", "03", "966 of 999 are zero"),
          ("ShortQuantityPacks", "INTEGER", "N", "Fully", "N", "03", "973 of 999 are zero"),
          ("FreightCostUSD", "DECIMAL(12,2)", "N", "Fully", "N", "03", ""),
          ("FreightCostPerPackUSD", "DECIMAL(12,4)", "N", "Non", "N", "03",
           "= Freight/Shipped (999/999) - recompute as SUM/SUM"),
          ("DistanceMiles", "INTEGER", "N", "Fully", "N", "03", "Additive over lines"),
          ("TransitHours", "INTEGER", "N", "Non", "N", "03", "AVG only"),
          ("PromisedLeadTimeDays", "INTEGER", "N", "Non", "N", "03", "PromisedDelivery - Dispatch"),
          ("ActualLeadTimeDays", "INTEGER", "N", "Non", "N", "03", "ActualDelivery - Dispatch; the lead-time KPI"),
          ("DelayDays", "INTEGER", "N", "Non", "N", "03", "= max(ActualDelivery - PromisedDelivery, 0)"),
          ("OnTimeCount", "INTEGER", "N", "Fully", "N", "03", "1/0 from OnTimeDeliveryFlag - makes On-Time % = SUM/COUNT"),
          ("InFullCount", "INTEGER", "N", "Fully", "N", "03", "1/0 from InFullDeliveryFlag"),
          ("OTIFCount", "INTEGER", "N", "Fully", "N", "03", "1/0 from OTIFFlag"),
          ("StockedFlag", "VARCHAR(1)", "N", "", "N", "03+04",
           "Y when a warehouse lot exists for this line; 35 baseline lines are N (the in-transit tail)"),
          ("DaysDispatchToStocked", "INTEGER", "N", "Non", "N", "03+04",
           "Lot receipt date - dispatch date; NULL while in transit"),
          ("etl_batch_id", "VARCHAR", "N", "", "N", "audit", "Carried from the ODS"),
          ("loaded_at", "TIMESTAMP", "N", "", "N", "audit", "Audit")],
         "ACCUMULATING SNAPSHOT: one row per line, UPDATED as its four milestones fill in "
         "(dispatch -> promised -> actual delivery -> stocked in the warehouse). In the baseline "
         "every line is Delivered, but 35 lines dispatched in Jan-2026 have no warehouse lot yet: "
         "they are the in-transit tail, and StockedDateKey = -1 for them."),

    Fact("FactInventoryReceipt",
         "One row per warehouse lot, on its receipt day (one WarehouseLotID = one received shipment line)",
         "Transaction", "WarehouseLotID",
         "By year on ReceiptDateKey", "Index on the 6 FKs; unique index on WarehouseLotID",
         "04_warehouse_data (the 964 receipt-day rows)", 964,
         [("ReceiptDateKey", "INTEGER", "Y", "", "N", "04", "FK DimDate [ROLE: ReceiptDate] = the lot's first SnapshotDate"),
          ("ExpiryDateKey", "INTEGER", "Y", "", "N", "04", "FK DimDate [ROLE: ExpiryDate]"),
          ("MedicineKey", "INTEGER", "Y", "", "N", "04", "FK DimMedicine, point-in-time on ReceiptDate"),
          ("WarehouseKey", "INTEGER", "Y", "", "N", "04", "FK DimWarehouse"),
          ("StorageZoneKey", "INTEGER", "Y", "", "N", "04", "FK DimStorageZone"),
          ("BatchKey", "INTEGER", "Y", "", "N", "04", "FK DimBatch"),
          ("WarehouseLotID", "VARCHAR", "N", "", "Y", "04", "[DEGENERATE.DIMENSION] PK"),
          ("InboundShipmentID", "VARCHAR", "N", "", "Y", "04", "[DEGENERATE.DIMENSION] lineage to 03"),
          ("InboundShipmentLineNumber", "INTEGER", "N", "", "Y", "04", "[DEGENERATE.DIMENSION] lineage to 03"),
          ("ReceivedQuantityPacks", "INTEGER", "N", "Fully", "N", "04", "The lot's opening size"),
          ("PutawayQuantityPacks", "INTEGER", "N", "Fully", "N", "04", ""),
          ("QuarantineQuantityPacksAtReceipt", "INTEGER", "N", "Fully", "N", "04", ""),
          ("DockToStockHours", "DECIMAL(8,2)", "N", "Non", "N", "04", "Receipt-day-only measure - AVG only"),
          ("DaysToExpiryAtReceipt", "INTEGER", "N", "Non", "N", "04", "Remaining shelf life on arrival"),
          ("ValueAtCostUSD", "DECIMAL(14,2)", "N", "Fully", "N", "04+02",
           "Received packs x DimBatch.CostPerReleasedPackUSD"),
          ("etl_batch_id", "VARCHAR", "N", "", "N", "audit", "Carried from the ODS"),
          ("loaded_at", "TIMESTAMP", "N", "", "N", "audit", "Audit")],
         "Splitting the receipt out of the daily snapshot is the fix for 04's shape: "
         "ReceivedQuantityPacks, PutawayQuantityPacks and DockToStockHours are populated on only "
         "964 of 112,184 rows (99.14% empty) because they are receipt-day-only. Keeping them on "
         "the snapshot fact would leave three of its columns almost entirely zero / NULL."),

    Fact("FactInventorySnapshot",
         "One row per warehouse LOT x SnapshotDate (one InventorySnapshotID). SPARSE: a lot enters "
         "on its delivery date and leaves when it is depleted",
         "Periodic snapshot (daily, sparse)", "InventorySnapshotID",
         "Monthly Parquet partitions on (Year, Month) of SnapshotDate",
         "Index on SnapshotDateKey, MedicineKey, WarehouseKey, BatchKey, ExpiryDateKey, "
         "StorageZoneKey, InventoryStatusKey",
         "04_warehouse_data", 112184,
         [("SnapshotDateKey", "INTEGER", "Y", "", "N", "04", "FK DimDate [ROLE: SnapshotDate]"),
          ("ExpiryDateKey", "INTEGER", "Y", "", "N", "04", "FK DimDate [ROLE: ExpiryDate] - needs DimDate to 2029"),
          ("MedicineKey", "INTEGER", "Y", "", "N", "04", "FK DimMedicine, point-in-time on SnapshotDate"),
          ("WarehouseKey", "INTEGER", "Y", "", "N", "04", "FK DimWarehouse"),
          ("StorageZoneKey", "INTEGER", "Y", "", "N", "04", "FK DimStorageZone"),
          ("BatchKey", "INTEGER", "Y", "", "N", "04", "FK DimBatch - traceability + cost per pack"),
          ("InventoryStatusKey", "INTEGER", "Y", "", "N", "04", "FK DimInventoryStatus (junk: the SOURCE flags)"),
          ("InventorySnapshotID", "VARCHAR", "N", "", "Y", "04", "[DEGENERATE.DIMENSION] PK, stops double loads"),
          ("WarehouseLotID", "VARCHAR", "N", "", "Y", "04", "[DEGENERATE.DIMENSION] the lot being counted"),
          ("InboundShipmentID", "VARCHAR", "N", "", "Y", "04", "[DEGENERATE.DIMENSION] lineage to 03"),
          ("InboundShipmentLineNumber", "INTEGER", "N", "", "Y", "04", "[DEGENERATE.DIMENSION] lineage to 03"),
          ("OpeningQuantityPacks", "INTEGER", "N", "Semi", "N", "04", "SEMI-ADDITIVE: never SUM across SnapshotDate"),
          ("ClosingQuantityPacks", "INTEGER", "N", "Semi", "N", "04", "SEMI-ADDITIVE: the on-hand measure"),
          ("AvailableQuantityPacks", "INTEGER", "N", "Semi", "N", "04", "SEMI-ADDITIVE"),
          ("ReservedQuantityPacks", "INTEGER", "N", "Semi", "N", "04", "SEMI-ADDITIVE"),
          ("QuarantineQuantityPacks", "INTEGER", "N", "Semi", "N", "04", "SEMI-ADDITIVE; the three sum to Closing"),
          ("PickedQuantityPacks", "INTEGER", "N", "Fully", "N", "04", "Daily flow - additive"),
          ("ShippedQuantityPacks", "INTEGER", "N", "Fully", "N", "04", "Daily flow - additive"),
          ("TransferInQuantityPacks", "INTEGER", "N", "Fully", "N", "04", "Daily flow - additive"),
          ("TransferOutQuantityPacks", "INTEGER", "N", "Fully", "N", "04", "Daily flow - additive"),
          ("DamagedQuantityPacks", "INTEGER", "N", "Fully", "N", "04", "Write-off - additive"),
          ("ExpiredQuantityPacks", "INTEGER", "N", "Fully", "N", "04",
           "Write-off - additive; only 16 non-zero rows in 3 years"),
          ("AdjustmentQuantityPacks", "INTEGER", "N", "Fully", "N", "04", "Additive, can be negative (218 rows)"),
          ("CycleCountVariancePacks", "INTEGER", "N", "Fully", "N", "04", "Additive, can be negative"),
          ("DepletionPacks", "INTEGER", "N", "Fully", "N", "derived",
           "= Opening - Closing; the days-of-cover input (D12)"),
          ("DaysToExpiry", "INTEGER", "N", "Non", "N", "04", "= BatchExpiryDate - SnapshotDate (112,184/112,184)"),
          ("ExpiryBucket", "VARCHAR", "N", "Non", "N", "derived",
           "Expired / 0-30 / 31-60 / 61-90 / >90, from config/ier_thresholds.yaml"),
          ("CostPerReleasedPackUSD", "DECIMAL(12,4)", "N", "Non", "N", "02",
           "Copied from DimBatch so the value is reproducible from the fact alone"),
          ("ValueAtCostUSD", "DECIMAL(14,2)", "N", "Semi", "N", "04+02",
           "= Closing x CostPerReleasedPackUSD (D6). SEMI-ADDITIVE"),
          ("OrderPickingAccuracyPct", "DECIMAL(6,3)", "N", "Non", "N", "04", "AVG only; 1.75% NULL"),
          ("AllocatedBinCapacityPacks", "INTEGER", "N", "Non", "N", "04",
           "The LOT's allocated bin capacity (constant per lot, 88 distinct values 4,300-15,700) "
           "- a utilisation denominator, never SUM"),
          ("LotsInStockSameWhMed", "INTEGER", "N", "Non", "N", "derived",
           "Lots with stock that day for this warehouse x medicine - the FEFO denominator"),
          ("FEFOApplicableFlag", "VARCHAR(1)", "N", "", "N", "derived",
           "Y only when >= 2 lots are in stock; FEFO is undefined otherwise (D7)"),
          ("FEFOViolationFlag", "VARCHAR(1)", "N", "", "N", "derived",
           "OUR measure: a later-expiry lot decreased while an earlier-expiry lot still had stock"),
          ("FEFOViolationPacks", "INTEGER", "N", "Fully", "N", "derived", "Packs drawn from the wrong lot - additive"),
          ("etl_batch_id", "VARCHAR", "N", "", "N", "audit", "Carried from the ODS"),
          ("loaded_at", "TIMESTAMP", "N", "", "N", "audit", "Audit")],
         "PERIODIC SNAPSHOT, and SPARSE: 112,184 rows = 964 lots x the days each lot was open "
         "(min 1, median 76.5, max 867 days), with no gaps inside a lot's life. A lot DISAPPEARS "
         "once depleted, so (a) stock may never be summed across SnapshotDate, and (b) a stockout "
         "is the ABSENCE of rows, which is why stockouts are detected in the DENSE agg_wh_med_day "
         "aggregate and not on this fact (D10). The source flags live in DimInventoryStatus; the "
         "four computed FEFO / expiry measures live here, under their own names."),
]

# =====================================================================
# 5. Validation rules (ier_10_validate.sql)
#    REJECT -> ods.rejected_rows ; WARN -> meta.dq_log
# =====================================================================
VALIDATION_RULES = [
    # 02 manufacturing  (B)
    ("B1", "02", "REJECT", "ManufacturingOrderID is empty"),
    ("B2", "02", "REJECT", "ProductionBatchID empty, or ManufacturingOrderID not unique in the batch"),
    ("B3", "02", "REJECT", "MedicineID empty or not in DimMedicine"),
    ("B4", "02", "REJECT", "OrderDate unparseable, before 2023-01-01, or after the run date"),
    ("B5", "02", "REJECT", "Planned / Actual / Rejected / Released quantity is NULL or negative"),
    ("B6", "02", "REJECT", "PlantID is empty"),
    ("B7", "02", "REJECT", "GTIN14 is not 14 digits after lpad"),
    ("B8", "02", "WARN", "TotalManufacturingCostUSD <> Labor + Material + Overhead (+-0.01). Holds 561/561 in the baseline"),
    ("B9", "02", "WARN", "ReleasedQty <> ActualQty - RejectedQty. 19 known baseline exceptions"),
    ("B10", "02", "WARN", "YieldPct <> 100 x Released / Actual (+-0.01). Holds 561/561"),
    ("B11", "02", "WARN", "DelayDays <> max(ActualCompletion - PlannedCompletion, 0). Holds 561/561"),
    ("B12", "02", "WARN", "ReleasedQuantityPacks = 0 but BatchStatus <> 'Rejected' (or the reverse). 5 legitimate rows"),
    ("B13", "02", "WARN", "ExpiryDate <= BatchReleaseDate, or the shelf life disagrees with the medicine's ShelfLifeMonths by more than 2 months"),
    ("B14", "02", "WARN", "CostPerReleasedPackUSD is NULL (the 5 QA-failed batches) - ValueAtCost falls back to 0 and is counted"),
    ("B15", "02", "WARN", "DelayReason / DeviationCategory held the literal string 'None' and was normalised to NULL (D8)"),
    # 03 delivery  (D)
    ("D1", "03", "REJECT", "ShipmentID empty, or ShipmentLineNumber not a positive integer"),
    ("D2", "03", "REJECT", "(ShipmentID, ShipmentLineNumber) is not unique"),
    ("D3", "03", "REJECT", "ManufacturingOrderID / ProductionBatchID empty or not present in 02 (orphan parent)"),
    ("D4", "03", "REJECT", "MedicineID empty or not in DimMedicine"),
    ("D5", "03", "REJECT", "DispatchDate unparseable / out of range, or ActualDeliveryDate < DispatchDate"),
    ("D6", "03", "REJECT", "ShippedQuantityPacks < 1, or Received / Damaged / Short negative"),
    ("D7", "03", "REJECT", "DestinationWarehouseID or OriginPlantID is empty"),
    ("D8", "03", "WARN", "OnTimeDeliveryFlag <> (ActualDelivery <= PromisedDelivery). Holds 999/999"),
    ("D9", "03", "WARN", "InFullDeliveryFlag <> (Short = 0 AND Damaged = 0). Holds 999/999"),
    ("D10", "03", "WARN", "OTIFFlag <> (OnTime = 'Y' AND InFull = 'Y'). Holds 999/999"),
    ("D11", "03", "WARN", "FreightCostPerPackUSD <> FreightCostUSD / ShippedQuantityPacks (+-0.0001). Holds 999/999"),
    ("D12", "03", "WARN", "Shipped <> Received + Short. 33 known baseline exceptions (damaged packs are counted differently)"),
    ("D13", "03", "WARN", "ReceivedQuantityPacks < DamagedQuantityPacks"),
    ("D14", "03", "WARN", "ColdChainRequiredFlag <> DimMedicine.ColdChainFlag. Holds 999/999"),
    ("D15", "03", "WARN", "SSCC18 / OriginPlantGLN / DestinationWarehouseGLN not 18 / 13 / 13 digits after lpad"),
    ("D16", "03", "WARN", "DeliveryExceptionReason held the literal string 'None' and was normalised to NULL (D8)"),
    # 04 warehouse  (W)
    ("W1", "04", "REJECT", "InventorySnapshotID empty or not unique"),
    ("W2", "04", "REJECT", "(WarehouseLotID, SnapshotDate) is not unique - the declared grain"),
    ("W3", "04", "REJECT", "SnapshotDate unparseable, before 2023-01-01, or after the run date"),
    ("W4", "04", "REJECT", "MedicineID empty or not in DimMedicine"),
    ("W5", "04", "REJECT", "WarehouseID empty, or (InboundShipmentID, InboundShipmentLineNumber) not present in 03"),
    ("W6", "04", "REJECT", "Any quantity negative except AdjustmentQuantityPacks and CycleCountVariancePacks"),
    ("W7", "04", "REJECT", "Closing <> Opening + Received + TransferIn + Adjustment - Shipped - TransferOut - Damaged - Expired. Holds 112,184/112,184"),
    ("W8", "04", "REJECT", "Available + Reserved + Quarantine <> Closing. Holds 112,184/112,184"),
    ("W9", "04", "REJECT", "DaysToExpiry <> BatchExpiryDate - SnapshotDate. Holds 112,184/112,184"),
    ("W10", "04", "WARN", "Opening(day) <> Closing(previous day) for the same lot. Holds for all 111,220 comparable pairs"),
    ("W11", "04", "WARN", "NearExpiryFlag = 'Y' but DaysToExpiry is NOT between 1 and 180. "
                          "The implication holds 5,316/5,316; the CONVERSE does not - 10 baseline rows "
                          "are in range and flagged 'N', so only the one-way rule is enforced"),
    ("W12", "04", "WARN", "StockoutFlag = 'Y' but NOT (Available = 0 AND Closing = 0). "
                          "The implication holds 541/541; the CONVERSE does not - 290 baseline rows "
                          "have Available = Closing = 0 and are flagged 'N'"),
    ("W17", "04", "WARN", "InventoryStatus disagrees with the profiled rule (Quarantine > 0 -> "
                          "'Quarantined'; else Closing = 0 -> 'Expired' if DaysToExpiry <= 0 else "
                          "'Depleted'; else DaysToExpiry 1..180 -> 'Near expiry'; else 'Available'). "
                          "Holds 112,184/112,184"),
    ("W18", "04", "WARN", "AllocatedBinCapacityPacks is not constant within a lot, or is smaller than "
                          "the lot's received quantity. Holds 964/964 lots"),
    ("W13", "04", "WARN", "BatchExpiryDate <> 02.ExpiryDate for the same ProductionBatchID. Holds 538/538"),
    ("W14", "04", "WARN", "BatchExpiryDate is not constant within a lot. 0 lots vary in the baseline"),
    ("W15", "04", "WARN", "StorageZoneID does not match WH<nnn>-{AMB|COLD}-<nn>, or StorageCondition disagrees with the zone type"),
    ("W16", "04", "WARN", "FEFOComplianceFlag = 'N' on a day when that warehouse x medicine held 0 or 1 lots (2,992 + 21 baseline rows) - FEFO is undefined there"),
]

# =====================================================================
# 6. Transform steps (one numbered SQL file per step, exactly like Phase 1)
# =====================================================================
TRANSFORM_STEPS = [
    ("ier_00_drop_legacy.sql", "STEP 0",
     "Drop only legacy objects INSIDE schema ier. Explicitly scoped so it can never reach sdi."),
    ("ier_01_create_schema.sql", "STEP 1",
     "CREATE SCHEMA ier; every dim/fact table (IF NOT EXISTS), the surrogate-key sequences, and "
     "the -1 Unknown member of every IER dimension."),
    ("ier_10_validate.sql", "STEP 2",
     "Validate + clean 02/03/04 straight from the ODS. REJECT rules quarantine the row to "
     "ods.rejected_rows; WARN rules load it and log a per-rule count to meta.dq_log. Normalises "
     "the literal 'None' to NULL, lpads GTIN14 / SSCC18 / GLNs, and builds stg._clean_mfg / "
     "_clean_delivery / _clean_warehouse plus stg._ier_recon."),
    ("ier_20_dim_date_extend.sql", "STEP 3a",
     "Extend the CONFORMED DimDate to 31 Dec of the greatest year found in ANY loaded date column, "
     "expiry dates included (2029). Inserts missing days only - ON CONFLICT DO NOTHING."),
    ("ier_21_dim_location_extend.sql", "STEP 3b",
     "Insert the warehouse City+State pairs from 03 into the CONFORMED DimLocation. New members "
     "only; existing LocationKeys unchanged."),
    ("ier_22_dim_warehouse.sql", "STEP 3c",
     "Build DimWarehouse from 03 (ID / GLN / Name / City / State) + 04 (capacity, zone counts); "
     "LocationKey looked up in DimLocation."),
    ("ier_23_dim_storage_zone.sql", "STEP 3d",
     "Build DimStorageZone (84 zones) from 04; parse ZoneType out of the ID; WarehouseKey outrigger."),
    ("ier_24_dim_plant.sql", "STEP 3e", "Build DimPlant from 02.PlantID + 03.OriginPlantGLN / OriginPlantName."),
    ("ier_25_dim_carrier.sql", "STEP 3f", "Build DimCarrier from 03."),
    ("ier_26_dim_batch.sql", "STEP 3g",
     "Build DimBatch from 02 (561 batches), including CostPerReleasedPackUSD and ShelfLifeDays."),
    ("ier_27_dim_junk.sql", "STEP 3h",
     "Build the three junk dimensions from OBSERVED combinations; 'None' becomes the 'N/A' member."),
    ("ier_28_conformed_copies.sql", "STEP 3i",
     "Copy the conformed DimDate / DimMedicine / DimLocation from sdi into ier, so mart_ier is a "
     "self-contained Power BI model (D1: copies, not views, because the SDI publish drops and "
     "recreates its own tables)."),
    ("ier_31_fact_manufacturing_batch.sql", "STEP 4a",
     "Load FactManufacturingBatch (append-only by ManufacturingOrderID): 5 date-role keys plus the "
     "point-in-time MedicineKey."),
    ("ier_32_fact_shipment_line.sql", "STEP 4b",
     "Load FactShipmentLine (append-only by ShipmentID + ShipmentLineNumber); compute the "
     "lead-time, delay and OTIF count measures."),
    ("ier_33_fact_inventory_receipt.sql", "STEP 4c",
     "Load FactInventoryReceipt from the 964 receipt-day rows of 04; ValueAtCost from DimBatch."),
    ("ier_34_fact_inventory_snapshot.sql", "STEP 4d",
     "Load FactInventorySnapshot (append-only by InventorySnapshotID); DepletionPacks, "
     "DaysToExpiry, ExpiryBucket and ValueAtCost."),
    ("ier_35_fefo_measures.sql", "STEP 4e",
     "Second pass over this batch's snapshot rows: LotsInStockSameWhMed, FEFOApplicableFlag, "
     "FEFOViolationFlag, FEFOViolationPacks - and the accumulating-snapshot update of "
     "FactShipmentLine.StockedDateKey / StockedFlag / DaysDispatchToStocked."),
    ("ier_40_tests.sql", "STEP 5",
     "Data tests -> stg._ier_test_results. The Airflow task fails the run if any test fails."),
    ("ier_50_aggregates.sql", "STEP 6",
     "Query layer: fact indexes + the four agg_ tables (dense day grain, near-expiry buckets, FEFO "
     "per warehouse-month, supply per month)."),
]

# =====================================================================
# 7. Tests (ier_40_tests.sql)
# =====================================================================
TESTS = [
    ("pk_unique_fact_manufacturing_batch", "ManufacturingOrderID is unique in FactManufacturingBatch"),
    ("pk_unique_fact_shipment_line", "(ShipmentID, ShipmentLineNumber) is unique in FactShipmentLine"),
    ("pk_unique_fact_inventory_receipt", "WarehouseLotID is unique in FactInventoryReceipt"),
    ("pk_unique_fact_inventory_snapshot", "InventorySnapshotID is unique in FactInventorySnapshot"),
    ("identity_closing_balance",
     "Closing = Opening + Received + TransferIn + Adjustment - Shipped - TransferOut - Damaged - Expired, on every fact row"),
    ("identity_available_reserved_quarantine", "Available + Reserved + Quarantine = Closing, on every fact row"),
    ("identity_days_to_expiry", "DaysToExpiry = DimDate(ExpiryDateKey) - DimDate(SnapshotDateKey), on every fact row"),
    ("identity_opening_equals_prev_closing",
     "Opening(day) = Closing(previous day) within a lot, for every comparable pair"),
    ("identity_near_expiry_flag",
     "NearExpiryFlag = 'Y' IMPLIES DaysToExpiry between 1 and 180 (the converse is false in the "
     "source: 10 baseline rows are in range but flagged 'N')"),
    ("identity_stockout_flag",
     "StockoutFlag = 'Y' IMPLIES Available = 0 AND Closing = 0 (the converse is false in the "
     "source: 290 baseline rows are at zero but flagged 'N')"),
    ("identity_inventory_status",
     "InventoryStatus matches the profiled precedence rule on every row (Quarantined > Expired > "
     "Depleted > Near expiry > Available)"),
    ("identity_total_manufacturing_cost", "TotalManufacturingCostUSD = Labor + Material + Overhead on every batch row"),
    ("identity_freight_cost_per_pack",
     "FreightCostPerPackUSD x ShippedQuantityPacks = FreightCostUSD on every shipment line"),
    ("pct_minus1_keys_under_1pct", "Every foreign key on every IER fact has < 1% -1 (Unknown) members"),
    ("datekey_in_dimdate",
     "Every date-role key on every IER fact exists in DimDate (this is what the extension to 2029 protects)"),
    ("single_medicine_version_per_fact_row",
     "No fact row matches more than one DimMedicine SCD2 version (the point-in-time join is unambiguous)"),
    ("reconcile_rows_mfg", "ODS 02 rows attempted - rejected = FactManufacturingBatch rows loaded"),
    ("reconcile_rows_delivery", "ODS 03 rows attempted - rejected = FactShipmentLine rows loaded"),
    ("reconcile_rows_warehouse", "ODS 04 rows attempted - rejected = FactInventorySnapshot rows loaded"),
    ("receipt_rows_equal_lot_count",
     "FactInventoryReceipt rows = COUNT(DISTINCT WarehouseLotID) in FactInventorySnapshot"),
    ("lot_to_shipment_line_is_1_to_1",
     "Every WarehouseLotID maps to exactly one (InboundShipmentID, InboundShipmentLineNumber) and vice versa"),
    ("dense_agg_has_no_gaps",
     "agg_wh_med_day has one row per warehouse x medicine x day between that pair's first and last stock day - no missing days"),
    ("fefo_applicable_days_consistent", "FEFOApplicableFlag = 'Y' exactly when LotsInStockSameWhMed >= 2"),
    ("ier_equals_mart_ier", "Every table in DuckDB schema ier has the same row count as its Postgres mart_ier copy"),
    ("sdi_regression_19_tests",
     "All 19 Phase-1 SDI tests still pass, and every sdi table still matches its mart copy row for row"),
]

# =====================================================================
# 8. Query layer: aggregates + the business questions they answer
# =====================================================================
AGGREGATES = [
    dict(name="agg_wh_med_day",
         grain="warehouse x medicine x day - DENSE (missing days filled with 0)",
         question="Which warehouse x medicine combinations are stocked out, at risk, healthy or "
                  "overstocked, and how have stockout days trended?",
         builds="A date spine from DimDate crossed with every warehouse x medicine pair that ever "
                "held stock (between that pair's own first and last stock day), LEFT JOINed to the "
                "sparse snapshot fact. OnHand = SUM(Closing) on that date; depletion = "
                "SUM(DepletionPacks); AvgDailyDepletion30 = trailing 30-day average (window "
                "function); DaysOfCover = OnHand / AvgDailyDepletion30; StockStatus from "
                "config/ier_thresholds.yaml.",
         columns="SnapshotDateKey, WarehouseKey, MedicineKey, OnHandPacks, AvailablePacks, "
                 "DepletionPacks, AvgDailyDepletion30, DaysOfCover, LotsInStock, ValueAtCostUSD, "
                 "StockoutFlag, StockStatus",
         timing="Timed against the equivalent base query over FactInventorySnapshot (which has to "
                "build the dense spine itself) - 5 reps each, logged to meta.query_log with mart='ier'."),
    dict(name="agg_near_expiry",
         grain="SnapshotDate x warehouse x medicine x expiry bucket",
         question="How many packs, and how much value at cost, sit within 30 / 60 / 90 days of "
                  "expiry in each warehouse right now?",
         builds="GROUP BY SnapshotDateKey, WarehouseKey, MedicineKey, ExpiryBucket over "
                "FactInventorySnapshot; SUM(ClosingQuantityPacks), SUM(ValueAtCostUSD), "
                "COUNT(DISTINCT WarehouseLotID).",
         columns="SnapshotDateKey, WarehouseKey, MedicineKey, ExpiryBucket, LotCount, Packs, ValueAtCostUSD",
         timing="Base = the same GROUP BY over the 112k-row fact with the CASE on DaysToExpiry; "
                "agg = the pre-aggregate. 5 reps each."),
    dict(name="agg_fefo_wh_month",
         grain="warehouse x month",
         question="Is FEFO being followed? The WMS says one thing and our own computed measure "
                  "says another - by how much?",
         builds="Two independent numerators: source compliance % = rows with "
                "FEFOComplianceFlag='Y' / all rows; computed compliance % = applicable days "
                "without a violation / APPLICABLE days only (FEFOApplicableFlag='Y'). The "
                "applicable-day count is published alongside, so the two are never compared on "
                "different denominators.",
         columns="Year, Month, WarehouseKey, SrcTotalDays, SrcCompliantDays, SrcCompliancePct, "
                 "ApplicableDays, ComputedViolationDays, ComputedCompliancePct, FEFOViolationPacks",
         timing="Base = both numerators computed from the fact; agg = the pre-aggregate. 5 reps each."),
    dict(name="agg_supply_month",
         grain="month x medicine x plant x destination warehouse",
         question="What is the replenishment pipeline: how many batches were released, how many "
                  "packs shipped, what share arrived on time and how long did they take?",
         builds="A manufacturing side (COUNT of released batches, SUM(ReleasedQuantityPacks), "
                "yield as SUM/SUM) joined to a delivery side (SUM(ShippedQuantityPacks), "
                "SUM(OnTimeCount)/COUNT(*), AVG(ActualLeadTimeDays), AVG(DelayDays), "
                "SUM(FreightCostUSD)) on month x medicine x plant.",
         columns="Year, Month, MedicineKey, PlantKey, WarehouseKey, BatchesReleased, ReleasedPacks, "
                 "ShippedPacks, ReceivedPacks, Lines, OnTimeLines, OnTimePct, AvgLeadTimeDays, "
                 "AvgDelayDays, FreightCostUSD",
         timing="Base = the two-fact join over FactManufacturingBatch + FactShipmentLine; agg = the "
                "pre-aggregate. 5 reps each."),
]

PARTITIONS = ("FactInventorySnapshot", "marts/partitions/ier/fact_inventory_snapshot",
              "PARTITION_BY (Year, Month) of SnapshotDate",
              "Benchmarked honestly like Phase 1: the same single-month on-hand query is timed "
              "against the indexed DuckDB table and against that month's Parquet partition, and "
              "both numbers are published even if Parquet is slower (on WSL/DrvFS it was ~3.5x "
              "slower in Phase 1 - a storage / selective-access choice, not a speed-up).")

# =====================================================================
# 9. Business requirements -> the fact / aggregate that answers each one
# =====================================================================
REQUIREMENTS = [
    ("R1", "On-hand stock and days of cover per warehouse x medicine, with stockout and overstock status",
     "agg_wh_med_day (dense) over FactInventorySnapshot", "Answered"),
    ("R2", "Stockout days per warehouse x medicine over time",
     "agg_wh_med_day - a stockout is the ABSENCE of lot rows, so it is only visible on the dense aggregate",
     "Answered"),
    ("R3", "Packs and USD value within 30 / 60 / 90 days of expiry, by warehouse and medicine",
     "agg_near_expiry over FactInventorySnapshot x DimBatch cost", "Answered"),
    ("R4", "Packs actually written off to expiry",
     "FactInventorySnapshot.ExpiredQuantityPacks - only 16 events in 3 years, so it is shown as a "
     "running total / event count, never a trend line",
     "Answered (sparse)"),
    ("R5", "FEFO compliance per warehouse and month, source-reported vs independently computed",
     "agg_fefo_wh_month", "Answered, with a stated disagreement"),
    ("R6", "Replenishment pipeline: batches released, packs shipped, on-time %, average lead time",
     "agg_supply_month over FactManufacturingBatch + FactShipmentLine", "Answered"),
    ("R7", "Manufacturing yield, rejection and deviation rates by plant and medicine",
     "FactManufacturingBatch + DimMfgStatus + DimPlant", "Answered"),
    ("R8", "Traceability: trace a pack in a warehouse back to its shipment, batch and plant",
     "FactInventorySnapshot -> degenerate InboundShipmentID -> FactShipmentLine -> DimBatch -> DimPlant",
     "Answered"),
    ("R9", "In-transit tail: lines delivered but not yet stocked",
     "FactShipmentLine.StockedFlag / StockedDateKey (the accumulating snapshot's 4th milestone)",
     "Answered"),
    ("R10", "Dock-to-stock time and receipt quality", "FactInventoryReceipt.DockToStockHours", "Answered"),
    ("R11", "Capacity utilisation per warehouse and zone",
     "FactInventorySnapshot.ClosingQuantityPacks / DimWarehouse.WarehouseTotalCapacityPacks (and "
     "the lot's AllocatedBinCapacityPacks)",
     "Answered as a proxy - there is no max-stock column anywhere in 04"),
    ("R12", "A true reorder point / safety-stock breach",
     "NOT ANSWERABLE from 02/03/04: neither a reorder point nor a safety-stock level exists in "
     "them. Days of cover is compared against the MEASURED median shipment lead time from 03 "
     "instead (D12).",
     "Substituted - stated as an assumption"),
    ("R13", "Cold-chain temperature excursions on a shipment or in a zone",
     "TemperatureExcursionFlag is constant 'N' in 03. Real excursions live in 07_iot_streaming_data.",
     "PHASE 3"),
    ("R14", "Inventory cover against actual pharmacy / hospital demand (not just warehouse depletion)",
     "Needs FactPharmacySales + FactHospitalDemand on the same calendar as the inventory "
     "snapshots; the two marts are 6 months apart today (D3).",
     "PHASE 4"),
    ("R15", "Demand forecasting / predicted stockouts",
     "Out of scope for a dimensional mart; it needs the SDI demand series aligned to IER dates.",
     "PHASE 4"),
]

# =====================================================================
# 10. Bus matrix / conformance
# =====================================================================
BUS_DIMS = ["DimDate", "DimMedicine", "DimLocation", "DimPharmacy", "DimHospital",
            "DimWarehouse", "DimStorageZone", "DimPlant", "DimCarrier", "DimBatch",
            "DimMfgStatus", "DimDeliveryStatus", "DimInventoryStatus"]

BUS_MATRIX = [
    ("Phase 1 - SDI", "FactPharmacySales",
     {"DimDate": "Y (SalesDate)", "DimMedicine": "Y", "DimLocation": "Y (via pharmacy)",
      "DimPharmacy": "Y"}),
    ("Phase 1 - SDI", "FactHospitalDemand",
     {"DimDate": "Y (DemandMonth)", "DimMedicine": "Y", "DimLocation": "Y (via hospital)",
      "DimHospital": "Y"}),
    ("Phase 2 - IER", "FactManufacturingBatch",
     {"DimDate": "Y (5 roles)", "DimMedicine": "Y", "DimPlant": "Y", "DimBatch": "Y",
      "DimMfgStatus": "Y"}),
    ("Phase 2 - IER", "FactShipmentLine",
     {"DimDate": "Y (4 roles)", "DimMedicine": "Y", "DimLocation": "Y (via warehouse)",
      "DimWarehouse": "Y", "DimPlant": "Y", "DimCarrier": "Y", "DimBatch": "Y",
      "DimDeliveryStatus": "Y"}),
    ("Phase 2 - IER", "FactInventoryReceipt",
     {"DimDate": "Y (2 roles)", "DimMedicine": "Y", "DimLocation": "Y (via warehouse)",
      "DimWarehouse": "Y", "DimStorageZone": "Y", "DimBatch": "Y"}),
    ("Phase 2 - IER", "FactInventorySnapshot",
     {"DimDate": "Y (2 roles)", "DimMedicine": "Y", "DimLocation": "Y (via warehouse)",
      "DimWarehouse": "Y", "DimStorageZone": "Y", "DimBatch": "Y",
      "DimInventoryStatus": "Y"}),
    ("Phase 3 - Cold chain (planned)", "FactSensorReading / FactColdChainExcursion",
     {"DimDate": "Y (EventTimestamp)", "DimMedicine": "Y", "DimLocation": "Y (via warehouse)",
      "DimWarehouse": "REUSE", "DimStorageZone": "REUSE", "DimCarrier": "REUSE",
      "DimBatch": "REUSE (via SSCC18)", "DimDeliveryStatus": "REUSE (breach denominator)"}),
]

CONFORMANCE_NOTES = [
    ("DimDate", "Conformed across all three phases. IER extends the range to 2029 (expiry dates); "
                "DateKey = YYYYMMDD so no existing key changes."),
    ("DimMedicine", "Conformed and SCD2. IER reuses it unchanged and joins point-in-time. NOTE: "
                    "Phase 3 will need StorageMinTempC / StorageMaxTempC / MaxHumidityPct, which "
                    "are in 01_master_data but NOT in the dimension today - left as an open issue "
                    "rather than changing a graded Phase-1 deliverable now."),
    ("DimLocation", "Conformed. IER inserts 4 new City+State members; existing keys unchanged."),
    ("DimWarehouse", "Built in Phase 2, CONFORMED for Phase 3 (07.WarehouseID)."),
    ("DimStorageZone", "Built in Phase 2, CONFORMED for Phase 3 (07.StorageZoneID)."),
    ("DimCarrier", "Built in Phase 2, CONFORMED for Phase 3 (asset / vehicle telemetry)."),
    ("DimBatch", "Built in Phase 2, CONFORMED for Phase 3 (SSCC18 -> shipment -> batch genealogy)."),
    ("DimPlant", "Built in Phase 2, CONFORMED for Phase 3 (shipment origin)."),
    ("DimPharmacy / DimHospital", "Phase 1 only; IER does not use them."),
    ("Junk dimensions", "Phase-local by design: DimMfgStatus and DimInventoryStatus are IER-only; "
                        "DimDeliveryStatus is shared forward to Phase 3 for the cold-chain denominator."),
]

# =====================================================================
# 11. Solvable dimensional queries (Star.Schema sheet)
# =====================================================================
SOLVABLE_QUERIES = [
    ("For each warehouse and medicine, how many days of cover are left today, and which "
     "combinations are stocked out or overstocked?",
     "Requirement R1 + R2. agg_wh_med_day (dense) from FactInventorySnapshot + DimWarehouse + "
     "DimMedicine + DimDate. Answers the replenishment question the sparse snapshot cannot: a "
     "stockout is a missing row, so the dense aggregate is what makes it visible."),
    ("How many packs, and how much value at batch cost, will expire in the next 30 / 60 / 90 days "
     "in each distribution centre?",
     "Requirement R3. agg_near_expiry from FactInventorySnapshot x DimBatch(CostPerReleasedPackUSD) "
     "+ DimWarehouse + DimDate (ExpiryDate role). 04 has no money column, so the batch-cost join "
     "is what turns packs into money - and the chosen cost basis is stated on the axis."),
    ("Per warehouse and month, what does the WMS say FEFO compliance is, and what does our own "
     "measure say on the days where FEFO is actually applicable?",
     "Requirement R5. agg_fefo_wh_month from FactInventorySnapshot (the source flag in "
     "DimInventoryStatus vs the computed FEFOViolationFlag) + DimWarehouse + DimDate. Shows the "
     "source flag is not reproducible and reports both numbers honestly."),
    ("Per month and medicine, how many batches were released, how many packs shipped, what share "
     "of lines arrived on time, and what was the average lead time from plant to warehouse?",
     "Requirement R6. agg_supply_month from FactManufacturingBatch + FactShipmentLine + DimPlant + "
     "DimWarehouse + DimMedicine + DimDate (BatchReleaseDate / DispatchDate roles). The "
     "replenishment view: it also supplies the measured median lead time that the days-of-cover "
     "risk threshold uses."),
]

# =====================================================================
# 12. Assumptions and open issues
# =====================================================================
ASSUMPTIONS = [
    ("A1 Storage layout",
     "The IER star lives in a NEW schema `ier` inside the SAME DuckDB file "
     "(marts/sdi_mart.duckdb) and is published to a NEW Postgres schema `mart_ier`. "
     "serving/publish_mart.py is parameterised with (duckdb_schema, pg_schema) and may only ever "
     "drop or replace tables inside its own target schema. SDI keeps publishing sdi -> mart with "
     "identical behaviour."),
    ("A2 Self-contained BI model",
     "COPIES of the conformed DimDate, DimMedicine and DimLocation are published into mart_ier - "
     "copies, not views, because the SDI publish drops and recreates its own tables."),
    ("A3 Value-at-risk cost basis",
     "Value at risk = packs x 02.CostPerReleasedPackUSD, joined through the production batch: the "
     "actual cost of those exact packs. The other two available bases give roughly 3x higher "
     "numbers (last baseline snapshot, 0-30 day bucket: $8,457 at batch cost, $9,126 at standard "
     "cost, $26,344 at wholesale price). Every chart axis says which basis is used. The 5 "
     "QA-failed batches have a NULL cost per pack; they never ship, so they never reach a lot."),
    ("A4 Stock is semi-additive",
     "Opening / Closing / Available / Reserved / Quarantine are SEMI-ADDITIVE: they may be summed "
     "across lots, warehouses and medicines on ONE SnapshotDate, never across dates. The daily "
     "flows (Picked, Shipped, TransferIn/Out, Damaged, Expired, Adjustment, Depletion) are fully "
     "additive."),
    ("A5 The snapshot is sparse",
     "A lot only has rows while it holds stock, so zero stock is the ABSENCE of a row. Stockouts, "
     "days of cover and the stock-status traffic light are therefore computed on a DENSE "
     "warehouse x medicine x day aggregate that fills missing days with 0."),
    ("A6 FEFO is reported twice, on purpose",
     "No rule reproduces the source FEFOComplianceFlag (the closest candidate flags 14,012 of the "
     "108,178 'Y' rows as violations and only 516 of the 4,006 'N' rows). The flag is therefore "
     "carried UNCHANGED as source-reported, and a separately named measure is computed: on a "
     "warehouse x medicine x day holding 2 or more lots, a violation is a later-expiry lot "
     "decreasing while an earlier-expiry lot still had stock. Days with 0 or 1 lots are 'not "
     "applicable' - neither compliant nor non-compliant - which is itself why the two disagree, "
     "since 2,992 of the 4,006 source 'N' rows fall on single-lot days."),
    ("A7 Near-expiry thresholds",
     "The source NearExpiryFlag is a flat 180 days for every medicine (it equals DaysToExpiry "
     "1..180 exactly) and is carried unchanged. Our dashboards use a finer 30/60/90-day cut on "
     "DaysToExpiry, defined once in config/ier_thresholds.yaml. The per-medicine policy value "
     "01.MinimumRemainingShelfLifeDays (180 or 270) is NOT used, because it is not on DimMedicine "
     "today."),
    ("A8 The stockout-risk threshold is measured, not guessed",
     "Days of cover = on-hand / trailing-30-day average daily depletion. 'At risk' means days of "
     "cover below the MEASURED median shipment lead time from 03 (computed at load time, not "
     "hard-coded); 'overstock' means days of cover above 90; anything in between is 'healthy'. All "
     "four numbers live in config/ier_thresholds.yaml."),
    ("A9 The literal string 'None'",
     "DelayReason (458 rows), DeviationCategory (442) and DeliveryExceptionReason (890) hold the "
     "four-character string 'None', not an empty cell. Validation normalises it to NULL and the "
     "junk dimensions show it as an explicit 'N/A' member, so 'None' never becomes a legitimate "
     "dimension value."),
    ("A10 Leading zeros",
     "GTIN14 (14), SSCC18 (18), OriginPlantGLN (13), DestinationWarehouseGLN (13) and WarehouseGLN "
     "(13) are TEXT everywhere and lpad-ed to full length in the transform. The ODS keeps every "
     "column as TEXT for exactly this reason."),
    ("A11 Each mart advances on its own calendar",
     "IER history ends 2025-12-31 (file 04) while SDI has already run five refreshes to 2026-05-31. "
     "The two IER demo refreshes are therefore 2026-01 and 2026-02, continuing IER's OWN data end. "
     "The two marts are deliberately not aligned in Milestone 3; aligning the calendars (and any "
     "cross-mart dashboard) is a Phase 4 job."),
    ("A12 Expected orphans are not errors",
     "5 manufacturing orders never ship (all QA-failed with 0 released packs) and 35 shipment lines "
     "have no warehouse lot (all dispatched in January 2026, after 04's last snapshot). Neither is "
     "rejected: the first is correct business behaviour, the second is the in-transit tail and is "
     "published as a measure."),
    ("A13 Plants have no location",
     "No city or state exists for a plant anywhere in 01/02/03, so DimPlant carries no LocationKey "
     "rather than 4 rows of Unknown."),
    ("A14 Partitioning is a storage choice",
     "Monthly Parquet partitions of FactInventorySnapshot are exported for storage and selective "
     "access, and benchmarked honestly against the indexed table - as in Phase 1, where Parquet "
     "measured slower on WSL/DrvFS. Query speed comes from the agg_ tables."),
    ("A15 One DuckDB writer",
     "The DuckDB file takes one writer at a time, so every task that writes to it (SDI and IER "
     "alike) runs in an Airflow pool `duckdb_writer` with a single slot."),
]

OPEN_ISSUES = [
    ("O1", "DimMedicine has no temperature or policy columns",
     "StorageMinTempC / StorageMaxTempC / MaxHumidityPct / ShelfLifeMonths / SafetyStockDays / "
     "MinimumRemainingShelfLifeDays exist in 01_master_data but not in DimMedicine. IER does not "
     "need them (A7 and A8 avoid them), but Phase 3 will. Adding them changes a conformed SCD2 "
     "dimension, the published Phase-1 mart and the graded Milestone-1 workbook, so the decision "
     "is deferred to Phase 3."),
    ("O2", "DimLocation grows when IER loads",
     "18 -> 22 members. Existing keys are untouched, but Phase-1 Power BI slicers will show 4 new "
     "cities with no sales. Flagged in the report as a deliberate conformed-dimension change."),
    ("O3", "StorageZoneKey on the snapshot fact is nearly degenerate",
     "A lot never changes zone in the baseline, so StorageZoneKey is constant per lot. It is kept "
     "on the fact anyway because Phase 3's sensor readings are at zone grain."),
    ("O4", "agg_wh_med_day is the largest new object",
     "335 of the 378 warehouse x medicine pairs ever appear and the calendar spans 1,074 days, so "
     "a full cross-join would be ~360k rows. It is therefore built per pair between that pair's "
     "OWN first and last stock day, which keeps it bounded (and is what the "
     "dense_agg_has_no_gaps test checks)."),
]

# =====================================================================
# 13. Transformation actions (Transform.OLTP sheet)
#     Explicit overrides keyed "Table.Column"; anything not listed here is
#     derived by tools/build_ier_dwh_excel.py from the column's name and role.
# =====================================================================
LPAD_COLUMNS = {"GTIN14": 14, "SSCC18": 18, "WarehouseGLN": 13, "PlantGLN": 13}

TRANSFORM_ACTIONS = {
    # --- conformed dims -------------------------------------------------
    "DimDate.FullDate": "Generate every day from 2023-01-01 to 31 Dec of the greatest year in ANY "
                        "loaded date column (expiry included -> 2029). Insert missing days only",
    "DimDate.DateKey": "Make from FullDate as YYYYMMDD (unchanged from Phase 1, so no key is re-mapped)",
    "DimDate.Day": "DAY(FullDate)",
    "DimDate.DayName": "Short weekday name, Mon .. Sun",
    "DimDate.Month": "MONTH(FullDate)",
    "DimDate.MonthName": "Short month name, Jan .. Dec",
    "DimDate.Quarter": "'Q' || QUARTER(FullDate)",
    "DimDate.Year": "YEAR(FullDate)",
    "DimMedicine.MedicineKey": "Reused from Phase 1 unchanged; resolved per fact by a point-in-time SCD2 join",
    "DimLocation.City": "Trim; UNION the 6 DestinationCity values from 03 into the Phase-1 list "
                        "(4 are new); existing LocationKeys unchanged",
    "DimLocation.State": "Trim DestinationState",
    "DimLocation.Country": "Rename DestinationCountryCode to Country",
    # --- DimWarehouse ---------------------------------------------------
    "DimWarehouse.WarehouseID": "DISTINCT DestinationWarehouseID from 03 (also WarehouseID in 04)",
    "DimWarehouse.WarehouseName": "DISTINCT DestinationWarehouseName from 03",
    "DimWarehouse.LocationKey": "Lookup DestinationCity + DestinationState in DimLocation",
    "DimWarehouse.WarehouseTotalCapacityPacks": "MAX(WarehouseTotalCapacityPacks) per warehouse from 04 "
                                                "(constant per warehouse)",
    "DimWarehouse.StorageZoneCount": "COUNT(DISTINCT StorageZoneID) per warehouse from 04",
    "DimWarehouse.ColdZoneCount": "COUNT(DISTINCT StorageZoneID) where StorageCondition = '2-8 C'",
    "DimWarehouse.ColdChainCapableFlag": "Y when ColdZoneCount > 0, else N",
    # --- DimStorageZone -------------------------------------------------
    "DimStorageZone.StorageZoneID": "DISTINCT StorageZoneID from 04",
    "DimStorageZone.WarehouseKey": "Lookup the WH<nnn> prefix of StorageZoneID in DimWarehouse",
    "DimStorageZone.ZoneType": "Parse the middle token of WH<nnn>-{AMB|COLD}-<nn>",
    # --- DimPlant / DimCarrier -----------------------------------------
    "DimPlant.PlantID": "DISTINCT PlantID from 02 (matches OriginPlantID in 03, all 4)",
    "DimPlant.PlantName": "OriginPlantName from 03, joined on OriginPlantID",
    "DimCarrier.CarrierID": "DISTINCT CarrierID from 03",
    "DimCarrier.CarrierName": "DISTINCT CarrierName from 03",
    # --- DimBatch -------------------------------------------------------
    "DimBatch.ProductionBatchID": "DISTINCT ProductionBatchID from 02 (561, one per order)",
    "DimBatch.ShelfLifeDays": "ExpiryDate - BatchReleaseDate",
    "DimBatch.CostPerReleasedPackUSD": "No change; NULL on the 5 QA-failed batches (WARN B14)",
    "DimBatch.PlantID": "No change (also embedded in ProductionBatchID as B<YY>-<PlantID>-<seq>)",
    # --- junk dims ------------------------------------------------------
    "DimMfgStatus.MfgStatusKey": "Auto increment over the DISTINCT OBSERVED combinations of the 8 flags",
    "DimDeliveryStatus.DeliveryStatusKey": "Auto increment over the DISTINCT OBSERVED combinations of the 10 flags",
    "DimInventoryStatus.InventoryStatusKey": "Auto increment over the DISTINCT OBSERVED combinations of the 6 flags",
    "DimMfgStatus.DeviationCategory": "Literal 'None' -> NULL -> 'N/A' member",
    "DimMfgStatus.DelayReason": "Literal 'None' -> NULL -> 'N/A' member",
    "DimDeliveryStatus.DeliveryExceptionReason": "Literal 'None' -> NULL -> 'N/A' member",
    # --- fact: manufacturing -------------------------------------------
    "FactManufacturingBatch.YieldPct": "Carried from 02; verified = 100 x Released / Actual (WARN B10)",
    "FactManufacturingBatch.ShelfLifeDays": "ExpiryDate - BatchReleaseDate",
    "FactManufacturingBatch.DelayDays": "Carried from 02; verified = max(ActualCompletion - PlannedCompletion, 0)",
    "FactManufacturingBatch.TotalManufacturingCostUSD": "Carried from 02; verified = Labor + Material + Overhead",
    # --- fact: shipment -------------------------------------------------
    "FactShipmentLine.PromisedLeadTimeDays": "PromisedDeliveryDate - DispatchDate",
    "FactShipmentLine.ActualLeadTimeDays": "ActualDeliveryDate - DispatchDate",
    "FactShipmentLine.DelayDays": "max(ActualDeliveryDate - PromisedDeliveryDate, 0)",
    "FactShipmentLine.OnTimeCount": "CASE OnTimeDeliveryFlag WHEN 'Y' THEN 1 ELSE 0 END",
    "FactShipmentLine.InFullCount": "CASE InFullDeliveryFlag WHEN 'Y' THEN 1 ELSE 0 END",
    "FactShipmentLine.OTIFCount": "CASE OTIFFlag WHEN 'Y' THEN 1 ELSE 0 END",
    "FactShipmentLine.StockedDateKey": "Milestone 4: the lot's first SnapshotDate in 04 for this "
                                       "(InboundShipmentID, LineNumber); -1 while in transit",
    "FactShipmentLine.StockedFlag": "Y when a warehouse lot exists for this line, else N",
    "FactShipmentLine.DaysDispatchToStocked": "Lot receipt date - DispatchDate; NULL while in transit",
    "FactShipmentLine.FreightCostPerPackUSD": "Carried from 03; verified = FreightCostUSD / ShippedQuantityPacks",
    # --- fact: receipt --------------------------------------------------
    "FactInventoryReceipt.ReceiptDateKey": "The lot's FIRST SnapshotDate -> YYYYMMDD (lag 0 from "
                                           "ActualDeliveryDate for all 964 baseline lots)",
    "FactInventoryReceipt.DaysToExpiryAtReceipt": "DaysToExpiry on the receipt row",
    "FactInventoryReceipt.ValueAtCostUSD": "ReceivedQuantityPacks x DimBatch.CostPerReleasedPackUSD",
    "FactInventoryReceipt.QuarantineQuantityPacksAtReceipt": "QuarantineQuantityPacks on the receipt row",
    # --- fact: snapshot -------------------------------------------------
    "FactInventorySnapshot.DepletionPacks": "OpeningQuantityPacks - ClosingQuantityPacks",
    "FactInventorySnapshot.DaysToExpiry": "Carried from 04; verified = BatchExpiryDate - SnapshotDate (REJECT W9)",
    "FactInventorySnapshot.ExpiryBucket": "CASE on DaysToExpiry: <=0 Expired, 1-30, 31-60, 61-90, >90 "
                                          "(bounds from config/ier_thresholds.yaml)",
    "FactInventorySnapshot.ValueAtCostUSD": "ClosingQuantityPacks x DimBatch.CostPerReleasedPackUSD "
                                            "(0 when the batch cost is NULL, counted by WARN B14)",
    "FactInventorySnapshot.CostPerReleasedPackUSD": "Copied from DimBatch via ProductionBatchID",
    "FactInventorySnapshot.LotsInStockSameWhMed": "COUNT of lots with Closing > 0 that day for the same "
                                                  "warehouse x medicine (window function)",
    "FactInventorySnapshot.FEFOApplicableFlag": "Y when LotsInStockSameWhMed >= 2, else N (FEFO is "
                                                "undefined on 0-1 lot days)",
    "FactInventorySnapshot.FEFOViolationFlag": "Y when this lot's stock decreased that day while an "
                                               "EARLIER-expiry lot of the same medicine in the same "
                                               "warehouse still had available stock",
    "FactInventorySnapshot.FEFOViolationPacks": "DepletionPacks on a violating row, else 0",
    "FactInventorySnapshot.AllocatedBinCapacityPacks": "Carried from 04. PROFILED: it is constant "
                                                      "per LOT, not per zone, so it stays on the "
                                                      "fact and is NOT a DimStorageZone attribute",
}
