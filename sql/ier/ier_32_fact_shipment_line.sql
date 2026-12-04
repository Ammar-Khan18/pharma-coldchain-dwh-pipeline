-- =====================================================================
-- ier_32_fact_shipment_line.sql  —  Phase 2 STEP 4b
-- File: sql/ier/ier_32_fact_shipment_line.sql
--
-- FactShipmentLine - ACCUMULATING SNAPSHOT.
-- Grain: one row per (ShipmentID, ShipmentLineNumber).
--
-- Four milestones on one row, which is what makes it an accumulating snapshot
-- rather than a transaction fact:
--     DispatchDate -> PromisedDeliveryDate -> ActualDeliveryDate -> StockedDate
-- The first three come from 03. The FOURTH, StockedDate, does not exist in any
-- source: it is the day the line's packs first appeared as a warehouse lot in
-- 04, and it is filled in by ier_34 after the snapshot fact is loaded. Until
-- then StockedDateKey is -1 and StockedFlag is 'N' - which is exactly the
-- "delivered but not yet stocked" in-transit tail (requirement R9).
--
-- Counts, not flags, for the delivery KPIs: OnTimeCount / InFullCount /
-- OTIFCount are 1/0 so a dashboard can AVERAGE them into a percentage. The
-- source's own Y/N flags are kept intact in DimDeliveryStatus.
-- =====================================================================
INSERT INTO ier."FactShipmentLine"
    ("DispatchDateKey", "PromisedDeliveryDateKey", "ActualDeliveryDateKey",
     "StockedDateKey", "MedicineKey", "PlantKey", "WarehouseKey", "CarrierKey",
     "BatchKey", "DeliveryStatusKey", "ShipmentID", "ShipmentLineNumber", "SSCC18",
     "SealNumber", "ShippedQuantityPacks", "ReceivedQuantityPacks",
     "DamagedQuantityPacks", "ShortQuantityPacks", "FreightCostUSD",
     "FreightCostPerPackUSD", "DistanceMiles", "TransitHours", "PromisedLeadTimeDays",
     "ActualLeadTimeDays", "DelayDays", "OnTimeCount", "InFullCount", "OTIFCount",
     "StockedFlag", "DaysDispatchToStocked", etl_batch_id)
SELECT
    coalesce(CAST(strftime(c.dispatch_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.promised_delivery_date, '%Y%m%d') AS INTEGER), -1),
    coalesce(CAST(strftime(c.actual_delivery_date, '%Y%m%d') AS INTEGER), -1),
    -1,                                       -- StockedDateKey: filled by ier_34
    coalesce(m_pit."MedicineKey", m_cur."MedicineKey", -1),
    coalesce(p."PlantKey", -1),
    coalesce(w."WarehouseKey", -1),
    coalesce(ca."CarrierKey", -1),
    coalesce(b."BatchKey", -1),
    coalesce(j."DeliveryStatusKey", -1),
    c.shipment_id, c.shipment_line_number, c.sscc18, c.seal_number,
    c.shipped_qty, c.received_qty, c.damaged_qty, c.short_qty,
    c.freight_cost, c.freight_cost_per_pack, c.distance_miles, c.transit_hours,
    date_diff('day', c.dispatch_date, c.promised_delivery_date),
    date_diff('day', c.dispatch_date, c.actual_delivery_date),
    greatest(date_diff('day', c.promised_delivery_date, c.actual_delivery_date), 0),
    CASE WHEN c.on_time_flag = 'Y' THEN 1 ELSE 0 END,
    CASE WHEN c.in_full_flag = 'Y' THEN 1 ELSE 0 END,
    CASE WHEN c.otif_flag   = 'Y' THEN 1 ELSE 0 END,
    'N',                                      -- StockedFlag: filled by ier_34
    NULL,                                     -- DaysDispatchToStocked: filled by ier_34
    (SELECT etl_batch_id FROM stg._batch)
FROM stg._clean_delivery c
LEFT JOIN sdi."DimMedicine" m_pit
       ON m_pit."MedicineID" = c.medicine_id
      AND c.dispatch_date BETWEEN m_pit."EffectiveFrom" AND m_pit."EffectiveTo"
      AND m_pit."MedicineKey" <> -1
LEFT JOIN sdi."DimMedicine" m_cur
       ON m_cur."MedicineID" = c.medicine_id
      AND m_cur."IsCurrent" = 'Y' AND m_cur."MedicineKey" <> -1
LEFT JOIN ier."DimPlant"     p  ON p."PlantID"  = c.plant_id  AND p."PlantKey"  <> -1
LEFT JOIN ier."DimWarehouse" w  ON w."WarehouseID" = c.warehouse_id AND w."WarehouseKey" <> -1
LEFT JOIN ier."DimCarrier"   ca ON ca."CarrierID" = c.carrier_id AND ca."CarrierKey" <> -1
LEFT JOIN ier."DimBatch"     b  ON b."ProductionBatchID" = c.production_batch_id
                                AND b."BatchKey" <> -1
LEFT JOIN ier."DimDeliveryStatus" j
       ON j."ShipmentStatus"        = coalesce(c.shipment_status, 'N/A')
      AND j."TransportMode"         = coalesce(c.transport_mode, 'N/A')
      AND j."ColdChainRequiredFlag" = coalesce(c.cold_chain_required_flag, 'N')
      AND j."TemperatureMonitoringRequiredFlag" = coalesce(c.temp_monitoring_flag, 'N')
      AND j."TemperatureExcursionFlag" = coalesce(c.temp_excursion_flag, 'N')
      AND j."ProofOfDeliveryFlag"   = coalesce(c.pod_flag, 'N')
      AND j."OnTimeDeliveryFlag"    = coalesce(c.on_time_flag, 'N')
      AND j."InFullDeliveryFlag"    = coalesce(c.in_full_flag, 'N')
      AND j."OTIFFlag"              = coalesce(c.otif_flag, 'N')
      AND j."DeliveryExceptionReason" = coalesce(c.delivery_exception_reason, 'N/A')
ORDER BY 1
ON CONFLICT ("ShipmentID", "ShipmentLineNumber") DO NOTHING;
