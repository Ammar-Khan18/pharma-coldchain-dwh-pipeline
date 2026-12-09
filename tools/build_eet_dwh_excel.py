"""
build_eet_dwh_excel.py — generate Milestone 4 EET DWH design workbook.

Starts from the Milestone-3-Deliverables IER workbook (which already follows
the M1 SDI template) so EVERY style, column width, merged region, font and
border is inherited for free. Then overwrites cell VALUES with EET content.

Run:
    python tools/build_eet_dwh_excel.py

Output:
    Milestone-4-Deliverables/Milestone.4.EET.DWH.Excel.xlsx
"""
from __future__ import annotations

import shutil
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

REPO = Path(__file__).resolve().parents[1]
SRC  = REPO / "Milestone-3-Deliverables" / "Milestone.3.IER.DWH.Excel.xlsx"
DST  = REPO / "Milestone-4-Deliverables" / "Milestone.4.EET.DWH.Excel.xlsx"


def clear_sheet_body(ws, start_row: int, start_col: int = 1):
    """Blank out values from (start_row, start_col) to the sheet's extent."""
    for r in range(start_row, ws.max_row + 1):
        for c in range(start_col, ws.max_column + 1):
            cell = ws.cell(r, c)
            if isinstance(cell, MergedCell):
                continue
            cell.value = None


def put(ws, r: int, c: int, v):
    cell = ws.cell(r, c)
    if isinstance(cell, MergedCell):
        for mr in ws.merged_cells.ranges:
            if mr.min_row <= r <= mr.max_row and mr.min_col <= c <= mr.max_col:
                ws.cell(mr.min_row, mr.min_col).value = v
                return
        return
    cell.value = v


