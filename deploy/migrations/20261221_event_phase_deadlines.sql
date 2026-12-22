BEGIN;

ALTER TABLE event
    ADD COLUMN IF NOT EXISTS event_application_date DATE,
    ADD COLUMN IF NOT EXISTS event_review_end_date DATE,
    ADD COLUMN IF NOT EXISTS event_fix_application_date DATE,
    ADD COLUMN IF NOT EXISTS event_fix_review_end_date DATE,
    ADD COLUMN IF NOT EXISTS event_post_date DATE,
    ADD COLUMN IF NOT EXISTS event_review_post_date DATE,
    ADD COLUMN IF NOT EXISTS event_post_schedule DATE;

COMMIT;
