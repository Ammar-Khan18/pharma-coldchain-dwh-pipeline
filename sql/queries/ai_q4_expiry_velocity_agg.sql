-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q4 AGG: the expiry-waste-vs-velocity table.
SELECT "DurableMedicineKey" AS medicine, "WarehouseKey" AS warehouse,
       "NearExpiry90Packs" AS near_expiry_90_packs
FROM ai.agg_expiry_waste_vs_velocity
WHERE "NearExpiry90Packs" > 0 ORDER BY 1, 2;
