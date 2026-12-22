import json

from django.http import JsonResponse
from django.utils import timezone

from article.models import Article
from event.models import Event
from util.auth_service import require_permission
from util.utilDB import queryDB

from .models import Application


def _parse_body(request):
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _error(message, status):
    return JsonResponse({"success": False, "message": message, "data": None}, status=status)


def _is_application_open(event):
    """Valida si el evento aún acepta postulaciones usando event_application_date o event_end_date."""
    today = timezone.localtime(timezone.now()).date()
    if event.event_application_date is not None:
        return today <= event.event_application_date
    return today <= event.event_end_date


@require_permission(endpoint="application", action="view")
def list_applications(request):
    """GET /api/v1/application - Lista postulaciones segmentadas por perfil con filtros opcionales."""
    if request.method != "GET":
        return _error("Método no permitido.", 405)

    profile = str(request.user.get("profile_id"))
    user_id = request.user.get("user_id")

    where_clauses = [
        "ap.application_active = true",
        "ap.application_delete = false",
        "ar.article_active = true",
        "ar.article_delete = false",
    ]
    params = []

    match profile:
        case "1":
            pass
        case "2":
            where_clauses.append("""
                EXISTS (
                    SELECT 1 FROM article_reviewer rv
                    WHERE rv.article_id = ap.article_id
                      AND rv.user_id = %s
                      AND rv.article_reviewer_active = true
                      AND rv.article_reviewer_delete = false
                )
            """)
            params.append(user_id)
        case "3":
            where_clauses.append("ar.article_created_by = %s")
            params.append(user_id)
        case _:
            return _error("No tienes permisos para esta acción.", 403)

    event_id = (request.GET.get("event_id") or "").strip()
    if event_id.isdigit():
        where_clauses.append("ap.event_id = %s")
        params.append(int(event_id))

    article_id = (request.GET.get("article_id") or "").strip()
    if article_id.isdigit():
        where_clauses.append("ap.article_id = %s")
        params.append(int(article_id))

    application_status = (request.GET.get("application_status") or "").strip()
    if application_status:
        where_clauses.append("ap.application_status = %s")
        params.append(application_status)

    where_sql = " AND ".join(where_clauses)
    rows = queryDB(f"""
        SELECT
            ap.application_id,
            ap.article_id,
            ar.article_subject,
            ar.topic_id,
            tp.topic_subject,
            ap.event_id,
            ev.event_name,
            ev.event_date,
            ev.event_end_date,
            ev.event_application_date,
            ev.event_review_end_date,
            ev.event_fix_application_date,
            ev.event_fix_review_end_date,
            ev.event_post_date,
            ev.event_review_post_date,
            ev.event_post_schedule,
            ap.application_status,
            ap.application_active,
            ap.application_created_by,
            ap.application_created_at
        FROM application ap
        INNER JOIN article ar ON ar.article_id = ap.article_id
        INNER JOIN topic tp ON tp.topic_id = ar.topic_id
        INNER JOIN event ev ON ev.event_id = ap.event_id
        WHERE {where_sql}
        ORDER BY ap.application_id DESC
    """, params if params else None)

    return JsonResponse({
        "success": True,
        "message": "Postulaciones obtenidas con éxito.",
        "data": rows,
    }, status=200)


@require_permission(endpoint="application", action="view")
def detail_application(request, application_id):
    """GET /api/v1/application/<application_id> - Detalle de una postulación."""
    if request.method != "GET":
        return _error("Método no permitido.", 405)

    profile = str(request.user.get("profile_id"))
    user_id = request.user.get("user_id")

    where_clauses = [
        "ap.application_id = %s",
        "ap.application_active = true",
        "ap.application_delete = false",
    ]
    params = [application_id]

    match profile:
        case "1":
            pass
        case "2":
            where_clauses.append("""
                EXISTS (
                    SELECT 1 FROM article_reviewer rv
                    WHERE rv.article_id = ap.article_id
                      AND rv.user_id = %s
                      AND rv.article_reviewer_active = true
                      AND rv.article_reviewer_delete = false
                )
            """)
            params.append(user_id)
        case "3":
            where_clauses.append("ar.article_created_by = %s")
            params.append(user_id)
        case _:
            return _error("No tienes permisos para esta acción.", 403)

    where_sql = " AND ".join(where_clauses)
    rows = queryDB(f"""
        SELECT
            ap.application_id,
            ap.article_id,
            ar.article_subject,
            ar.topic_id,
            tp.topic_subject,
            ap.event_id,
            ev.event_name,
            ev.event_date,
            ev.event_end_date,
            ev.event_application_date,
            ev.event_review_end_date,
            ev.event_fix_application_date,
            ev.event_fix_review_end_date,
            ev.event_post_date,
            ev.event_review_post_date,
            ev.event_post_schedule,
            ap.application_status,
            ap.application_active,
            ap.application_created_by,
            ap.application_created_at
        FROM application ap
        INNER JOIN article ar ON ar.article_id = ap.article_id
        INNER JOIN topic tp ON tp.topic_id = ar.topic_id
        INNER JOIN event ev ON ev.event_id = ap.event_id
        WHERE {where_sql}
        LIMIT 1
    """, params)

    if not rows:
        return _error("Postulación no encontrada.", 404)

    return JsonResponse({
        "success": True,
        "message": "Postulación obtenida con éxito.",
        "data": rows[0],
    }, status=200)


