-- Milestone 5 (AI) query layer, decision D10. Run by query/ai_query_runner.py.
-- Q4 NAIVE: near-expiry lots joined to the trailing-30-day sales lines of the
-- same (medicine, warehouse), to get velocity in the same pass. Each lot repeats
-- once per sale.
SELECT i."DurableMedicineKey" AS medicine, i."WarehouseKey" AS warehouse,
       sum(i."ClosingQuantityPacks") AS near_expiry_90_packs
FROM ai.v_fact_inventory_snapshot i
LEFT JOIN ai.v_fact_pharmacy_sales s
       ON s."DurableMedicineKey" = i."DurableMedicineKey" AND s."WarehouseKey" = i."WarehouseKey"
      AND s."DateKey" IN (SELECT d."DateKey" FROM ai."DimDate" d
                           WHERE d."FullDate" >  (SELECT "FullDate" FROM ai."DimDate" WHERE "DateKey" = (SELECT max("DateKey") FROM ai.agg_360_medicine_status)) - INTERVAL 30 DAY
                             AND d."FullDate" <= (SELECT "FullDate" FROM ai."DimDate" WHERE "DateKey" = (SELECT max("DateKey") FROM ai.agg_360_medicine_status)))
WHERE i."SnapshotDateKey" = (SELECT max("DateKey") FROM ai.agg_360_medicine_status) AND i."DaysToExpiry" BETWEEN 1 AND 90
GROUP BY 1, 2 ORDER BY 1, 2;
