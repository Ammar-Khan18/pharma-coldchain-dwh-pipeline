-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q2 DRILL-ACROSS: on-hand aggregated to (medicine, warehouse) on the latest day.
SELECT "DurableMedicineKey" AS medicine, "WarehouseKey" AS warehouse,
       sum("ClosingQuantityPacks") AS on_hand_packs,
       round(sum("ValueAtCostUSD"), 2) AS value_at_cost_usd
FROM ai.v_fact_inventory_snapshot
WHERE "SnapshotDateKey" = (SELECT max("DateKey") FROM ai.agg_360_medicine_status)
GROUP BY 1, 2 HAVING sum("ClosingQuantityPacks") <> 0 ORDER BY 1, 2;