# ---------------------------------------------------------------------------
# Business.Req.XRay — same rows, EET content
# ---------------------------------------------------------------------------
BRQ = {
    (1, 1): "X-Ray of Business Requirements to build the DWH",
    (1, 7): "Zainab Irfan Ansari - 29091 \nAmmar Khan - 29296\nSumaiya Batool - 29295",
    (2, 1): "Name of business domain of DWH",
    (2, 3): (
        "Pharmaceutical cold chain, for end-to-end traceability and "
        "regulatory-grade monitoring of temperature-controlled medicines "
        "from plant dispatch through warehouse storage to pharmacy receipt."
    ),
    (3, 1): "Name of business process within the domain",
    (3, 3): (
        "Cold-chain integrity monitoring: each shipment and warehouse zone "
        "is instrumented with an IoT sensor that reports temperature, "
        "humidity, shock and GPS; the stream is validated against the "
        "allowed range of the medicine(s) it is protecting, excursions are "
        "flagged into alert episodes, and carrier On-Time-In-Full plus "
        "freight-cost efficiency are tracked beside the cold-chain story."
    ),
    (4, 1): "How does this business process run? (show ur knowledge and understanding) ",
    (4, 3): (
        "A shipment leaves the plant with a GPS multi-sensor logger strapped "
        "to the container; the logger emits a reading every few minutes "
        "to hours. At the warehouse, each storage zone (Ambient 15-25 C or "
        "Cold 2-8 C) is monitored by a permanently-installed temperature-"
        "humidity logger. Readings land on an MQTT topic and flow through "
        "a micro-batch pipeline every 1-2 minutes. The pipeline compares "
        "each reading to the strictest allowed range of the medicines "
        "co-located with the sensor (per-medicine range from DimMedicine, "
        "tightened when a zone holds multiple SKUs). Breaches are chained "
        "into excursion episodes with duration and peak deviation. "
        "Hourly thermal-exposure and MKT (Mean Kinetic Temperature) are "
        "computed per device x hour. At the shipment level, "
        "ActualDeliveryDate vs PromisedDeliveryDate drives On-Time; "
        "received vs shipped quantities drive In-Full; the two combine "
        "into OTIF, and FreightCostUSD / ShippedQuantityPacks gives cost "
        "per pack. QA/RA, cold-chain compliance, logistics and procurement "
        "consume the resulting dashboards."
    ),
    (5, 1): "List of Stakeholders who will use the DWH",
    (5, 3): (
        "Executives:\nCOO\nCFO\nVP Supply Chain\nHead of Quality (QA/RA)\n"
        "Chief Compliance Officer\nSupporting users: cold-chain compliance "
        "officers, distribution-centre managers, logistics planners, "
        "carrier-performance analysts, recall coordinators."
    ),
    (6, 1): "How are your competitors faring?\n(those with and without DWH) ",
    (6, 3): (
        "With DWH:\n Pfizer - end-to-end cold-chain visibility (BioNTech "
        "COVID-19 vaccine): temperature every 5 minutes along the entire "
        "route, zero reported product loss on routes it covered.\n Merck "
        "KGaA - SAP-based cold-chain analytics; cites a double-digit "
        "reduction in excursion-related write-offs after consolidating "
        "sensor data across warehouses.\n UPS Healthcare / Marken - "
        "carrier dashboards on OTIF and freight cost per kg across lanes.\n"
        "Without DWH:\n Smaller distributors rely on paper temperature "
        "charts or vendor portals; excursions are found weeks later, after "
        "a product has already been dispensed, and recalls are per-shipment "
        "rather than per-lot."
    ),
    (7, 1): "List and Summarize Case Studies with Successful DWH solutions",
    (7, 3): (
        "Pfizer BioNTech COVID-19 vaccine (2020-2021): sensor-every-5-min "
        "cold-chain analytics on routes from Puurs/Kalamazoo to the point "
        "of use; the public story is zero vaccine loss attributable to "
        "temperature excursions on monitored routes.\n"
        "Takeaway: the alert episode, not the individual reading, is the "
        "right grain for action; a single out-of-range reading can be "
        "sensor noise, a 20-minute run is a quarantine candidate.\n"
        "McKesson (regulatory compliance, DSCSA): lot-level traceability "
        "across the US distribution network.\n"
        "Takeaway: tie sensor readings to the LOT they are protecting, "
        "not just the zone - so a recall traces excursion -> lot -> "
        "shipments -> pharmacies that sold it.\n"
        "Marken (clinical-trial logistics): carrier OTIF scorecard beside "
        "excursion counts per lane.\n"
        "Takeaway: OTIF and cold-chain live on the same dashboard; a "
        "carrier that delivers on time but with excursions is not better "
        "than one that is late."
    ),
    (8, 1): (
        "What are the analytical (OLAP) requirements that the stakeholders "
        "expect the DWH to fulfill?\n\n[One team member can become a "
        "stakeholder temporarily]"
    ),
    (8, 3): (
        "1. Live excursion heatmap - warehouse zones\n"
        "   - Minutes out of allowed temperature range per zone x hour\n"
        "   - Minutes out of allowed humidity range per zone x hour\n"
        "   - Readings count and peak deviation per cell (colour scale)\n"
        "2. Live excursion heatmap - in-transit vehicles\n"
        "   - Minutes out of range per vehicle x hour, same for humidity\n"
        "   - Last known GPS location of a vehicle currently in breach\n"
        "3. Carrier OTIF and freight cost efficiency\n"
        "   - On-Time %, In-Full %, OTIF % by carrier by month\n"
        "   - Freight cost per pack and per mile by carrier and lane\n"
        "   - Scatter: cost per pack vs OTIF (cheap-and-reliable corner)\n"
        "4. Batch traceability and cold-chain integrity\n"
        "   - Pick a lot/batch: its journey (plant -> shipments -> zones "
        "-> pharmacies)\n"
        "   - Temperature line with the allowed band and the excursions\n"
        "   - MKT (Mean Kinetic Temperature) for the lot's life\n"
        "   - Status: Compliant / At risk / Quarantine candidate\n"
        "5. Streaming ingestion health (DE dashboard, graded separately)\n"
        "   - Throughput (events/sec) as a line over time\n"
        "   - End-to-end latency (db_insert_ts - source_ts): avg / p95 / max\n"
        "   - Malformed / dropped record count with reasons\n"
        "6. Recall-impact preview (Phase 4 constellation)\n"
        "   - From an excursion episode: affected lot -> pharmacies that "
        "sold it (via 05 lineage)"
    ),
    (9, 1): (
        "Use AI to find out more and list all standard analytical "
        "requirements which were not specified by stakeholders"
    ),
    (9, 3): (
        "1. Mean Kinetic Temperature (MKT) per lot's life - the FDA/WHO "
        "standard for cumulative thermal exposure (Arrhenius formula, "
        "dH/R = 10,000 K).\n"
        "2. Degree-minutes of exposure: integral of (reading - max_allowed) "
        "over the time the reading was out of range.\n"
        "3. Door-open events per zone per day: a proxy for operational "
        "discipline.\n"
        "4. Battery-level and signal-strength health per device: a "
        "pre-emptive maintenance signal.\n"
        "5. Lot monitoring coverage - which lots had NO sensor coverage "
        "on which days (factless coverage fact).\n"
        "6. Late-arrival rate (DataLatencySeconds p95) per source stream - "
        "a measure of pipeline health, not product health.\n"
        "7. Shock events > 2 g per shipment - damage root-cause signal.\n"
        "8. Carrier lane volatility - OTIF std dev per month, not just "
        "mean."
    ),
    (10, 1): (
        "From your searches above, extract all KPIs related to business "
        "requirements and global trends \n(use standard/global KPI names)"
    ),
    (10, 3): (
        "Temperature Excursion Count, Excursion Duration (minutes), Degrees "
        "Outside Range, Degree-Minutes Exposure, Mean Kinetic Temperature "
        "(MKT, C), % Time in Range (TIR), Humidity Excursion Count, "
        "Door-Open Events, Shock Events > 2g, On-Time Delivery %, "
        "In-Full Delivery %, OTIF %, Freight Cost per Pack (USD), "
        "Freight Cost per Mile (USD), Lot Coverage % (sensor-monitored "
        "lot-days / all lot-days), Stream Throughput (events/sec), "
        "Stream Latency (sec, p95), Dropped Record Count, Alert Severity "
        "(Normal / Warning / Critical), Readings Validity %, Device "
        "Battery %, Device Signal (dBm)."
    ),
    (11, 1): "The reason I am building the DWH:",
    (11, 3): (
        "We are building an End-to-End Traceability (EET) cold-chain data "
        "mart so compliance, operations and logistics can see, in one "
        "place and in near-real-time, every temperature and humidity "
        "excursion across the six distribution centres and every in-transit "
        "shipment, tied to the lot and medicine it affects; carrier "
        "On-Time-In-Full against freight cost efficiency; and the full "
        "lineage from excursion to the pharmacies that received the "
        "affected lot - so a regulator can be answered in minutes, not "
        "weeks."
    ),
}


