-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q1 NAIVE: sales, hospital demand and receipts joined at TRANSACTION grain on
-- (medicine, month). Every sales row is repeated once per hospital row and per
-- receipt row of the same medicine-month, so all three totals are inflated.
SELECT s."DurableMedicineKey" AS medicine,
       coalesce(sum(s."QuantitySold"), 0)          AS units_sold_packs,
       coalesce(sum(h."ConsumedQty"), 0)           AS hospital_consumed_packs,
       coalesce(sum(r."ReceivedQuantityPacks"), 0) AS received_packs
FROM ai.v_fact_pharmacy_sales s
LEFT JOIN ai.v_fact_hospital_demand h
       ON h."DurableMedicineKey" = s."DurableMedicineKey" AND h."DateKey" // 100 = s."DateKey" // 100
LEFT JOIN ai.v_fact_inventory_receipt r
       ON r."DurableMedicineKey" = s."DurableMedicineKey" AND r."ReceiptDateKey" // 100 = s."DateKey" // 100
WHERE s."DateKey" // 100 = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100)
GROUP BY 1 ORDER BY 1;
