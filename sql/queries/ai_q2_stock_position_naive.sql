-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q2 NAIVE: the latest stock snapshot joined to that day's sales lines on
-- (medicine, warehouse). Each lot row repeats once per sale, inflating on-hand.
SELECT i."DurableMedicineKey" AS medicine, i."WarehouseKey" AS warehouse,
       sum(i."ClosingQuantityPacks") AS on_hand_packs,
       round(sum(i."ValueAtCostUSD"), 2) AS value_at_cost_usd
FROM ai.v_fact_inventory_snapshot i
LEFT JOIN ai.v_fact_pharmacy_sales s
       ON s."DurableMedicineKey" = i."DurableMedicineKey"
      AND s."WarehouseKey" = i."WarehouseKey" AND s."DateKey" = i."SnapshotDateKey"
WHERE i."SnapshotDateKey" = (SELECT max("DateKey") FROM ai.agg_360_medicine_status)
GROUP BY 1, 2 HAVING sum(i."ClosingQuantityPacks") <> 0 ORDER BY 1, 2;
