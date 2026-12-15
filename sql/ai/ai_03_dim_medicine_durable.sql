-- =====================================================================
-- ai_03_dim_medicine_durable.sql — conformance fix F5.
-- File: sql/ai/ai_03_dim_medicine_durable.sql
--
-- One row per MedicineID: the DURABLE key that survives SCD2 versioning.
-- 63 medicines + the -1 Unknown member = 64 rows.
--
-- Why this exists: sdi."DimMedicine" is SCD Type 2, so 63 MedicineIDs are 73
-- MedicineKeys, and the facts in all three marts point at whichever version
-- covered the event date (sdi 50,355 rows, ier 10,272, eet 7,930 sit on
-- NON-current versions). Any cross-mart comparison keyed on MedicineKey would
-- silently split one medicine into up to three, so supply and demand for the
-- same product would never line up.
--
-- Only PresClass and the SCD2 bookkeeping columns differ between a medicine's
-- versions -- verified in Phase 0 (docs/milestone5_discovery.md, section 3) and
-- re-checked by test AI-T3 -- so any_value() on the remaining attributes is
-- unambiguous rather than an arbitrary pick.
--
-- Rebuilt every run. Idempotent.
-- =====================================================================

CREATE OR REPLACE TABLE ai."DimMedicineDurable" AS
SELECT
    dense_rank() OVER (ORDER BY "MedicineID")                 AS "DurableMedicineKey",
    "MedicineID",
    any_value("InternalSKU")                                  AS "InternalSKU",
    any_value("GTIN14")                                       AS "GTIN14",
    any_value("MedName")                                      AS "MedName",
    any_value("TherapeuticClass")                             AS "TherapeuticClass",
    any_value("DiseaseCategory")                              AS "DiseaseCategory",
    any_value("ICD10Category")                                AS "ICD10Category",
    any_value("DosageStrength")                               AS "DosageStrength",
    any_value("Route")                                        AS "Route",
    any_value("PackSize")                                     AS "PackSize",
    any_value("BaseUOM")                                      AS "BaseUOM",
    any_value("ColdChainFlag")                                AS "ColdChainFlag",
    any_value("ControlledMedFlag")                            AS "ControlledMedFlag",
    any_value("ShelfLife")                                    AS "ShelfLife",
    count(*)                                                  AS "VersionCount",
    max("MedicineKey") FILTER (WHERE "IsCurrent" = 'Y')       AS "CurrentMedicineKey",
    max("PresClass")   FILTER (WHERE "IsCurrent" = 'Y')       AS "CurrentPresClass",
    max("ProductStatus") FILTER (WHERE "IsCurrent" = 'Y')     AS "CurrentProductStatus"
FROM sdi."DimMedicine"
WHERE "MedicineKey" > 0
GROUP BY "MedicineID";

-- The -1 Unknown member, so no integrated fact ever carries a NULL FK.
INSERT INTO ai."DimMedicineDurable"
    ("DurableMedicineKey", "MedicineID", "InternalSKU", "GTIN14", "MedName",
     "TherapeuticClass", "DiseaseCategory", "ICD10Category", "DosageStrength",
     "Route", "PackSize", "BaseUOM", "ColdChainFlag", "ControlledMedFlag",
     "ShelfLife", "VersionCount", "CurrentMedicineKey", "CurrentPresClass",
     "CurrentProductStatus")
VALUES (-1, 'UNKNOWN', 'UNKNOWN', 'UNKNOWN', 'Unknown',
        'Unknown', 'Unknown', 'Unknown', 'Unknown',
        'Unknown', 'N/A', 'N/A', 'N', 'N',
        'N/A', 0, -1, 'Unknown', 'Unknown');

-- ---------------------------------------------------------------------
-- The version -> durable bridge. Every integrated fact resolves its
-- DurableMedicineKey through this, so the mapping is defined in exactly one
-- place and a fact can always get back to its point-in-time version.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE ai."BridgeMedicineVersion" AS
SELECT m."MedicineKey",
       d."DurableMedicineKey",
       m."MedicineID",
       m."PresClass",
       m."ProductStatus",
       m."EffectiveFrom",
       m."EffectiveTo",
       m."IsCurrent"
FROM sdi."DimMedicine" m
JOIN ai."DimMedicineDurable" d ON d."MedicineID" = m."MedicineID"
WHERE m."MedicineKey" > 0
UNION ALL
SELECT -1, -1, 'UNKNOWN', 'Unknown', 'Unknown',
       DATE '1900-01-01', DATE '9999-12-31', 'Y';
