-- =====================================================================
-- ier_22_dim_warehouse.sql  —  Phase 2 STEP 3c: DimWarehouse
-- File: sql/ier/ier_22_dim_warehouse.sql
--
-- Built from BOTH Phase-2 sources, because neither has everything:
--   03 -> WarehouseID, GLN, Name, City, State  (04 has no city/state at all)
--   04 -> WarehouseTotalCapacityPacks, and the zone counts
-- LocationKey is looked up in the conformed DimLocation that STEP 3b just extended.
--
-- SCD Type 1 (overwrite): a warehouse's capacity or zone count is a current
-- attribute; there is no business need to report on its history, and the source
-- gives no effective dates for it.
--
-- CONFORMED FORWARD: Phase 3's 07_iot_streaming_data carries WarehouseID, so this
-- dimension is built once here and reused there rather than rebuilt.
-- =====================================================================
INSERT INTO ier."DimWarehouse"
    ("WarehouseID", "WarehouseGLN", "WarehouseName", "LocationKey",
     "WarehouseTotalCapacityPacks", "StorageZoneCount", "ColdZoneCount",
     "ColdChainCapableFlag")
WITH from_delivery AS (
    SELECT warehouse_id,
           any_value(warehouse_gln)  AS warehouse_gln,
           any_value(warehouse_name) AS warehouse_name,
           any_value(city)           AS city,
           any_value(state)          AS state
    FROM stg._clean_delivery
    GROUP BY warehouse_id
),
from_warehouse AS (
    SELECT warehouse_id,
           max(warehouse_total_capacity) AS total_capacity,
           count(DISTINCT storage_zone_id) AS zone_count,
           count(DISTINCT storage_zone_id) FILTER (WHERE storage_condition = '2-8 C')
               AS cold_zone_count
    FROM stg._clean_warehouse
    GROUP BY warehouse_id
)
SELECT d.warehouse_id, d.warehouse_gln, d.warehouse_name,
       coalesce(l."LocationKey", -1),
       coalesce(w.total_capacity, 0),
       coalesce(w.zone_count, 0),
       coalesce(w.cold_zone_count, 0),
       CASE WHEN coalesce(w.cold_zone_count, 0) > 0 THEN 'Y' ELSE 'N' END
FROM from_delivery d
LEFT JOIN from_warehouse w ON w.warehouse_id = d.warehouse_id
LEFT JOIN sdi."DimLocation" l ON l."City" = d.city AND l."State" = d.state
ON CONFLICT ("WarehouseID") DO UPDATE SET
    "WarehouseGLN"  = EXCLUDED."WarehouseGLN",
    "WarehouseName" = EXCLUDED."WarehouseName",
    "LocationKey"   = EXCLUDED."LocationKey",
    -- a refresh only sees that month's rows, so never shrink the cumulative
    -- capacity / zone counts back to this batch's view of them
    "WarehouseTotalCapacityPacks" = greatest(ier."DimWarehouse"."WarehouseTotalCapacityPacks",
                                             EXCLUDED."WarehouseTotalCapacityPacks"),
    "StorageZoneCount"            = greatest(ier."DimWarehouse"."StorageZoneCount",
                                             EXCLUDED."StorageZoneCount"),
    "ColdZoneCount"               = greatest(ier."DimWarehouse"."ColdZoneCount",
                                             EXCLUDED."ColdZoneCount"),
    "ColdChainCapableFlag"        = CASE WHEN greatest(ier."DimWarehouse"."ColdZoneCount",
                                                      EXCLUDED."ColdZoneCount") > 0
                                         THEN 'Y' ELSE 'N' END;
