import json
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from util.auth_service import require_permission
from util.utilDB import queryDB


def _parse_json_body(request):
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _get_auth_user_id(request):
    auth_user = request.user if isinstance(request.user, dict) else {}
    user_id = auth_user.get("user_id")
    try:
        return int(user_id) if user_id is not None else None
    except (TypeError, ValueError):
        return None


@require_permission(endpoint="article", action="view")
def list_topics(request):
    """Listar temas activos."""
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    topics = queryDB("""
        SELECT
            topic_id,
            topic_subject,
            topic_description,
            topic_active,
            topic_created_at,
            topic_updated_at
        FROM topic
        WHERE topic_active = TRUE
          AND topic_delete = FALSE
        ORDER BY topic_id ASC
    """, None)

    return JsonResponse({
        "success": True,
        "message": "Temas obtenidos con éxito.",
        "data": topics,
    }, status=200)


@require_permission(endpoint="article", action="view")
def get_topic(request, topic_id):
    """Obtener detalle de un tema por ID."""
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    rows = queryDB("""
        SELECT
            topic_id,
            topic_subject,
            topic_description,
            topic_active,
            topic_created_at,
            topic_updated_at
        FROM topic
        WHERE topic_id = %s
          AND topic_delete = FALSE
        LIMIT 1
    """, [topic_id])

    if not rows:
        return JsonResponse({
            "success": False,
            "message": "Tópico no encontrado.",
            "data": None,
        }, status=404)

    return JsonResponse({
        "success": True,
        "message": "Tópico obtenido con éxito.",
        "data": rows[0],
    }, status=200)


@csrf_exempt
@require_permission(endpoint="article", action="create")
def create_topic(request):
    """Crear un nuevo tópico."""
    if request.method != "POST":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    body = _parse_json_body(request)
    if body is None:
        return JsonResponse({
            "success": False,
            "message": "Cuerpo JSON inválido.",
            "data": None,
        }, status=400)

    subject = str(body.get("topic_subject") or "").strip()
    description_raw = body.get("topic_description")
    description = str(description_raw).strip() if description_raw is not None else None
    if description == "":
        description = None

    if not subject:
        return JsonResponse({
            "success": False,
            "message": "El nombre del tópico (topic_subject) es obligatorio.",
            "data": None,
        }, status=400)

    if len(subject) > 150:
        return JsonResponse({
            "success": False,
            "message": "El nombre del tópico no puede superar los 150 caracteres.",
            "data": None,
        }, status=400)

    existing = queryDB("""
        SELECT topic_id
        FROM topic
        WHERE LOWER(TRIM(topic_subject)) = LOWER(%s)
          AND topic_delete = FALSE
        LIMIT 1
    """, [subject])

    if existing:
        return JsonResponse({
            "success": False,
            "message": "Ya existe un tópico activo con ese nombre.",
            "data": None,
        }, status=409)

    user_id = _get_auth_user_id(request)

    created = queryDB("""
        INSERT INTO topic (
            topic_subject,
            topic_description,
            topic_active,
            topic_delete,
            topic_created_by,
            topic_created_at
        )
        VALUES (%s, %s, TRUE, FALSE, %s, CURRENT_TIMESTAMP)
        RETURNING
            topic_id,
            topic_subject,
            topic_description,
            topic_active,
            topic_created_at
    """, [subject, description, user_id])

    return JsonResponse({
        "success": True,
        "message": "Tópico creado con éxito.",
        "data": created[0] if created else None,
    }, status=201)


