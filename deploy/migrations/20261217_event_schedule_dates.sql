BEGIN;

ALTER TABLE event
    ADD COLUMN IF NOT EXISTS event_end_date DATE;

UPDATE event
SET event_end_date = (event_date AT TIME ZONE 'America/Bogota')::date
WHERE event_end_date IS NULL;

ALTER TABLE event
    ALTER COLUMN event_end_date SET NOT NULL;

ALTER TABLE event
    DROP CONSTRAINT IF EXISTS chk_event_date_weekday,
    ADD CONSTRAINT chk_event_date_weekday
        CHECK (EXTRACT(ISODOW FROM event_date AT TIME ZONE 'America/Bogota') BETWEEN 1 AND 5),
    DROP CONSTRAINT IF EXISTS chk_event_date_range,
    ADD CONSTRAINT chk_event_date_range
        CHECK (event_end_date >= (event_date AT TIME ZONE 'America/Bogota')::date);

ALTER TABLE schedule
    ADD COLUMN IF NOT EXISTS schedule_date DATE;

UPDATE schedule AS s
SET schedule_date = (e.event_date AT TIME ZONE 'America/Bogota')::date
FROM event AS e
WHERE s.event_id = e.event_id
  AND s.schedule_date IS NULL;

ALTER TABLE schedule
    ALTER COLUMN schedule_date SET NOT NULL;

CREATE INDEX IF NOT EXISTS idx_schedule_event_date_hour
    ON schedule (event_id, schedule_date, schedule_hour);

COMMIT;
