-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q1 DRILL-ACROSS: each fact aggregated to (medicine, month) FIRST, then joined.
WITH s AS (SELECT "DurableMedicineKey" AS medicine, sum("QuantitySold") AS u
           FROM ai.v_fact_pharmacy_sales WHERE "DateKey" // 100 = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100) GROUP BY 1),
     h AS (SELECT "DurableMedicineKey" AS medicine, sum("ConsumedQty") AS c
           FROM ai.v_fact_hospital_demand WHERE "DateKey" // 100 = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100) GROUP BY 1),
     r AS (SELECT "DurableMedicineKey" AS medicine, sum("ReceivedQuantityPacks") AS r
           FROM ai.v_fact_inventory_receipt WHERE "ReceiptDateKey" // 100 = ((SELECT max("DateKey") FROM ai.agg_360_medicine_status) // 100) GROUP BY 1)
SELECT medicine,
       coalesce(u, 0) AS units_sold_packs,
       coalesce(c, 0) AS hospital_consumed_packs,
       coalesce(r, 0) AS received_packs
FROM s FULL JOIN h USING (medicine) FULL JOIN r USING (medicine)
ORDER BY 1;
