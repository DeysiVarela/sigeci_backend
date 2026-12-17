import json

from django.http import JsonResponse
from django.utils import timezone

from article.models import Article
from event.models import Event
from util.auth_service import require_permission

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

    if event.event_date <= timezone.now():
        return _error("El evento ya ocurrió.", 400)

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
