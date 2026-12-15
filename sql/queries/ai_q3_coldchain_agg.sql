-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q3 AGG: the month x warehouse x medicine cold-chain impact table.
SELECT "WarehouseKey" AS warehouse, "MonthKey" AS month_key, sum("Excursions") AS excursions
FROM ai.agg_coldchain_stock_impact
WHERE "Excursions" > 0
GROUP BY 1, 2 ORDER BY 1, 2;
