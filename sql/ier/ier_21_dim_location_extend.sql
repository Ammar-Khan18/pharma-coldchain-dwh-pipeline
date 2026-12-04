-- =====================================================================
-- ier_21_dim_location_extend.sql  —  Phase 2 STEP 3b: extend CONFORMED DimLocation
-- File: sql/ier/ier_21_dim_location_extend.sql
--
-- The six distribution centres live in six cities. Only two of them (Dallas TX
-- and Atlanta GA) already exist in the Phase-1 DimLocation, because Phase 1 only
-- ever saw pharmacy and hospital cities. The other four - Allentown PA, Joliet IL,
-- Ontario CA and Worcester MA - are NEW members.
--
-- INSERT ONLY. Existing LocationKeys are never touched, so every Phase-1 fact
-- keeps its key. The visible effect on Phase 1 is that its city slicers gain
-- four cities with no sales; that is recorded as open issue O2.
--
-- 04 has no city or state column at all, so the location can only come from 03.
-- =====================================================================
INSERT INTO sdi."DimLocation" ("City", "State", "Country")
SELECT DISTINCT city, state, any_value(country) OVER (PARTITION BY city, state) AS country
FROM (
    SELECT trim("DestinationCity")  AS city,
           trim("DestinationState") AS state,
           "DestinationCountryCode" AS country
    FROM pg.ods.manufacturer_delivery
    WHERE "DestinationCity" IS NOT NULL AND trim("DestinationCity") <> ''
      AND "DestinationState" IS NOT NULL AND trim("DestinationState") <> ''
)
ON CONFLICT ("City", "State") DO NOTHING;