@csrf_exempt
@require_permission(endpoint="article", action="update")
def update_topic(request, topic_id):
    """Actualizar un tópico existente."""
    if request.method not in ("PUT", "PATCH"):
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    body = _parse_json_body(request)
    if body is None:
        return JsonResponse({
            "success": False,
            "message": "Cuerpo JSON inválido.",
            "data": None,
        }, status=400)

    current_rows = queryDB("""
        SELECT topic_id, topic_subject, topic_description, topic_active
        FROM topic
        WHERE topic_id = %s
          AND topic_delete = FALSE
        LIMIT 1
    """, [topic_id])

    if not current_rows:
        return JsonResponse({
            "success": False,
            "message": "Tópico no encontrado.",
            "data": None,
        }, status=404)

    current = current_rows[0]

    if "topic_subject" in body:
        subject = str(body.get("topic_subject") or "").strip()
        if not subject:
            return JsonResponse({
                "success": False,
                "message": "El nombre del tópico (topic_subject) no puede estar vacío.",
                "data": None,
            }, status=400)
        if len(subject) > 150:
            return JsonResponse({
                "success": False,
                "message": "El nombre del tópico no puede superar los 150 caracteres.",
                "data": None,
            }, status=400)

        duplicate = queryDB("""
            SELECT topic_id
            FROM topic
            WHERE LOWER(TRIM(topic_subject)) = LOWER(%s)
              AND topic_id <> %s
              AND topic_delete = FALSE
            LIMIT 1
        """, [subject, topic_id])
        if duplicate:
            return JsonResponse({
                "success": False,
                "message": "Ya existe otro tópico con ese nombre.",
                "data": None,
            }, status=409)
    else:
        subject = current["topic_subject"]

    if "topic_description" in body:
        desc_raw = body.get("topic_description")
        description = str(desc_raw).strip() if desc_raw is not None else None
        if description == "":
            description = None
    else:
        description = current["topic_description"]

    if "topic_active" in body and isinstance(body.get("topic_active"), bool):
        is_active = body["topic_active"]
    else:
        is_active = current["topic_active"]

    user_id = _get_auth_user_id(request)

    updated = queryDB("""
        UPDATE topic
        SET topic_subject = %s,
            topic_description = %s,
            topic_active = %s,
            topic_updated_by = %s,
            topic_updated_at = CURRENT_TIMESTAMP
        WHERE topic_id = %s
          AND topic_delete = FALSE
        RETURNING
            topic_id,
            topic_subject,
            topic_description,
            topic_active,
            topic_created_at,
            topic_updated_at
    """, [subject, description, is_active, user_id, topic_id])

    return JsonResponse({
        "success": True,
        "message": "Tópico actualizado con éxito.",
        "data": updated[0] if updated else None,
    }, status=200)


@csrf_exempt
@require_permission(endpoint="article", action="delete")
def delete_topic(request, topic_id):
    """Eliminar lógicamente un tópico."""
    if request.method != "DELETE":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    existing = queryDB("""
        SELECT topic_id
        FROM topic
        WHERE topic_id = %s
          AND topic_delete = FALSE
        LIMIT 1
    """, [topic_id])

    if not existing:
        return JsonResponse({
            "success": False,
            "message": "Tópico no encontrado.",
            "data": None,
        }, status=404)

    linked_articles = queryDB("""
        SELECT COUNT(*)::INT AS total
        FROM article
        WHERE topic_id = %s
          AND article_delete = FALSE
    """, [topic_id])

    if linked_articles and linked_articles[0].get("total", 0) > 0:
        return JsonResponse({
            "success": False,
            "message": "No se puede eliminar el tópico porque tiene artículos asociados.",
            "data": None,
        }, status=409)

    linked_schedules = queryDB("""
        SELECT COUNT(*)::INT AS total
        FROM schedule
        WHERE topic_id = %s
    """, [topic_id])

    if linked_schedules and linked_schedules[0].get("total", 0) > 0:
        return JsonResponse({
            "success": False,
            "message": "No se puede eliminar el tópico porque está programado en la agenda de un evento.",
            "data": None,
        }, status=409)

    user_id = _get_auth_user_id(request)

    queryDB("""
        UPDATE topic
        SET topic_active = FALSE,
            topic_delete = TRUE,
            topic_updated_by = %s,
            topic_updated_at = CURRENT_TIMESTAMP
        WHERE topic_id = %s
    """, [user_id, topic_id])

    return JsonResponse({
        "success": True,
        "message": "Tópico eliminado con éxito.",
        "data": {"topic_id": topic_id},
    }, status=200)