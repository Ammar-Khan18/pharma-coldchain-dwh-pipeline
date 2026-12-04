-- =====================================================================
-- ier_23_dim_storage_zone.sql  —  Phase 2 STEP 3d: DimStorageZone
-- File: sql/ier/ier_23_dim_storage_zone.sql
--
-- 84 zones, all from 04. StorageZoneID is a derivable composite,
-- WH<nnn>-{AMB|COLD}-<nn>, so ZoneType is PARSED from it rather than stored
-- twice; rule W15 checks that the parsed type and StorageCondition agree.
-- WarehouseKey makes this an OUTRIGGER on DimWarehouse (zone -> warehouse ->
-- location), which is deliberate: Phase 3's sensor readings are at zone grain
-- and will reuse the warehouse descriptors without duplicating them.
--
-- NOTE: AllocatedBinCapacityPacks is NOT here. Profiling showed it is constant
-- per LOT, not per zone (a single zone shows up to 20 different values), so it
-- stays on the fact. See the correction table in docs/milestone3_progress.md.
-- =====================================================================
INSERT INTO ier."DimStorageZone"
    ("StorageZoneID", "WarehouseKey", "ZoneType", "StorageCondition")
SELECT z.storage_zone_id,
       coalesce(w."WarehouseKey", -1),
       split_part(z.storage_zone_id, '-', 2),
       z.storage_condition
FROM (
    SELECT storage_zone_id,
           any_value(warehouse_id)      AS warehouse_id,
           any_value(storage_condition) AS storage_condition
    FROM stg._clean_warehouse
    WHERE storage_zone_id IS NOT NULL AND storage_zone_id <> ''
    GROUP BY storage_zone_id
) z
LEFT JOIN ier."DimWarehouse" w ON w."WarehouseID" = z.warehouse_id
ON CONFLICT ("StorageZoneID") DO UPDATE SET
    "WarehouseKey"     = EXCLUDED."WarehouseKey",
    "ZoneType"         = EXCLUDED."ZoneType",
    "StorageCondition" = EXCLUDED."StorageCondition";
