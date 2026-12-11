-- =====================================================================
-- 15_eet_excursion_alert.sql — Phase 3 (EET) excursion alert log (WBS 5.2.3).
-- Run once as ida_user; safe to re-run. eet_transform also runs the
-- CREATE ... IF NOT EXISTS itself, so a fresh environment works without it.
--
-- One row per alerted excursion episode (severity Major or Critical,
-- i.e. FactExcursion."AlertedFlag" = 'Y'). An episode is identified by its
-- device + start timestamp, because FactExcursion is rebuilt on every
-- transform and its surrogate ExcursionKey changes; the natural key does not.
--
-- status = 'BASELINE' for episodes that already existed the first time the
--          alert task ran (historic data, recorded but not announced)
--        = 'ALERT'    for every episode that appears after that (announced in
--          the task log, on the Grafana cold-chain dashboard and, if the
--          Airflow Variable EET_ALERT_WEBHOOK is set, posted to that webhook)
-- =====================================================================

CREATE TABLE IF NOT EXISTS meta.excursion_alert (
    alert_id            BIGSERIAL PRIMARY KEY,
    alerted_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    etl_batch_id        VARCHAR,
    status              VARCHAR(10) NOT NULL,            -- 'ALERT' | 'BASELINE'
    device_id           VARCHAR NOT NULL,
    episode_start       TIMESTAMP NOT NULL,
    episode_end         TIMESTAMP,
    severity            VARCHAR(10),                      -- 'Major' | 'Critical'
    duration_minutes    NUMERIC(10,2),
    peak_deviation_c    NUMERIC(6,2),
    min_temp_c          NUMERIC(6,2),
    max_temp_c          NUMERIC(6,2),
    location_type       VARCHAR(10),                      -- 'Zone' | 'Vehicle' | 'Unknown'
    location            VARCHAR,                          -- zone natural key or ShipmentID
    medicine_id         VARCHAR,
    production_batch_id VARCHAR,
    webhook_status      VARCHAR,                          -- NULL | 'sent' | 'failed: ...'
    CONSTRAINT excursion_alert_episode_uq UNIQUE (device_id, episode_start)
);

CREATE INDEX IF NOT EXISTS ix_excursion_alert_at ON meta.excursion_alert (alerted_at);

GRANT SELECT ON meta.excursion_alert TO bi_reader;

COMMENT ON TABLE meta.excursion_alert IS
  'EET excursion alerts (Major/Critical episodes), written by eet_transform.excursion_alerts';