# ---------------------------------------------------------------------------
# OLTP.XRay — tables to extract into the EET dims
# ---------------------------------------------------------------------------
# One list of rows. Each row: (col1_sno, col2_table, col3_dim, col4_attr, col5_fact, col6_comment)
# Uses sections headed by the OLTP source table.
OLTP_ROWS = [
    # Header rows (preserved from template)
    None,  # row 1: title (kept)
    None,  # row 2
    None,  # row 3
    # Row 4 header (kept as-is in template)
    None,
    # ---- 07_iot_streaming_data -> DimDevice ----
    (1, "07_iot_streaming_data", "DimDevice",   "DeviceID",         None, "[NaturalKey] 891 devices (867 shipment GPS loggers + 24 zone temp-hum loggers)"),
    (None, None, None, "DeviceType",       None, "'Multi-sensor GPS logger' or 'Temperature-humidity logger'"),
    (None, None, None, "AssetType",        None, "'Shipment' or 'WarehouseZone' - what the device monitors"),
    (None, None, None, "StorageMinTempC",  None, "Calibrated low for zone devices; the medicine min for shipment devices"),
    (None, None, None, "StorageMaxTempC",  None, "Calibrated high for zone devices; the medicine max for shipment devices"),
    (None, None, None, "MaxHumidityPct",   None, "Max allowed humidity"),
    (None, None, None, "BatteryLevelPct",  None, "Latest battery - a device-health attribute (snapshot at latest reading)"),
    (None, None, None, "SignalStrengthDbm",None, "Latest signal strength (snapshot)"),
    (None, None, "DimZone",   "StorageZoneID",    None, "[NaturalKey] 24 zones (6 warehouses x 2 AMB + 2 COLD)"),
    (None, None, None, "WarehouseID",      None, "FK to DimWarehouse"),
    (None, None, None, "ZoneCode",         None, "AMB-01, AMB-02, COLD-01, COLD-02"),
    (None, None, None, "StorageCondition", None, "Derived: AMB -> '15-25 C', COLD -> '2-8 C'"),
    (None, None, None, "ZoneType",         None, "'Ambient' or 'Cold-chain'"),
    (None, None, "DimTime",   "TimeKey",          None, "NEW conformed dim - 1440 members (00:00 - 23:59)"),
    (None, None, None, "HourOfDay",        None, "0-23"),
    (None, None, None, "MinuteOfHour",     None, "0-59"),
    (None, None, "DimReadingQuality (junk)", "ReadingQuality", None, "'Valid' / 'Suspect'"),
    (None, None, None, "AlertSeverity",    None, "'Normal' / 'Warning' / 'Critical'"),
    (None, None, None, "DoorOpenFlag",     None, "Y/N"),
    (None, None, None, "LateArrivalFlag",  None, "Y/N - from DataLatencySeconds > threshold"),
    (None, None, "DimBreachKind (junk)", "BreachKind", None, "None / TempLow / TempHigh / Humidity / TempAndHumidity"),
    (None, None, "(facts)", None, "SensorReadingID",        "[DD] degenerate dim on FactSensorReading"),
    (None, None, None, None, "TemperatureC",           "[PRIMARY.FACT] non-additive"),
    (None, None, None, None, "RelativeHumidityPct",    "Non-additive"),
    (None, None, None, None, "ShockG",                 "Non-additive, max per episode"),
    (None, None, None, None, "Latitude / Longitude",    "Non-additive (semi-additive by time)"),
    (None, None, None, None, "DegreesOutsideRange",    "Signed; 0 when in-range"),
    (None, None, None, None, "LatencySeconds",         "db_insert_ts - EventTimestampUTC; pipeline health"),
    (None, None, None, None, "BreachFlag_Src / BreachFlag_Computed", "Both kept (like IER FEFO)"),
    # ---- 03_manufacturer_delivery_data (reused from IER, extended for OTIF/freight) ----
    (2, "03_manufacturer_delivery_data", "DimVehicle (NEW)", "ShipmentID", None, "[NaturalKey] 1 vehicle per shipment (867 instrumented of 999)"),
    (None, None, None, "CarrierID",        None, "FK to DimCarrier (reused from IER)"),
    (None, None, None, "TransportMode",    None, "'Road' / 'Air' / 'Refrigerated road'"),
    (None, None, None, "ColdChainRequiredFlag", None, "Y/N from 03"),
    (None, None, None, "OriginPlantID",    None, "FK to DimPlant (reused from IER)"),
    (None, None, None, "DestinationWarehouseID", None, "FK to DimWarehouse"),
    (None, None, None, "DistanceMiles",    None, "Lane distance; non-additive"),
    (None, None, "DimCarrier (reused)", "CarrierID", None, "Reused from mart_ier.DimCarrier - no new members"),
    (None, None, "FactShipmentLine (reused; EXTENDED with OTIF columns)", None, None, "Already in IER; EET adds OTIF_OnTime_Src, OTIF_InFull_Src, OTIF_Overall_Src, OTIF_OnTime_Computed, OTIF_InFull_Computed, OTIF_Overall_Computed, FreightCostPerPack, FreightCostPerMile on a view v_eet_shipment_otif over the IER fact"),
    (None, None, "(facts)", None, "FreightCostUSD", "[PRIMARY.FACT] additive"),
    (None, None, None, None, "FreightCostPerPackUSD", "Non-additive (unit cost); source and recomputed"),
    (None, None, None, None, "OnTimeDeliveryFlag", "Y/N - source"),
    (None, None, None, None, "InFullDeliveryFlag", "Y/N - source"),
    (None, None, None, None, "OTIFFlag", "Y/N - source"),
    (None, None, None, None, "DistanceMiles", "Non-additive; the lane length"),
    # ---- 04_warehouse_data (lot <-> zone <-> medicine linkage) ----
    (3, "04_warehouse_data", "DimLot (reused)", "WarehouseLotID", None, "Reused from IER FactInventorySnapshot grain; EET joins via (WarehouseID, StorageZoneID, SnapshotDate) to assign a sensor reading's lot"),
    (None, None, "FactLotMonitoring (NEW, factless)", None, None, "Grain = one (lot x device x day). Measures: coverage flag, readings_count. Enables 'lots with NO sensor coverage' queries"),
    # ---- 01_master_data (medicine allowed ranges - already present, reused) ----
    (4, "01_master_data", "DimMedicine (reused)", "StorageMinTempC", None, "Already on mart_ier.DimMedicine; EET recomputes breach from it (strictest when zone mixed)"),
    (None, None, None, "StorageMaxTempC", None, "Already present"),
    (None, None, None, "MaxHumidityPct", None, "Already present"),
    # ---- 05_pharmacy_sales_data (Phase-4 preview only) ----
    (5, "05_pharmacy_sales_data", "(Phase-4 preview)", "WarehouseLotID, ProductionBatchID, SourceWarehouseID", None, "100 % of 500,000 sales rows carry full lineage; feeds v_eet_recall_impact for the Phase-4 constellation"),
]


