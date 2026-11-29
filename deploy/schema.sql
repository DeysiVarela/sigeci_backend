-- ==============================================================================
-- SCHEMA SQL: SIGECI - Sistema de Gestión de Congresos / Eventos e Investigaciones
-- Generado a partir de: desarrollo-1-db.drawio.svg
-- Motor de Base de Datos: PostgreSQL (Supabase Compatible)
-- ==============================================================================

-- Extensiones útiles para UUIDs y funciones criptográficas si son requeridas
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ==============================================================================
-- 1. TABLA: profile
-- Roles o perfiles del sistema (e.g., ADMIN, MEMBER, AUTHOR)
-- ==============================================================================
CREATE TABLE profile(
    profile_id SERIAL PRIMARY KEY,
    profile_name VARCHAR(60) NOT NULL,
    profile_active BOOLEAN NOT NULL DEFAULT TRUE,
    profile_delete BOOLEAN NOT NULL DEFAULT FALSE
);

COMMENT ON TABLE profile IS 'Perfiles/Roles del sistema (ADMIN, MEMBER, AUTHOR)';

-- ==============================================================================
-- 2. TABLA: users
-- Usuarios del sistema con soporte para autenticación local o externa (GMAIL | ACCOUNT)
-- ==============================================================================
CREATE TABLE users(
    user_id SERIAL PRIMARY KEY,
    user_name VARCHAR(60) NOT NULL,
    user_lastname VARCHAR(60) NOT NULL,
    user_password TEXT NOT NULL,
    user_email VARCHAR(120) NOT NULL UNIQUE,
    user_provider VARCHAR(60) NOT NULL DEFAULT 'ACCOUNT' CHECK (user_provider IN ('GMAIL', 'ACCOUNT')),
    profile_id INT NOT NULL REFERENCES profile (profile_id),
    user_active BOOLEAN NOT NULL DEFAULT TRUE,
    user_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    user_created_by INT REFERENCES users (user_id),
    user_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    user_updated_by INT REFERENCES users (user_id),
    user_updated_at timestamp with time zone
);

COMMENT ON TABLE users IS 'Usuarios registrados con método de autenticación y auditoría';

-- ==============================================================================
-- 3. TABLA: profile_action
-- Permisos y acciones asignadas a cada perfil sobre los módulos
-- Módulos (action): 'article', 'event', 'application'
-- Permisos (permissions): 'view|create|update|delete|active|inactive|download'
-- ==============================================================================
CREATE TABLE profile_action(
    profile_action_id SERIAL PRIMARY KEY,
    profile_id INT NOT NULL REFERENCES profile (profile_id),
    profile_action_action VARCHAR(60) NOT NULL,      -- 'article' | 'event' | 'application'
    profile_action_visibility BOOLEAN NOT NULL DEFAULT TRUE,
    profile_action_permissions VARCHAR(60) NOT NULL, -- 'view|create|update|delete|active|inactive|download'
    profile_action_order int NOT NULL,
    profile_active BOOLEAN NOT NULL DEFAULT TRUE,
    profile_delete BOOLEAN NOT NULL DEFAULT FALSE
);

COMMENT ON TABLE profile_action IS 'Permisos y acciones matriciales por perfil';

-- ==============================================================================
-- 4. TABLA: topic
-- Áreas temáticas / tópicos para clasificar artículos y agendas
-- ==============================================================================
CREATE TABLE topic(
    topic_id SERIAL PRIMARY KEY,
    topic_subject VARCHAR(150) NOT NULL,
    topic_description TEXT,
    topic_active BOOLEAN NOT NULL DEFAULT TRUE,
    topic_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    topic_created_by INT REFERENCES users (user_id),
    topic_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    topic_updated_by INT REFERENCES users (user_id),
    topic_updated_at timestamp with time zone
);

COMMENT ON TABLE topic IS 'Tópicos o áreas temáticas de investigación';

INSERT INTO topic (topic_id, topic_subject, topic_description, topic_active, topic_created_at)
VALUES 
    (1, 'Inteligencia Artificial', 'Redes neuronales y visión por computadora', true, CURRENT_TIMESTAMP),
    (2, 'Ciberseguridad', 'Criptografía y seguridad en sistemas distribuidos', true, CURRENT_TIMESTAMP),
    (3, 'Ingeniería de Software', 'Metodologías ágiles y gestión de proyectos', true, CURRENT_TIMESTAMP)
ON CONFLICT (topic_id) DO NOTHING;

-- ==============================================================================
-- 5. TABLA: article
-- Artículos o ponencias científicas enviadas por los autores
-- ==============================================================================
CREATE TABLE article(
    article_id SERIAL PRIMARY KEY,
    article_subject VARCHAR(255) NOT NULL,
    article_description TEXT,
    topic_id INT NOT NULL REFERENCES topic (topic_id),
    article TEXT NOT NULL,                           -- Contenido o cuerpo del artículo
    article_date timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    article_copyright_url TEXT,
    article_active BOOLEAN NOT NULL DEFAULT TRUE,
    article_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    article_created_by INT REFERENCES users (user_id), -- Autor / creador del artículo
    article_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    article_updated_by INT REFERENCES users (user_id),
    article_updated_at timestamp with time zone
);

