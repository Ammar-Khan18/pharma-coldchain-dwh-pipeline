-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q4 DRILL-ACROSS: near-expiry (1-90 days) packs per (medicine, warehouse) on
-- the latest day, from the snapshot alone.
SELECT "DurableMedicineKey" AS medicine, "WarehouseKey" AS warehouse,
       sum("ClosingQuantityPacks") AS near_expiry_90_packs
FROM ai.v_fact_inventory_snapshot
WHERE "SnapshotDateKey" = (SELECT max("DateKey") FROM ai.agg_360_medicine_status) AND "DaysToExpiry" BETWEEN 1 AND 90
GROUP BY 1, 2 ORDER BY 1, 2;