# ---------------------------------------------------------------------------
# Transform.OLTP — attribute-by-attribute transformation, same shape as M3
# ---------------------------------------------------------------------------
# Columns: Sno | Attrb.Name | DimTable Name | Data.Type | Transformation Action | (col6 free) | Comments
TRANSFORM_ROWS = [
    (1,  "DateKey",              "DimDate (reused)",    "INTEGER", "Reuse mart_ier.DimDate; EET adds no new members (reading dates fall within 2023-01-01..2029-12-31 already covered)",                    "", "Surrogate; -1 = Unknown"),
    (2,  "TimeKey",               "DimTime (NEW, conformed)", "INTEGER", "HH*60+MM (0..1439). Seeded once from a cross-join of hours and minutes",                                                     "", "NEW conformed dim; role-played as ReadingTimeKey"),
    (3,  "MedicineKey",           "DimMedicine (reused)","INTEGER", "Reuse mart_ier.DimMedicine; no new members. StorageMinTempC/MaxTempC/MaxHumidityPct already present",                                 "", "Range already on the dim"),
    (4,  "WarehouseKey",          "DimWarehouse (reused)","INTEGER","Reuse mart_ier.DimWarehouse unchanged",                                                                                             "", "6 members"),
    (5,  "ZoneKey",               "DimZone (NEW)",       "INTEGER", "NaturalKey = WarehouseID||'-'||StorageZoneID. Seed from DISTINCT (WarehouseID, StorageZoneID) in ods.iot_readings where AssetType='WarehouseZone'", "", "24 members fixed; SCD1"),
    (6,  "DeviceKey",             "DimDevice (NEW)",     "INTEGER", "NaturalKey = DeviceID. 891 members. BatteryLevelPct/SignalStrengthDbm are snapshot-at-latest attributes refreshed every transform run", "", "SCD1 (profiling: 0 devices change calibration)"),
    (7,  "VehicleKey",            "DimVehicle (NEW)",    "INTEGER", "NaturalKey = ShipmentID. 867 members (one vehicle per instrumented shipment). Non-instrumented shipments get -2 'Not monitored' key", "", "SCD1"),
    (8,  "LotKey",                "DimLot (reused from IER)", "INTEGER", "Reuse IER's DimLot built in ier_28; zone+day mapping via ods.warehouse",                                                           "", "Many-to-many expanded in FactLotMonitoring"),
    (9,  "CarrierKey",            "DimCarrier (reused)", "INTEGER", "Reuse mart_ier.DimCarrier unchanged",                                                                                                "", "5 members"),
    (10, "ReadingQualityKey",     "DimReadingQuality (junk)", "INTEGER", "Cartesian product of (ReadingQuality) x (AlertSeverity) x (DoorOpenFlag) x (LateArrivalFlag) = 2x3x2x2 = 24 rows seeded",       "", "Junk dim keeps the fact narrow"),
    (11, "BreachKindKey",         "DimBreachKind (junk)", "INTEGER", "Computed from TemperatureC vs (min,max) and RelativeHumidityPct vs MaxHumidityPct: None / TempLow / TempHigh / Humidity / TempAndHumidity", "", "5 members"),
    (12, "SensorReadingID",       "FactSensorReading (DD)", "TEXT", "Degenerate dim; the PK of 07",                                                                                                      "", "293,425 baseline + stream growth"),
    (13, "TemperatureC",          "FactSensorReading",   "NUMERIC(6,2)", "CAST(TemperatureC AS NUMERIC); reject if TRY_CAST fails or outside [-80, 80]",                                                  "", "Non-additive measure"),
    (14, "RelativeHumidityPct",   "FactSensorReading",   "NUMERIC(5,2)", "CAST; reject if outside [0, 100]",                                                                                             "", "Non-additive"),
    (15, "ShockG",                "FactSensorReading",   "NUMERIC(5,3)", "CAST; reject if negative",                                                                                                     "", "Non-additive; max per episode"),
    (16, "DegreesOutsideRange",   "FactSensorReading",   "NUMERIC(6,2)", "CASE WHEN T>Max THEN T-Max WHEN T<Min THEN T-Min ELSE 0 END (signed; positive = too hot)",                                     "", "Computed; feeds degree-minutes"),
    (17, "BreachFlag_Src",        "FactSensorReading",   "CHAR(1)",      "From ThresholdBreachFlag",                                                                                                     "", "Source flag preserved"),
    (18, "BreachFlag_Computed",   "FactSensorReading",   "CHAR(1)",      "From DegreesOutsideRange != 0 OR RelativeHumidityPct > MaxHumidityPct (strictest range when zone mixed)",                       "", "Recomputed; may disagree at zone mix"),
    (19, "LatencySeconds",        "FactSensorReading",   "NUMERIC(10,3)","db_insert_ts - EventTimestampUTC (pipeline health, non-additive)",                                                             "", "Feeds stream_log too"),
    (20, "Latitude / Longitude",  "FactSensorReading",   "NUMERIC(9,5)", "CAST; reject if lat outside [-90,90] or lng outside [-180,180]",                                                               "", "For in-transit map"),
    (21, "DeviceKey+DateKey+HourKey -> aggregate", "FactThermalExposureHourly", "composite", "Aggregate of FactSensorReading by (DeviceKey, VehicleKey/ZoneKey, DateKey, HourOfDay)",                       "", "Periodic snapshot; grain = device x hour"),
    (22, "ReadingsCount",         "FactThermalExposureHourly", "INTEGER", "count(*)",                                                                                                                     "", "Additive"),
    (23, "MinTempC / MaxTempC / AvgTempC", "FactThermalExposureHourly", "NUMERIC(6,2)", "Aggregates",                                                                                                   "", "Min/Max semi-additive; avg non-additive"),
    (24, "MinutesOutOfRange",     "FactThermalExposureHourly", "INTEGER", "sum(60.0 / NULLIF(readings_in_hour,0)) over rows where BreachFlag_Computed='Y'",                                              "", "Additive"),
    (25, "DegreeMinutes",         "FactThermalExposureHourly", "NUMERIC(10,2)", "sum(|DegreesOutsideRange| * (60.0/NULLIF(readings_in_hour,0)))",                                                        "", "Additive; integral of excursion"),
    (26, "MKT_C (Mean Kinetic Temperature)", "FactThermalExposureHourly", "NUMERIC(6,2)", "Pharma-standard formula with dH/R = 10,000 K: MKT = -(dH/R) / ln( sum(exp(-dH/(R*(T+273.15)))) / N )",         "", "Non-additive; rolls up via re-computation (document formula)"),
    (27, "Excursion episode detection", "FactExcursion", "n/a",       "Within each DeviceKey, order by EventTimestampUTC and mark a new episode when BreachFlag_Computed flips N->Y; group consecutive Y rows into one episode",  "", "Window function; also closes an open episode on refresh end"),
    (28, "EpisodeStart / EpisodeEnd / DurationMinutes", "FactExcursion", "NUMERIC(10,2)", "min/max EventTimestampUTC per episode; duration = epoch_diff / 60",                                            "", "Event fact (accumulating-snapshot-style)"),
    (29, "PeakDeviationC",        "FactExcursion",       "NUMERIC(6,2)", "max(abs(DegreesOutsideRange)) in the episode",                                                                                 "", "Non-additive"),
    (30, "SeverityBand",          "FactExcursion",       "TEXT",          "Minor if duration<=15 min; Major if <=60 min; Critical otherwise (tunable in config/eet_thresholds.yaml)",                     "", "Business rule"),
    (31, "AlertedFlag",           "FactExcursion",       "CHAR(1)",      "Y if SeverityBand in ('Major','Critical')",                                                                                     "", "For an alert feed"),
    (32, "FactLotMonitoring (factless)", "FactLotMonitoring", "composite","Grain = (LotKey, DeviceKey, DateKey). Rows are the CROSS of lot-days and devices that could cover them; CoverageFlag Y when a reading linked the two that day", "", "Lets 'lots without coverage' be queried"),
    (33, "OTIF_OnTime_Src / _Computed", "FactShipmentLine (EXT)", "CHAR(1)", "Src from 03.OnTimeDeliveryFlag; Computed = (ActualDeliveryDate <= PromisedDeliveryDate)",                                   "", "View v_eet_shipment_otif on the IER fact"),
    (34, "OTIF_InFull_Src / _Computed", "FactShipmentLine (EXT)", "CHAR(1)", "Src from 03.InFullDeliveryFlag; Computed = (Shipped=Received AND Short=0 AND Damaged=0)",                                  "", "Same view"),
    (35, "FreightCostPerMile",    "FactShipmentLine (EXT)", "NUMERIC(10,4)", "FreightCostUSD / NULLIF(DistanceMiles,0)",                                                                                 "", "Non-additive"),
    (36, "Rejected rows handling", "ods.rejected_rows",  "n/a",           "Any row failing a validate check is inserted into ods.rejected_rows with rule_id (R1..R12) and rejected_reason; subsequent runs skip rows already there (natural key + etl_batch_id of the ingest batch)", "", "Following M3 P27 fix"),
    (37, "Data latency metric",   "meta.stream_log",    "n/a",           "Each micro-batch logs events_received/inserted/dropped, throughput_eps, avg/p95/max latency_sec",                                 "", "Powers Grafana Streaming dashboard"),
]


