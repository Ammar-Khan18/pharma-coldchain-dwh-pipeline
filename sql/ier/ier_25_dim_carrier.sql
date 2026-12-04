-- =====================================================================
-- ier_25_dim_carrier.sql  —  Phase 2 STEP 3f: DimCarrier
-- File: sql/ier/ier_25_dim_carrier.sql
--
-- 5 carriers, from 03 only. SCD Type 1.
-- CONFORMED FORWARD to Phase 3: 07_iot_streaming_data's in-transit telemetry is
-- carried by these same carriers, so the dimension is built once here.
-- =====================================================================
INSERT INTO ier."DimCarrier" ("CarrierID", "CarrierName")
SELECT carrier_id, any_value(carrier_name)
FROM stg._clean_delivery
WHERE carrier_id IS NOT NULL AND carrier_id <> ''
GROUP BY carrier_id
ON CONFLICT ("CarrierID") DO UPDATE SET "CarrierName" = EXCLUDED."CarrierName";