@require_permission(endpoint="application", action="create")
def create_application(request):
    """Postular un artículo a un evento. Solo el autor dueño del artículo y una sola postulación activa por artículo."""
    if request.method != "POST":
        return _error("Método no permitido.", 405)

    user_id = request.user.get("user_id")
    if str(request.user.get("profile_id")) != "3":
        return _error("No tienes permisos para esta acción.", 403)

    data = _parse_body(request)
    article_id = data.get("article_id")
    event_id = data.get("event_id")
    if not _is_id(article_id) or not _is_id(event_id):
        return _error("Los campos article_id y event_id son obligatorios.", 400)

    try:
        article = Article.objects.get(
            pk=article_id,
            article_created_by_id=user_id,
            article_active=True,
            article_delete=False,
        )
    except Article.DoesNotExist:
        return _error("Artículo no encontrado.", 404)

    try:
        event = Event.objects.get(pk=event_id)
    except Event.DoesNotExist:
        return _error("Evento no encontrado.", 404)

    if not _is_application_open(event):
        if event.event_application_date is not None:
            return _error(
                f"La fecha límite de postulación ({event.event_application_date.isoformat()}) ya cerró.",
                400,
            )
        return _error("El evento ya finalizó.", 400)

    # Un artículo solo puede tener una postulación activa (a un único evento).
    if Application.objects.filter(
        article=article,
        application_active=True,
        application_delete=False,
    ).exists():
        return _error("El artículo ya está postulado a un evento.", 409)

    application = Application.objects.create(
        article=article,
        event=event,
        application_created_by_id=user_id,
    )

    return JsonResponse({
        "success": True,
        "message": "Artículo postulado con éxito.",
        "data": application.to_dict(),
    }, status=201)


@require_permission(endpoint="application", action="update")
def update_application(request, application_id):
    """PUT/PATCH /api/v1/application/<application_id>/update - Actualiza una postulación."""
    if request.method not in ("PUT", "PATCH"):
        return _error("Método no permitido.", 405)

    profile = str(request.user.get("profile_id"))
    user_id = request.user.get("user_id")

    application = Application.objects.select_related("article", "event").filter(
        pk=application_id,
        application_active=True,
        application_delete=False,
    ).first()
    if not application:
        return _error("Postulación no encontrada.", 404)

    if profile == "3" and application.article.article_created_by_id != user_id:
        return _error("No tienes permisos para esta acción.", 403)
    if profile not in ("1", "3"):
        return _error("No tienes permisos para esta acción.", 403)

    data = _parse_body(request)

    if "event_id" in data:
        new_event_id = data.get("event_id")
        if not _is_id(new_event_id):
            return _error("El campo event_id no es válido.", 400)
        new_event = Event.objects.filter(pk=new_event_id).first()
        if not new_event:
            return _error("Evento no encontrado.", 404)
        if not _is_application_open(new_event):
            return _error("El evento seleccionado ya no acepta postulaciones.", 400)
        application.event = new_event

    if "application_status" in data and profile == "1":
        new_status = str(data.get("application_status") or "").strip()
        if not new_status:
            return _error("El campo application_status no puede estar vacío.", 400)
        application.application_status = new_status

    application.application_updated_by_id = user_id
    application.application_updated_at = timezone.now()
    application.save()

    return JsonResponse({
        "success": True,
        "message": "Postulación actualizada con éxito.",
        "data": application.to_dict(),
    }, status=200)


@require_permission(endpoint="application", action="delete")
def delete_application(request, application_id):
    """DELETE /api/v1/application/<application_id>/delete - Borrado lógico de una postulación."""
    if request.method not in ("DELETE", "POST"):
        return _error("Método no permitido.", 405)

    profile = str(request.user.get("profile_id"))
    user_id = request.user.get("user_id")

    application = Application.objects.select_related("article").filter(
        pk=application_id,
        application_active=True,
        application_delete=False,
    ).first()
    if not application:
        return _error("Postulación no encontrada.", 404)

    if profile == "3":
        if application.article.article_created_by_id != user_id:
            return _error("No tienes permisos para esta acción.", 403)
        if application.application_status not in ("PENDING", "IN_REVIEW"):
            return _error("No es posible cancelar una postulación que ya tiene veredicto.", 409)
    elif profile != "1":
        return _error("No tienes permisos para esta acción.", 403)

    application.application_active = False
    application.application_delete = True
    application.application_updated_by_id = user_id
    application.application_updated_at = timezone.now()
    application.save(update_fields=[
        "application_active",
        "application_delete",
        "application_updated_by",
        "application_updated_at",
    ])

    return JsonResponse({
        "success": True,
        "message": "Postulación eliminada con éxito.",
        "data": None,
    }, status=200)