# ---------------------------------------------------------------------------
# Dim.Tables — per-dim specification
# ---------------------------------------------------------------------------
DIM_SECTIONS = [
    ("DimDate (CONFORMED, reused unchanged)", [
        ("Primary/Surrogate Key:", "DateKey (YYYYMMDD)"),
        ("Natural Key:", "FullDate (DATE)"),
        ("Attributes:", "FullDate, Year, Quarter, Month, MonthName, Day, DayOfWeek, DayName, IsWeekend, IsMonthEnd (every column already in mart_ier.DimDate)"),
        ("Grain:", "One row per calendar day"),
        ("Rows:", "~2,558 (01 Jan 2023 - 31 Dec 2029; unchanged from IER)"),
        ("SCD:", "Type 0 - date dim never changes"),
        ("Role-playing:", "ReadingDate, DispatchDate, PromisedDeliveryDate, ActualDeliveryDate, EpisodeStartDate, EpisodeEndDate"),
        ("Unknown member:", "DateKey=-1"),
    ]),
    ("DimTime (CONFORMED, NEW)", [
        ("Primary/Surrogate Key:", "TimeKey (HH*60+MM, 0..1439)"),
        ("Natural Key:", "HourOfDay, MinuteOfHour composite"),
        ("Attributes:", "HourOfDay (0-23), MinuteOfHour (0-59), HourLabel ('00:00' .. '23:59'), DayPart ('Night' 00-05, 'Morning' 06-11, 'Afternoon' 12-17, 'Evening' 18-23)"),
        ("Grain:", "One row per minute of the day"),
        ("Rows:", "1,440 + 1 Unknown"),
        ("SCD:", "Type 0"),
        ("Role-playing:", "ReadingTime (EET), DispatchTime (optional, not populated)"),
        ("Unknown member:", "TimeKey=-1"),
    ]),
    ("DimMedicine (CONFORMED, reused unchanged)", [
        ("Primary/Surrogate Key:", "MedicineKey"),
        ("Natural Key:", "MedicineID"),
        ("Attributes used by EET:", "MedicineID, GenericName, StorageMinTempC, StorageMaxTempC, MaxHumidityPct, ColdChainFlag, DosageForm, PackSize (+ all other SDI attributes)"),
        ("SCD:", "SCD2 already in place (from SDI); EET reads the current version"),
        ("Rows:", "68 (unchanged from SDI baseline)"),
    ]),
    ("DimWarehouse (CONFORMED, reused unchanged)", [
        ("Primary/Surrogate Key:", "WarehouseKey"),
        ("Natural Key:", "WarehouseID"),
        ("Rows:", "6 (WH001..WH006)"),
        ("Attributes:", "WarehouseID, WarehouseName, WarehouseGLN, WarehouseTotalCapacityPacks, WarehouseActivityStatus"),
    ]),
    ("DimLocation (CONFORMED, reused unchanged)", [
        ("Primary/Surrogate Key:", "LocationKey"),
        ("Rows:", "23 (unchanged)"),
    ]),
    ("DimCarrier (CONFORMED, reused unchanged from IER)", [
        ("Primary/Surrogate Key:", "CarrierKey"),
        ("Natural Key:", "CarrierID"),
        ("Rows:", "5 (CAR01..CAR05)"),
        ("Attributes:", "CarrierID, CarrierName, TransportMode"),
    ]),
    ("DimPlant (CONFORMED, reused unchanged from IER)", [
        ("Primary/Surrogate Key:", "PlantKey"),
        ("Rows:", "4 plants"),
    ]),
    ("DimBatch / DimLot (reused from IER)", [
        ("Primary/Surrogate Keys:", "BatchKey, LotKey"),
        ("Rows at baseline:", "DimBatch 561; DimLot = 964 lot rows (from FactInventorySnapshot grain)"),
        ("Attributes used by EET:", "ProductionBatchID, MedicineKey, ExpiryDate (role-played), WarehouseLotID, OriginShipmentID"),
    ]),
    ("DimZone (NEW)", [
        ("Primary/Surrogate Key:", "ZoneKey"),
        ("Natural Key:", "WarehouseID||'-'||StorageZoneID"),
        ("Attributes:", "WarehouseID (FK), StorageZoneID, ZoneCode (AMB-01/AMB-02/COLD-01/COLD-02), StorageCondition ('15-25 C' / '2-8 C'), ZoneType ('Ambient'/'Cold-chain')"),
        ("Grain:", "One row per warehouse x zone"),
        ("Rows:", "24 + 1 Unknown"),
        ("SCD:", "Type 1 (profiling: no zone attributes change over 3 years of history)"),
    ]),
    ("DimDevice (NEW, CONFORMED for Phase 4)", [
        ("Primary/Surrogate Key:", "DeviceKey"),
        ("Natural Key:", "DeviceID"),
        ("Attributes:", "DeviceID, DeviceType ('Multi-sensor GPS logger' / 'Temperature-humidity logger'), AssetType ('Shipment'/'WarehouseZone'), CalibratedMinC, CalibratedMaxC, MaxHumidityPct, BatteryLevelPct (snapshot), SignalStrengthDbm (snapshot), FirstSeenDate, LastSeenDate"),
        ("Grain:", "One row per physical device"),
        ("Rows:", "891 + 1 Unknown (891 = 867 shipment GPS + 24 zone temp-hum)"),
        ("SCD:", "Type 1 (0 devices in profiling show a changing calibration)"),
    ]),
    ("DimVehicle (NEW, CONFORMED for Phase 4)", [
        ("Primary/Surrogate Key:", "VehicleKey"),
        ("Natural Key:", "ShipmentID (one vehicle per shipment; the dataset's fiction)"),
        ("Attributes:", "ShipmentID, CarrierKey (FK), TransportMode ('Road'/'Air'/'Refrigerated road'), ColdChainRequiredFlag, OriginPlantKey, DestinationWarehouseKey, DistanceMiles"),
        ("Grain:", "One row per shipment-level vehicle instance"),
        ("Rows:", "867 instrumented + 1 Unknown + 1 'Not monitored' for the 132 un-sensored shipments"),
        ("SCD:", "Type 1"),
    ]),
    ("DimReadingQuality (junk)", [
        ("Primary/Surrogate Key:", "ReadingQualityKey"),
        ("Attributes:", "ReadingQuality ('Valid'/'Suspect'), AlertSeverity ('Normal'/'Warning'/'Critical'), DoorOpenFlag (Y/N), LateArrivalFlag (Y/N)"),
        ("Grain:", "Cartesian 2 x 3 x 2 x 2 = 24 rows + 1 Unknown"),
    ]),
    ("DimBreachKind (junk)", [
        ("Primary/Surrogate Key:", "BreachKindKey"),
        ("Attributes:", "BreachKind ('None', 'TempLow', 'TempHigh', 'Humidity', 'TempAndHumidity')"),
        ("Grain:", "5 rows + 1 Unknown"),
    ]),
]


