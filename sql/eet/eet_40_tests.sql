-- =====================================================================
-- eet_40_tests.sql  —  Milestone 4 (EET) data tests.
-- Runs after the facts load; writes stg.eet_test_results and raises in the
-- transform task if any row has status = 'FAIL'. Mirrors ier_40_tests.sql.
-- =====================================================================

CREATE OR REPLACE TABLE stg.eet_test_results (
    test_id TEXT, test_name TEXT, actual BIGINT, expected BIGINT,
    status  TEXT, note TEXT
);

TRUNCATE stg.eet_test_results;

-- T01: FactSensorReading PK unique
INSERT INTO stg.eet_test_results
SELECT 'T01', 'FactSensorReading.SensorReadingID unique',
       count(*) - count(DISTINCT "SensorReadingID"),
       0,
       CASE WHEN count(*) = count(DISTINCT "SensorReadingID") THEN 'PASS' ELSE 'FAIL' END,
       NULL
FROM eet."FactSensorReading";

-- T02: < 1% Unknown FKs (DeviceKey = -1)
INSERT INTO stg.eet_test_results
SELECT 'T02', 'FactSensorReading.DeviceKey -1 share < 1%',
       sum(CASE WHEN "DeviceKey" = -1 THEN 1 ELSE 0 END),
       count(*) / 100,
       CASE WHEN sum(CASE WHEN "DeviceKey" = -1 THEN 1 ELSE 0 END)
                 <= count(*) / 100 THEN 'PASS' ELSE 'FAIL' END,
       NULL
FROM eet."FactSensorReading";

-- T03: ODS rows - rejected = fact rows (for the current batch cohort)
INSERT INTO stg.eet_test_results
WITH cur AS (
    SELECT (SELECT count(*) FROM stg.eet_new_rows)     AS n_new,
           (SELECT count(*) FROM stg.eet_rejected)     AS n_rej,
           (SELECT count(*) FROM stg.eet_valid_rows)   AS n_val
)
SELECT 'T03', 'new_rows = valid + rejected',
       n_val + n_rej - n_new, 0,
       CASE WHEN n_val + n_rej = n_new THEN 'PASS' ELSE 'FAIL' END,
       'new_rows=' || n_new || ' valid=' || n_val || ' rej=' || n_rej
FROM cur;

-- T04: Hourly agg reconciles with reading count
INSERT INTO stg.eet_test_results
SELECT 'T04', 'Hourly ReadingsCount reconciles with FactSensorReading',
       abs(
         (SELECT count(*)              FROM eet."FactSensorReading")
       - (SELECT coalesce(sum("ReadingsCount"), 0) FROM eet."FactThermalExposureHourly")
       ),
       0,
       CASE WHEN (SELECT count(*) FROM eet."FactSensorReading")
              =  (SELECT coalesce(sum("ReadingsCount"), 0) FROM eet."FactThermalExposureHourly")
            THEN 'PASS' ELSE 'FAIL' END,
       NULL;

-- T05: Every excursion's readings are all out-of-range
INSERT INTO stg.eet_test_results
WITH check_ as (
    SELECT e."ExcursionKey",
           count(*) FILTER (WHERE f."BreachFlag_Computed" = 'Y') y,
           count(*) all_
    FROM eet."FactExcursion" e
    JOIN eet."FactSensorReading" f
      ON f."DeviceKey" = e."DeviceKey"
     AND f."EventTimestampUTC" BETWEEN e."EpisodeStartTimestamp" AND e."EpisodeEndTimestamp"
    GROUP BY e."ExcursionKey"
), bad AS (SELECT * FROM check_ WHERE y <> all_)
SELECT 'T05', 'All excursion readings have BreachFlag_Computed = Y',
       (SELECT count(*) FROM bad), 0,
       CASE WHEN (SELECT count(*) FROM bad) = 0 THEN 'PASS' ELSE 'FAIL' END,
       NULL;

-- T06: Source breach vs computed breach -- report the disagreement count
-- (not failed on; the report quotes it directly)
INSERT INTO stg.eet_test_results
SELECT 'T06', 'Source vs computed breach disagreement (informational)',
       sum(CASE WHEN "BreachFlag_Src" <> "BreachFlag_Computed" THEN 1 ELSE 0 END),
       0,
       'INFO',
       'reported in milestone4 report'
FROM eet."FactSensorReading";

-- T07: SDI regression (every SDI 19-test bellwether) — delegated to sdi tests
-- The transform task runs SDI tests separately; here we just record a marker.
INSERT INTO stg.eet_test_results VALUES
    ('T07', 'SDI regression delegated to sdi_regression_19_tests', 0, 0, 'INFO', 'see sdi_40');

-- T08: IER regression likewise.
INSERT INTO stg.eet_test_results VALUES
    ('T08', 'IER regression delegated to ier_25_tests', 0, 0, 'INFO', 'see ier_40');
