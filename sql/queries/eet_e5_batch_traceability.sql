-- =====================================================================
-- eet_e5_batch_traceability.sql  —  WBS 5.4.3: batch traceability lookup.
--
-- "Show one batch's full journey and its breaches."
-- Path: batch -> shipment line -> warehouse lot -> sensor excursions.
--
-- Postgres (the published marts), so it can be run on camera:
--   psql "postgresql://ida_user:ida_pass@localhost/ida_staging" \
--        -v batch=B23-PLT01-000064 -f sql/queries/eet_e5_batch_traceability.sql
-- Without -v batch it picks the batch with the most excursion episodes.
--
-- The same rows feed Power BI's Traceability page (view
-- mart_eet.v_eet_batch_journey, sql/postgres/14_bi_views_eet.sql). eet_query
-- benchmarks the per-batch summary of this lookup as widget e5.
-- =====================================================================
\if :{?batch}
\else
  SELECT production_batch_id AS batch
    FROM mart_eet.v_eet_batch_journey
   WHERE stage = 'Excursion'
   GROUP BY production_batch_id
   ORDER BY count(*) DESC, production_batch_id
   LIMIT 1 \gset
\endif

\echo
\echo '== Batch' :batch

-- 1) the journey, in time order
SELECT stage_order AS "#", stage, event_ts::timestamp(0) AS "when", location,
       reference, carrier, quantity_packs AS packs, severity, detail
  FROM mart_eet.v_eet_batch_journey
 WHERE production_batch_id = :'batch'
 ORDER BY event_ts, stage_order;

-- 2) one-line verdict for the batch
SELECT l."WarehouseLotID"       AS production_batch_id,
       l.medicine_name,
       l.excursion_count        AS excursions,
       l.critical_episodes      AS critical,
       round(l.total_minutes_out::numeric, 0) AS minutes_out_of_range,
       round(l.avg_mkt_c::numeric, 2)         AS mean_kinetic_temp_c,
       l.status
  FROM mart_eet.v_eet_lot_trace l
 WHERE l."WarehouseLotID" = :'batch';