# ---------------------------------------------------------------------------
# Fact.Table — each EET fact fully specified
# ---------------------------------------------------------------------------
FACT_SECTIONS = [
    ("FactSensorReading (TRANSACTION fact)", [
        ("Grain:", "One sensor reading = one row (SensorReadingID is unique in 07)"),
        ("Fact type:", "Transaction"),
        ("Keys (FKs):", "ReadingDateKey (DimDate), ReadingTimeKey (DimTime), DeviceKey (DimDevice), VehicleKey (DimVehicle; -2 when AssetType='WarehouseZone'), WarehouseKey, ZoneKey (DimZone), MedicineKey (strictest-coverage), LotKey (strictest-coverage), CarrierKey, ReadingQualityKey (junk), BreachKindKey (junk)"),
        ("Degenerate dim:", "SensorReadingID"),
        ("Additive measures:", "(none at this grain; roll-ups live in FactThermalExposureHourly)"),
        ("Semi-additive measures:", "BatteryLevelPct, SignalStrengthDbm (snapshot nature)"),
        ("Non-additive measures:", "TemperatureC, RelativeHumidityPct, ShockG, Latitude, Longitude, DegreesOutsideRange, LatencySeconds, BreachFlag_Src, BreachFlag_Computed"),
        ("Rows at baseline:", "293,425 (from the 3-year 07 history)"),
        ("Rows per EET refresh:", "~8,000 streamed (one month, 2-3 s cadence in simulator)"),
        ("Indexes (DuckDB):", "(ReadingDateKey), (DeviceKey, ReadingDateKey), (BreachFlag_Computed) where Y"),
        ("Partitioning (Parquet):", "Monthly by ReadingDate under marts/partitions/eet/"),
    ]),
    ("FactThermalExposureHourly (PERIODIC SNAPSHOT / aggregate)", [
        ("Grain:", "One row per (DeviceKey, VehicleKey or ZoneKey, DateKey, HourOfDay)"),
        ("Fact type:", "Periodic snapshot (aggregate fact)"),
        ("Keys (FKs):", "DateKey, HourOfDay (derived from TimeKey), DeviceKey, ZoneKey or VehicleKey, MedicineKey (strictest), LotKey (strictest), WarehouseKey, CarrierKey"),
        ("Additive measures:", "ReadingsCount, ReadingsOutOfRange, MinutesOutOfRange, DegreeMinutes, DoorOpenCount"),
        ("Semi-additive:", "MinTempC, MaxTempC, MinHumidityPct, MaxHumidityPct (min/max roll up by max of max / min of min)"),
        ("Non-additive:", "AvgTempC, AvgHumidityPct, PeakDeviationC, MKT_C"),
        ("MKT formula:", "MKT = -(dH/R) / ln( sum(exp(-dH/(R*(T+273.15)))) / N ), with dH/R = 10,000 K. Non-additive: when rolling up from hour to day/lot, recompute from the parent set of readings (document in code)."),
        ("Rows at baseline:", "~210,432 storage + ~82,993 transit readings / avg ~1 reading per hour-per-device => ~290k hour-slots; empty-hour slots are NOT materialised"),
        ("Indexes:", "(ZoneKey, DateKey, HourOfDay); (VehicleKey, DateKey, HourOfDay); (LotKey, DateKey)"),
    ]),
    ("FactExcursion (EVENT fact)", [
        ("Grain:", "One excursion episode = a run of consecutive BreachFlag_Computed=Y readings on one DeviceID"),
        ("Fact type:", "Event / accumulating-snapshot-style (start, end, duration)"),
        ("Keys (FKs):", "EpisodeStartDateKey, EpisodeEndDateKey (role-played DimDate), DeviceKey, VehicleKey, ZoneKey, MedicineKey, LotKey, BreachKindKey, SeverityBandKey (DimSeverity, 3 members)"),
        ("Natural key:", "DeviceID + EpisodeStartTimestampUTC (degenerate)"),
        ("Additive:", "ReadingsInEpisode, DurationMinutes, DegreeMinutes_Episode"),
        ("Non-additive:", "PeakDeviationC, MinTempC_Episode, MaxTempC_Episode, AlertedFlag"),
        ("Rows at baseline:", "777 temperature-breach episodes (profiling) plus any humidity episodes"),
        ("Linkage:", "An episode on a GPS logger is attributed to the lot/medicine of its shipment; on a zone logger it is attributed to every lot that occupied the zone during the episode (fan-out)"),
    ]),
    ("FactLotMonitoring (FACTLESS coverage fact)", [
        ("Grain:", "(LotKey, DeviceKey, DateKey) when a reading linked the lot to the device on that day"),
        ("Fact type:", "Factless (coverage)"),
        ("Keys (FKs):", "LotKey, DeviceKey, DateKey, WarehouseKey, ZoneKey, MedicineKey, VehicleKey"),
        ("'Measure':", "CoverageFlag=1 (or ReadingsCount as a bonus)"),
        ("Use:", "'Which lot-days had NO sensor coverage?' = anti-join between this fact and FactInventorySnapshot's lot-days"),
        ("Rows at baseline:", "estimated 50k-120k lot-device-day pairs"),
    ]),
    ("FactShipmentLine (EXTENDED, not duplicated)", [
        ("Status:", "ALREADY exists in mart_ier. EET does NOT rebuild it."),
        ("Extension:", "A view v_eet_shipment_otif in mart_eet exposes OTIF_OnTime_Src/Computed, OTIF_InFull_Src/Computed, OTIF_Overall_Src/Computed, FreightCostPerPack, FreightCostPerMile derived from existing IER columns"),
        ("Rows:", "999 (unchanged in IER)"),
        ("Why:", "Avoids a second copy of the shipment grain; enforces the conformed-dim rule (decision D2)"),
    ]),
]


