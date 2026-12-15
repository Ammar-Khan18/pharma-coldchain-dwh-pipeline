-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q2 AGG: the as-of 360 status table.
SELECT "DurableMedicineKey" AS medicine, "WarehouseKey" AS warehouse,
       "OnHandPacks" AS on_hand_packs, round("ValueAtCostUSD", 2) AS value_at_cost_usd
FROM ai.agg_360_medicine_status
WHERE "OnHandPacks" <> 0 ORDER BY 1, 2;
