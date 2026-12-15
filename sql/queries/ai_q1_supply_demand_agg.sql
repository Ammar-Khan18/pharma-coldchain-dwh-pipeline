-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q1 AGG: the pre-built monthly integrated fact, national scope.
SELECT "DurableMedicineKey" AS medicine,
       "UnitsSoldPacks" AS units_sold_packs,
       "HospitalConsumedPacks" AS hospital_consumed_packs,
       "ReceivedPacks" AS received_packs
FROM ai.agg_supply_demand_month
WHERE "MonthKey" = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100) AND "GrainScope" = 'national'
  AND ("UnitsSoldPacks" <> 0 OR "HospitalConsumedPacks" <> 0 OR "ReceivedPacks" <> 0)
ORDER BY 1;
