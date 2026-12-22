BEGIN;

ALTER TABLE article_reviewer
    DROP CONSTRAINT IF EXISTS unique_article_reviewer;

ALTER TABLE article_reviewer
    ADD CONSTRAINT unique_article_reviewer
        UNIQUE (article_id, article_attached_id, user_id);

COMMIT;
