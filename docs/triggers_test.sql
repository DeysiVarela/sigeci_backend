CREATE OR REPLACE FUNCTION fn_on_new_article_attached()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.article_attached_version = '1.0' THEN
        UPDATE application
        SET application_status = 'IN_REVIEW',
            application_updated_at = CURRENT_TIMESTAMP
        WHERE article_id = NEW.article_id
          AND application_delete = FALSE;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_new_article_attached ON article_attached;

CREATE TRIGGER trg_new_article_attached
AFTER INSERT ON article_attached
FOR EACH ROW
EXECUTE FUNCTION fn_on_new_article_attached();


-- 2. Actualizar el estado de la postulación según la etapa y sus revisores.

CREATE OR REPLACE FUNCTION fn_on_article_reviewer_verdict()
RETURNS TRIGGER AS $$
DECLARE
    v_stage VARCHAR(20);
    v_initial_attached_id INT;
    v_total INT;
    v_approved INT;
    v_rejected INT;
    v_original_reviewers INT;
    v_assigned_reviewers INT;
    v_publication_copyright TEXT;
    v_next_status VARCHAR(50);
BEGIN
    -- Identificar la etapa del adjunto evaluado.
    SELECT article_attached_version
    INTO v_stage
    FROM article_attached
    WHERE article_attached_id = NEW.article_attached_id
      AND article_id = NEW.article_id
      AND article_attached_active = TRUE
      AND article_attached_delete = FALSE;

    IF v_stage IS NULL THEN
        RETURN NEW;
    END IF;

    -- ETAPA 1: evaluación inicial.
    IF v_stage = '1.0' THEN

        SELECT
            COUNT(DISTINCT user_id),
            COUNT(DISTINCT user_id) FILTER (WHERE status = 'APPROVED'),
            COUNT(DISTINCT user_id) FILTER (WHERE status = 'REJECTED')
        INTO v_total, v_approved, v_rejected
        FROM article_reviewer
        WHERE article_id = NEW.article_id
          AND article_attached_id = NEW.article_attached_id
          AND article_reviewer_active = TRUE
          AND article_reviewer_delete = FALSE;

        IF v_total = 3 AND v_approved >= 2 THEN
            v_next_status := 'ACEPTADO';

        ELSIF v_total = 3 AND v_rejected >= 2 THEN
            v_next_status := 'RECHAZADO';

        ELSE
            v_next_status := 'IN_REVIEW';
        END IF;

    ELSE
        -- Obtener los tres revisores de la evaluación inicial.
        SELECT article_attached_id
        INTO v_initial_attached_id
        FROM article_attached
        WHERE article_id = NEW.article_id
          AND article_attached_version = '1.0'
          AND article_attached_active = TRUE
          AND article_attached_delete = FALSE
        ORDER BY article_attached_id
        LIMIT 1;

        IF v_initial_attached_id IS NULL THEN
            RETURN NEW;
        END IF;

        SELECT COUNT(DISTINCT user_id)
        INTO v_original_reviewers
        FROM article_reviewer
        WHERE article_id = NEW.article_id
          AND article_attached_id = v_initial_attached_id
          AND article_reviewer_active = TRUE
          AND article_reviewer_delete = FALSE;

        -- Deben existir exactamente tres revisores originales.
        IF v_original_reviewers <> 3 THEN
            RETURN NEW;
        END IF;

        -- Contar únicamente las asignaciones de esos mismos revisores
        -- para la versión que se está evaluando.
        SELECT
            COUNT(DISTINCT current_review.user_id),
            COUNT(DISTINCT current_review.user_id)
                FILTER (WHERE current_review.status = 'APPROVED')
        INTO v_assigned_reviewers, v_approved
        FROM article_reviewer current_review
        WHERE current_review.article_id = NEW.article_id
          AND current_review.article_attached_id = NEW.article_attached_id
          AND current_review.article_reviewer_active = TRUE
          AND current_review.article_reviewer_delete = FALSE
          AND current_review.user_id IN (
              SELECT original_review.user_id
              FROM article_reviewer original_review
              WHERE original_review.article_id = NEW.article_id
                AND original_review.article_attached_id = v_initial_attached_id
                AND original_review.article_reviewer_active = TRUE
                AND original_review.article_reviewer_delete = FALSE
          );

        -- Los tres revisores deben estar asignados y aprobar.
        IF v_assigned_reviewers = 3 AND v_approved = 3 THEN

            IF v_stage = '2.0' THEN
                v_next_status := 'CON AVAL PARA PRESENTACIÓN';

            ELSIF v_stage = '3.0' THEN

                SELECT article_copyright_url
                INTO v_publication_copyright
                FROM article
                WHERE article_id = NEW.article_id;

                IF v_publication_copyright IS NOT NULL
                   AND TRIM(v_publication_copyright) <> '' THEN
                    v_next_status := 'CON AVAL PARA PUBLICACIÓN';
                END IF;

            END IF;
        END IF;
    END IF;

    -- Actualizar únicamente cuando exista un resultado definido.
    IF v_next_status IS NOT NULL THEN
        UPDATE application
        SET application_status = v_next_status,
            application_updated_at = CURRENT_TIMESTAMP
        WHERE article_id = NEW.article_id
          AND application_delete = FALSE;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_update_application_status ON article_reviewer;

CREATE TRIGGER trg_update_application_status
AFTER INSERT OR UPDATE OF status ON article_reviewer
FOR EACH ROW
EXECUTE FUNCTION fn_on_article_reviewer_verdict();