-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q3 DRILL-ACROSS: episodes counted per (warehouse, month) on their own fact,
-- restricted as the 360 fact is: warehouse and medicine resolve, inside the window.
SELECT "WarehouseKey" AS warehouse, "EpisodeStartDateKey" // 100 AS month_key,
       count(*) AS excursions
FROM ai.v_fact_excursion
WHERE "WarehouseKey" > 0 AND "DurableMedicineKey" > 0
  AND "EpisodeStartDateKey" BETWEEN (SELECT min("DateKey") FROM ai."Spine360") AND (SELECT max("DateKey") FROM ai."Spine360")
GROUP BY 1, 2 ORDER BY 1, 2;