COMMENT ON TABLE article IS 'Artículos científicos postulados';

-- ==============================================================================
-- 6. TABLA: coauthor
-- Coautores asociados a un artículo científico
-- ==============================================================================
CREATE TABLE coauthor(
    coauthor_id SERIAL PRIMARY KEY,
    article_id INT NOT NULL REFERENCES article (article_id) ON DELETE CASCADE,
    coauthor_fullname VARCHAR(150) NOT NULL,
    coauthor_email VARCHAR(120) NOT NULL,
    coauthor_collage VARCHAR(200),
    coauthor_active BOOLEAN NOT NULL DEFAULT TRUE,
    coauthor_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    coauthor_created_by INT REFERENCES users (user_id),
    coauthor_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    coauthor_updated_by INT REFERENCES users (user_id),
    coauthor_updated_at timestamp with time zone
);

COMMENT ON TABLE coauthor IS 'Coautores vinculados a los artículos científicos';

-- ==============================================================================
-- 7. TABLA: article_attached
-- Versiones y adjuntos (documentos/archivos PDF/Word) del artículo
-- ==============================================================================
CREATE TABLE article_attached(
    article_attached_id SERIAL PRIMARY KEY,
    article_id INT NOT NULL REFERENCES article (article_id) ON DELETE CASCADE,
    article_attached_url TEXT NOT NULL,
    article_attached_version VARCHAR(20) NOT NULL DEFAULT '1.0',
    article_attached_active BOOLEAN NOT NULL DEFAULT TRUE,
    article_attached_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    article_attached_created_by INT REFERENCES users (user_id),
    article_attached_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    article_attached_updated_by INT REFERENCES users (user_id),
    article_attached_updated_at timestamp with time zone
);

COMMENT ON TABLE article_attached IS 'Archivos adjuntos y control de versiones del artículo';

-- ==============================================================================
-- 8. TABLA: article_reviewer
-- Evaluaciones asignadas a revisores sobre un artículo y su adjunto
-- Veredicto en diagrama: 'REJECTED' | 'APPROVED' (estados previos: 'IN_REVIEW' | 'PENDING')
-- ==============================================================================
CREATE TABLE article_reviewer(
    article_reviewer_id SERIAL PRIMARY KEY,
    article_id INT NOT NULL REFERENCES article (article_id) ON DELETE CASCADE,
    article_attached_id INT REFERENCES article_attached (article_attached_id),
    user_id INT NOT NULL REFERENCES users (user_id),
    status VARCHAR(50) NOT NULL DEFAULT 'IN_REVIEW' CHECK (status IN ('REJECTED', 'APPROVED', 'IN_REVIEW', 'PENDING')),
    comment TEXT,
    article_reviewer_active BOOLEAN NOT NULL DEFAULT TRUE,
    article_reviewer_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    article_reviewer_created_by INT REFERENCES users (user_id),
    article_reviewer_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    article_reviewer_updated_by INT REFERENCES users (user_id),
    article_reviewer_updated_at timestamp with time zone
);

COMMENT ON TABLE article_reviewer IS 'Asignaciones de revisión y veredictos (REJECTED | APPROVED) de artículos';

-- ==============================================================================
-- 9. TABLA: event
-- Congresos, conferencias o eventos académicos y sus ventanas de fechas
-- Nota del diagrama en event_date: "Restriccion: dia de semana" (Lunes=1 .. Viernes=5)
-- ==============================================================================
CREATE TABLE event(
    event_id SERIAL PRIMARY KEY,
    event_name VARCHAR(200) NOT NULL,
    event_description TEXT,
    event_address VARCHAR(255),
    event_date timestamp with time zone NOT NULL
        CONSTRAINT chk_event_date_weekday CHECK (EXTRACT(ISODOW FROM event_date) BETWEEN 1 AND 5),
    event_application_date timestamp with time zone NOT NULL,
    event_review_end_date timestamp with time zone NOT NULL,
    event_fix_application_date timestamp with time zone,
    event_fix_review_end_date timestamp with time zone,
    event_post_date timestamp with time zone,
    event_review_post_date timestamp with time zone,
    event_post_schedule timestamp with time zone,
    event_active BOOLEAN NOT NULL DEFAULT TRUE,
    event_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    event_created_by INT REFERENCES users (user_id),
    event_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    event_updated_by INT REFERENCES users (user_id),
    event_updated_at timestamp with time zone
);

COMMENT ON TABLE event IS 'Eventos, congresos y cronograma de fechas de postulación/revisión';

