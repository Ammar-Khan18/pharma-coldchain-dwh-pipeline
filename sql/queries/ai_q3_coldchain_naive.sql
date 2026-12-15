-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q3 NAIVE: excursion episodes joined to the sensor readings of the same
-- warehouse and month. Every episode repeats once per reading.
SELECT e."WarehouseKey" AS warehouse, e."EpisodeStartDateKey" // 100 AS month_key,
       count(*) AS excursions
FROM ai.v_fact_excursion e
JOIN ai.v_fact_sensor_reading r
  ON r."WarehouseKey" = e."WarehouseKey" AND r."ReadingDateKey" // 100 = e."EpisodeStartDateKey" // 100
WHERE e."WarehouseKey" > 0 AND e."DurableMedicineKey" > 0
  AND e."EpisodeStartDateKey" BETWEEN (SELECT min("DateKey") FROM ai."Spine360") AND (SELECT max("DateKey") FROM ai."Spine360")
GROUP BY 1, 2 ORDER BY 1, 2;
