-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q5 AGG: shipment and OTIF lines from the monthly integrated fact.
SELECT "DurableMedicineKey" AS medicine,
       "ShipmentLines" AS shipment_lines, "OTIFLines" AS otif_lines
FROM ai.agg_supply_demand_month
WHERE "MonthKey" = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100) AND "GrainScope" = 'national' AND "ShipmentLines" > 0
ORDER BY 1;