-- ==============================================================================
-- 10. TABLA: application
-- Postulación del artículo a un evento académico específico
-- ==============================================================================
CREATE TABLE application(
    application_id SERIAL PRIMARY KEY,
    article_id INT NOT NULL REFERENCES article (article_id),
    event_id INT NOT NULL REFERENCES event (event_id),
    application_status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
    application_active BOOLEAN NOT NULL DEFAULT TRUE,
    application_delete BOOLEAN NOT NULL DEFAULT FALSE,

    -- Columnas de Auditoría (Definición: ...)
    application_created_by INT REFERENCES users (user_id),
    application_created_at timestamp with time zone NOT NULL DEFAULT CURRENT_TIMESTAMP,
    application_updated_by INT REFERENCES users (user_id),
    application_updated_at timestamp with time zone
);

COMMENT ON TABLE application IS 'Postulaciones/Aplicaciones de artículos a eventos';

-- ==============================================================================
-- 11. TABLA: schedule
-- Cronograma y programación de presentaciones en el evento
-- ==============================================================================
CREATE TABLE schedule(
    schedule_id SERIAL PRIMARY KEY,
    event_id INT NOT NULL REFERENCES event (event_id),
    topic_id INT REFERENCES topic (topic_id),
    application_id INT REFERENCES application (application_id),
    schedule_hour TIME NOT NULL
);

COMMENT ON TABLE schedule IS 'Cronograma y agenda horaria de presentaciones';

-- ==============================================================================
-- ÍNDICES DE RENDIMIENTO (Performance Indexes)
-- ==============================================================================
CREATE INDEX IF NOT EXISTS idx_users_email ON users(user_email);
CREATE INDEX IF NOT EXISTS idx_users_profile ON users(profile_id);
CREATE INDEX IF NOT EXISTS idx_profile_action_profile ON profile_action(profile_id);
CREATE INDEX IF NOT EXISTS idx_article_topic ON article(topic_id);
CREATE INDEX IF NOT EXISTS idx_coauthor_article ON coauthor(article_id);
CREATE INDEX IF NOT EXISTS idx_article_attached_article ON article_attached(article_id);
CREATE INDEX IF NOT EXISTS idx_article_reviewer_article ON article_reviewer(article_id);
CREATE INDEX IF NOT EXISTS idx_article_reviewer_attached ON article_reviewer(article_attached_id);
CREATE INDEX IF NOT EXISTS idx_article_reviewer_user ON article_reviewer(user_id);
CREATE INDEX IF NOT EXISTS idx_application_article ON application(article_id);
CREATE INDEX IF NOT EXISTS idx_application_event ON application(event_id);
CREATE INDEX IF NOT EXISTS idx_schedule_event ON schedule(event_id);
CREATE INDEX IF NOT EXISTS idx_schedule_topic ON schedule(topic_id);
CREATE INDEX IF NOT EXISTS idx_schedule_application ON schedule(application_id);

-- ==============================================================================
-- TRIGGERS Y FUNCIONES RECOMENDADAS (Según notas del diagrama)
-- ==============================================================================

-- 1. Trigger para actualizar el estado de la postulación a 'IN_REVIEW' al agregar nueva versión adjunta
-- (Nota del diagrama en article_attached: "Actualicemos la version - Articulo lo debemos actualizar a revision")
CREATE OR REPLACE FUNCTION fn_on_new_article_attached()
RETURNS TRIGGER AS $$
BEGIN
    UPDATE application
    SET application_status = 'IN_REVIEW',
        application_updated_at = CURRENT_TIMESTAMP
    WHERE article_id = NEW.article_id
      AND application_delete = FALSE;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_new_article_attached ON article_attached;
CREATE TRIGGER trg_new_article_attached
AFTER INSERT ON article_attached
FOR EACH ROW
EXECUTE FUNCTION fn_on_new_article_attached();

-- 2. Trigger de actualización de estados de la aplicación al registrar veredicto del revisor
-- (Nota del diagrama en article_reviewer: "Disparar trigger de actualizacion de estados de la aplicacion")
CREATE OR REPLACE FUNCTION fn_on_article_reviewer_verdict()
RETURNS TRIGGER AS $$
DECLARE
    v_total_active INT;
    v_approved INT;
    v_rejected INT;
    v_next_status VARCHAR(50);
BEGIN
    SELECT
        COUNT(*),
        COUNT(*) FILTER (WHERE status = 'APPROVED'),
        COUNT(*) FILTER (WHERE status = 'REJECTED')
    INTO v_total_active, v_approved, v_rejected
    FROM article_reviewer
    WHERE article_id = NEW.article_id
      AND article_reviewer_active = TRUE
      AND article_reviewer_delete = FALSE;

    IF v_rejected > 0 THEN
        v_next_status := 'REJECTED';
    ELSIF v_total_active > 0 AND v_approved = v_total_active THEN
        v_next_status := 'APPROVED';
    ELSE
        v_next_status := 'IN_REVIEW';
    END IF;

    UPDATE application
    SET application_status = v_next_status,
        application_updated_at = CURRENT_TIMESTAMP
    WHERE article_id = NEW.article_id
      AND application_delete = FALSE;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_update_application_status ON article_reviewer;
CREATE TRIGGER trg_update_application_status
AFTER INSERT OR UPDATE OF status ON article_reviewer
FOR EACH ROW
EXECUTE FUNCTION fn_on_article_reviewer_verdict();
