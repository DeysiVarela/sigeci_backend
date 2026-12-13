# Documentación técnica: Trigger de Article Reviewer

## 1. Información general

- **Proyecto:** SIGECI - Gestor de conferencias.
- **Módulo:** Backend.
- **Tarea:** Trigger de article reviewer.
- **Archivo principal:** `deploy/schema.sql`.
- **Archivo SQL de pruebas:** `docs/triggers_test.sql`.
- **Base de datos de pruebas:** `sigeci_triggers_test` (PostgreSQL local).

## 2. Objetivo

Automatizar la actualización del estado de una postulación a partir de la creación de versiones de artículos y de las decisiones registradas por los revisores del comité científico.

La lógica contempla tres etapas: evaluación inicial, aval para presentación y aval para publicación.

## 3. Componentes implementados

### 3.1. Función fn_on_new_article_attached()

Se ejecuta cuando se inserta un registro en `article_attached`.

Identifica la versión inicial del artículo (`1.0`) y actualiza el estado de las postulaciones asociadas al artículo a `IN_REVIEW`.

Las versiones posteriores no modifican automáticamente el estado alcanzado por la postulación.

### 3.2. Trigger trg_new_article_attached

- **Tabla:** `article_attached`.
- **Evento:** `AFTER INSERT`.
- **Frecuencia:** `FOR EACH ROW`.
- **Función ejecutada:** `fn_on_new_article_attached()`.

Ejecuta automáticamente la lógica de actualización cuando se registra un archivo adjunto.

### 3.3. Función fn_on_article_reviewer_verdict()

Identifica la versión del artículo evaluado y determina si se cumplen las condiciones para actualizar el estado de la postulación.

#### Etapa inicial: versión 1.0

Se consideran los tres revisores asignados:

- Dos o más aprobaciones (`APPROVED`): `ACEPTADO`.
- Dos o más rechazos (`REJECTED`): `RECHAZADO`.
- Mientras no se alcance alguno de esos resultados: `IN_REVIEW`.

#### Etapa de presentación: versión 2.0

Se identifican los tres revisores originales de la versión `1.0`.

Los tres deben estar asignados a la nueva versión y registrar una aprobación (`APPROVED`) para que la postulación cambie a:

`CON AVAL PARA PRESENTACIÓN`

#### Etapa de publicación: versión 3.0

Se conservan los tres revisores originales.

Para otorgar el aval de publicación se requiere:

- Los tres revisores deben estar asignados a la versión `3.0`.
- Los tres deben aprobar.
- El artículo debe tener una URL de cesión de derechos de autor (`article_copyright_url`) no nula ni vacía.

Cuando se cumplen las condiciones, el estado cambia a:

`CON AVAL PARA PUBLICACIÓN`

### 3.4. Trigger trg_update_application_status

- **Tabla:** `article_reviewer`.
- **Eventos:** `AFTER INSERT OR UPDATE OF status`.
- **Frecuencia:** `FOR EACH ROW`.
- **Función ejecutada:** `fn_on_article_reviewer_verdict()`.

Evalúa automáticamente los votos cuando se inserta una asignación o se modifica su estado.

## 4. Flujo general

1. Se registra el artículo y su versión inicial `1.0`.
2. El trigger de `article_attached` establece el estado `IN_REVIEW`.
3. Se asignan tres revisores.
4. Los revisores registran sus decisiones.
5. El trigger de `article_reviewer` evalúa los votos.
6. Con dos aprobaciones se alcanza `ACEPTADO`; con dos rechazos se alcanza `RECHAZADO`.
7. Después de la aceptación inicial, se registra la versión `2.0` para solicitar el aval de presentación.
8. Los tres revisores originales deben aprobar la versión `2.0`.
9. Posteriormente se registra la versión `3.0` y el documento de cesión de derechos.
10. Los tres revisores originales deben aprobar la versión `3.0` para obtener el aval de publicación.

## 5. Consideraciones técnicas

- La versión del artículo se identifica mediante `article_attached_version`.
- Los votos individuales se almacenan en `article_reviewer.status`.
- El estado general se almacena en `application.application_status`.
- Se consideran asignaciones activas y no eliminadas.
- Para las versiones `2.0` y `3.0` se conservan los revisores originales de la versión `1.0`.
- La función actualiza las postulaciones activas relacionadas mediante `article_id`.
- El modelo actual no incluye una relación directa entre `article_reviewer` y una postulación específica. Por ello, cuando un artículo tiene varias postulaciones, la actualización puede afectar a más de una.

## 6. Plan y resultados de las pruebas

Las pruebas se ejecutaron en una base de datos PostgreSQL local e independiente, denominada `sigeci_triggers_test`.

Se utilizaron datos ficticios y las definiciones originales de las funciones y triggers extraídas de `deploy/schema.sql`.

| Código | Escenario | Resultado esperado | Resultado obtenido |
|---|---|---|---|
| P01 | Insertar versión 1.0 | IN_REVIEW | IN_REVIEW |
| P02 | Dos aprobaciones iniciales | ACEPTADO | ACEPTADO |
| P03 | Dos rechazos iniciales | RECHAZADO | RECHAZADO |
| P04 | Un voto aprobado, uno rechazado y uno pendiente | IN_REVIEW | IN_REVIEW |
| P05 | Los tres revisores originales aprueban versión 2.0 | CON AVAL PARA PRESENTACIÓN | CON AVAL PARA PRESENTACIÓN |
| P06 | Versión 3.0 aprobada sin documento de cesión | No otorgar aval de publicación | Se conservó el aval de presentación |
| P07 | Versión 3.0 aprobada con documento de cesión | CON AVAL PARA PUBLICACIÓN | CON AVAL PARA PUBLICACIÓN |
| P08 | Un revisor diferente participa en versión 2.0 | No otorgar aval de presentación | Se conservó ACEPTADO |

**Resultado general:** 8 de 8 escenarios ejecutados satisfactoriamente.

### Observaciones durante las pruebas

- Se verificó la instalación de los dos triggers mediante `information_schema.triggers`.
- Se detectó una diferencia de codificación entre `client_encoding` (`WIN1252`) y `server_encoding` (`UTF8`). Se corrigió la conexión de prueba y se verificó la representación UTF-8 de los estados con tildes.
- En P08 se comprobó que un revisor diferente no completa el conjunto de los tres revisores originales y, por tanto, no se concede el aval de presentación.
- Las pruebas se realizaron con tablas mínimas de prueba. No constituyen una prueba integral de toda la aplicación Django.

## 7. Evidencias

Las evidencias del desarrollo, implementación y pruebas de los triggers
se encuentran consolidadas en el siguiente documento:

[Ver seguimiento de evidencias de los triggers SIGECI](evidencias/seguimiento_triggers_SIGECI.pdf)

El documento contiene capturas del código SQL, creación de la base
de datos local, instalación y verificación de los triggers, así como
evidencias de la documentación y pruebas funcionales.

## 8. Conclusión

La implementación utiliza funciones y triggers de PostgreSQL para automatizar la evaluación de las decisiones del comité científico y la actualización del estado general de las postulaciones.

Las pruebas locales permitieron verificar los umbrales de aprobación y rechazo de la evaluación inicial, la continuidad de los revisores originales en las etapas posteriores y la validación del documento de cesión de derechos para el aval de publicación.

Los ocho escenarios definidos se ejecutaron satisfactoriamente en el entorno aislado de pruebas.

La base de datos de producción de Supabase no fue modificada durante estas pruebas.