# ---------------------------------------------------------------------------
# Star.Schema sheet - a text layout + a bus matrix
# ---------------------------------------------------------------------------
STAR_SCHEMA_CELLS = {
    (1, 1): "Star Schema - Phase 3 (EET) fact constellation and conformed-dim bus matrix (SDI + IER + EET)",
    (3, 1): "The fact constellation (EET):",
    (4, 1): "FactSensorReading  --  transaction grain, one reading",
    (5, 1): "FactThermalExposureHourly  --  periodic snapshot / aggregate, device x hour",
    (6, 1): "FactExcursion  --  event fact, one row per episode",
    (7, 1): "FactLotMonitoring  --  factless coverage fact, (lot x device x day)",
    (8, 1): "FactShipmentLine (EXTENDED via v_eet_shipment_otif) - OTIF & freight",
    (10, 1): "BUS MATRIX - conformed dims across SDI (Phase 1), IER (Phase 2), EET (Phase 3)",
    (12, 1): "Dim \\ Fact",
    (12, 2): "FactPharmacySales (SDI)",
    (12, 3): "FactHospitalDemand (SDI)",
    (12, 4): "FactManufacturingBatch (IER)",
    (12, 5): "FactShipmentLine (IER)",
    (12, 6): "FactInventoryReceipt (IER)",
    (12, 7): "FactInventorySnapshot (IER)",
    (12, 8): "FactSensorReading (EET)",
    (12, 9): "FactThermalExposureHourly (EET)",
    (12,10): "FactExcursion (EET)",
    (12,11): "FactLotMonitoring (EET)",
    (13, 1): "DimDate",            (13, 2): "X", (13, 3): "X", (13, 4): "X", (13, 5): "X", (13, 6): "X", (13, 7): "X", (13, 8): "X", (13, 9): "X", (13,10): "X", (13,11): "X",
    (14, 1): "DimTime (NEW)",       (14, 8): "X", (14, 9): "X", (14,10): "X",
    (15, 1): "DimMedicine",         (15, 2): "X", (15, 3): "X", (15, 4): "X", (15, 5): "X", (15, 6): "X", (15, 7): "X", (15, 8): "X", (15, 9): "X", (15,10): "X", (15,11): "X",
    (16, 1): "DimLocation",         (16, 2): "X", (16, 3): "X", (16, 4): "",  (16, 5): "X", (16, 6): "X", (16, 7): "X",
    (17, 1): "DimWarehouse",        (17, 5): "X", (17, 6): "X", (17, 7): "X", (17, 8): "X", (17, 9): "X", (17,10): "X", (17,11): "X",
    (18, 1): "DimZone (NEW)",       (18, 7): "X (deg)", (18, 8): "X", (18, 9): "X", (18,10): "X", (18,11): "X",
    (19, 1): "DimDevice (NEW)",     (19, 8): "X", (19, 9): "X", (19,10): "X", (19,11): "X",
    (20, 1): "DimVehicle (NEW)",    (20, 5): "X (deg)", (20, 8): "X", (20, 9): "X", (20,10): "X", (20,11): "X",
    (21, 1): "DimCarrier",          (21, 5): "X", (21, 8): "X", (21, 9): "X", (21,10): "X",
    (22, 1): "DimPlant",            (22, 4): "X", (22, 5): "X",
    (23, 1): "DimBatch",            (23, 4): "X", (23, 5): "X", (23, 6): "X", (23, 7): "X", (23, 9): "X", (23,10): "X", (23,11): "X",
    (24, 1): "DimLot",              (24, 6): "X", (24, 7): "X", (24, 8): "X", (24, 9): "X", (24,10): "X", (24,11): "X",
    (25, 1): "DimStorageZone (IER)", (25, 7): "X",
    (26, 1): "DimDeliveryStatus (IER)", (26, 5): "X",
    (27, 1): "DimInventoryStatus (IER)", (27, 7): "X",
    (28, 1): "DimMfgStatus (IER)",  (28, 4): "X",
    (29, 1): "DimReadingQuality (EET junk)", (29, 8): "X",
    (30, 1): "DimBreachKind (EET junk)",     (30, 8): "X", (30, 9): "X", (30,10): "X",
    (31, 1): "DimSeverity (EET junk)",       (31,10): "X",
    (33, 1): "X = direct FK. 'X (deg)' = degenerate / role-play. SDI columns kept so the conformed dims are visible across all three marts; the matrix shows every EET fact can be joined to every SDI/IER fact through DimDate + DimMedicine + DimWarehouse + DimLocation.",
    (35, 1): "Diagram: docs/eet_star_schema.mmd (mermaid ER) rendered to docs/eet_star_schema.png by the build.",
}


