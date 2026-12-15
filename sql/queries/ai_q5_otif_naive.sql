-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q5 NAIVE: shipment lines joined to the receipts of the same medicine and
-- month. Each line repeats once per receipt.
SELECT l."DurableMedicineKey" AS medicine,
       count(*) AS shipment_lines, sum(l."OTIFCount") AS otif_lines
FROM ai.v_fact_shipment_line l
LEFT JOIN ai.v_fact_inventory_receipt r
       ON r."DurableMedicineKey" = l."DurableMedicineKey"
      AND r."ReceiptDateKey" // 100 = l."DispatchDateKey" // 100
WHERE l."DispatchDateKey" // 100 = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100)
GROUP BY 1 ORDER BY 1;
