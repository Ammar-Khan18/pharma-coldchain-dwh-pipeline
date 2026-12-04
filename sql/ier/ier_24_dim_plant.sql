-- =====================================================================
-- ier_24_dim_plant.sql  —  Phase 2 STEP 3e: DimPlant
-- File: sql/ier/ier_24_dim_plant.sql
--
-- 4 plants. PlantID comes from 02 (and is embedded in every ProductionBatchID
-- as B<yy>-<PlantID>-<seq>); the GLN and the readable name only exist in 03,
-- as OriginPlantGLN / OriginPlantName.
--
-- DimPlant carries NO LocationKey: 01, 02 and 03 have no city or state for a
-- plant anywhere, so the column would be -1 on every row. Recorded as an
-- assumption rather than faked.
--
-- CONFORMED FORWARD to Phase 3 (shipment origin). SCD Type 1.
-- =====================================================================
INSERT INTO ier."DimPlant" ("PlantID", "PlantGLN", "PlantName")
SELECT p.plant_id,
       coalesce(d.plant_gln, 'N/A'),
       coalesce(d.plant_name, 'Unknown plant')
FROM (SELECT DISTINCT plant_id FROM stg._clean_mfg
      WHERE plant_id IS NOT NULL AND plant_id <> '') p
LEFT JOIN (
    SELECT plant_id, any_value(plant_gln) AS plant_gln, any_value(plant_name) AS plant_name
    FROM stg._clean_delivery GROUP BY plant_id
) d ON d.plant_id = p.plant_id
ON CONFLICT ("PlantID") DO UPDATE SET
    "PlantGLN"  = CASE WHEN EXCLUDED."PlantGLN" = 'N/A'
                       THEN ier."DimPlant"."PlantGLN" ELSE EXCLUDED."PlantGLN" END,
    "PlantName" = CASE WHEN EXCLUDED."PlantName" = 'Unknown plant'
                       THEN ier."DimPlant"."PlantName" ELSE EXCLUDED."PlantName" END;

-- a plant that only ever appears in 03 (never raised an order in this batch)
INSERT INTO ier."DimPlant" ("PlantID", "PlantGLN", "PlantName")
SELECT plant_id, any_value(plant_gln), any_value(plant_name)
FROM stg._clean_delivery
WHERE plant_id IS NOT NULL AND plant_id <> ''
GROUP BY plant_id
ON CONFLICT ("PlantID") DO NOTHING;