def main() -> None:
    DST.parent.mkdir(exist_ok=True)
    shutil.copy(SRC, DST)
    wb = load_workbook(DST)

    # ----- ReadMe: keep untouched (same instructions) -----

    # ----- Business.Req.XRay -----
    ws = wb["Business.Req.XRay"]
    for (r, c), v in BRQ.items():
        put(ws, r, c, v)

    # ----- OLTP.XRay -----
    ws = wb["OLTP.XRay"]
    # Update row 2/3 headers for EET
    put(ws, 2, 3, "End-to-End Traceability (EET) cold-chain data mart (Phase 3)")
    put(ws, 3, 3, (
        "07_iot_streaming_data (NEW)  +  03_manufacturer_delivery_data (REUSED from IER, extended for OTIF)  +  "
        "04_warehouse_data (REUSED from IER for lot <-> zone linkage)  +  01_master_data (REUSED from SDI for medicine ranges)  "
        "+  05_pharmacy_sales_data (REUSED for Phase-4 recall-impact preview)  +  the CONFORMED DimMedicine / DimDate / DimLocation / "
        "DimWarehouse / DimCarrier / DimBatch / DimLot from SDI and IER"
    ))
    # Clear the body (rows 5+) that carried IER content, then write the EET rows
    clear_sheet_body(ws, start_row=5)
    r = 5
    for row in OLTP_ROWS:
        if row is None:
            continue
        sno, tbl, dim, attr, fact, comment = row
        if sno is not None: put(ws, r, 1, sno)
        if tbl is not None: put(ws, r, 2, tbl)
        if dim is not None: put(ws, r, 3, dim)
        if attr is not None: put(ws, r, 4, attr)
        if fact is not None: put(ws, r, 5, fact)
        if comment is not None: put(ws, r, 6, comment)
        r += 1

    # ----- Transform.OLTP -----
    ws = wb["Transform.OLTP"]
    clear_sheet_body(ws, start_row=3)
    r = 3
    for sno, attr, dim, dtype, action, _, comment in TRANSFORM_ROWS:
        put(ws, r, 1, sno)
        put(ws, r, 2, attr)
        put(ws, r, 3, dim)
        put(ws, r, 4, dtype)
        put(ws, r, 5, action)
        put(ws, r, 7, comment)
        r += 1

    # ----- Dim.Tables -----
    ws = wb["Dim.Tables"]
    clear_sheet_body(ws, start_row=2)
    r = 2
    for title, rows in DIM_SECTIONS:
        put(ws, r, 1, title)
        r += 1
        for label, value in rows:
            put(ws, r, 1, label)
            put(ws, r, 2, value)
            r += 1
        r += 1  # blank between sections

    # ----- Fact.Table -----
    ws = wb["Fact.Table"]
    clear_sheet_body(ws, start_row=2)
    r = 2
    for title, rows in FACT_SECTIONS:
        put(ws, r, 1, "Fact Table Name")
        put(ws, r, 2, title)
        r += 1
        for label, value in rows:
            put(ws, r, 1, label)
            put(ws, r, 2, value)
            r += 1
        r += 1

    # ----- Star.Schema -----
    ws = wb["Star.Schema"]
    clear_sheet_body(ws, start_row=1)
    for (r, c), v in STAR_SCHEMA_CELLS.items():
        put(ws, r, c, v)

    wb.save(DST)
    print(f"Wrote {DST}")


if __name__ == "__main__":
    main()
