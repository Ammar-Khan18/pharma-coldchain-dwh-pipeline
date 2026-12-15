-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q5 DRILL-ACROSS: shipment lines and OTIF lines per medicine, dispatch month.
SELECT "DurableMedicineKey" AS medicine,
       count(*) AS shipment_lines, sum("OTIFCount") AS otif_lines
FROM ai.v_fact_shipment_line
WHERE "DispatchDateKey" // 100 = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100)
GROUP BY 1 ORDER BY 1;
