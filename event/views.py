import json
from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime, parse_time

from article.models import Article, Topic
from util.auth_service import require_permission
from .models import Event, Schedule


def _parse_body(request):
    try:
        return json.loads(request.body.decode("utf-8")) if request.body else {}
    except (ValueError, TypeError):
        return {}


def _parse_event_datetime(value):
    if not value:
        return None
    raw = str(value).strip()
    dt = parse_datetime(raw)
    if dt is None:
        d = parse_date(raw)
        if d is not None:
            dt = datetime.combine(d, time(8, 0))
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _parse_schedule_time(value):
    if not value:
        return None
    raw = str(value).strip()
    parsed = parse_time(raw)
    if parsed is not None:
        return parsed.replace(second=0, microsecond=0)
    return None


def _build_topics_summary(schedules):
    """Agrupa las franjas de un evento por tópico respetando el orden horario."""
    grouped = []
    index_by_topic = {}

    for item in schedules:
        tid = item.topic_id
        key = tid if tid is not None else "unassigned"
        if key not in index_by_topic:
            topic_articles = []
            if tid is not None:
                qs_articles = Article.objects.filter(
                    topic_id=tid,
                    article_active=True,
                    article_delete=False,
                ).order_by("article_order", "article_id")
                topic_articles = [
                    {
                        "article_id": art.article_id,
                        "article_subject": art.article_subject,
                        "article_description": art.article_description,
                        "article_order": art.article_order,
                        "article_status": art.article_status,
                        "article_created_by": art.article_created_by_id,
                    }
                    for art in qs_articles
                ]

            entry = {
                "topic_order": len(grouped) + 1,
                "topic_id": tid,
                "topic_subject": item.topic.topic_subject if item.topic else "Sin tópico asignado",
                "topic_description": item.topic.topic_description if item.topic else None,
                "start_hour": item.schedule_hour.strftime("%H:%M") if item.schedule_hour else None,
                "end_hour": item.schedule_hour.strftime("%H:%M") if item.schedule_hour else None,
                "slots": [],
                "articles": topic_articles,
            }
            index_by_topic[key] = len(grouped)
            grouped.append(entry)

        group = grouped[index_by_topic[key]]
        group["slots"].append(item.to_dict())
        if item.schedule_hour:
            group["end_hour"] = item.schedule_hour.strftime("%H:%M")

    return grouped


# ==============================================================================
# EVENTOS (CRUD)
# ==============================================================================

@require_permission(endpoint="event", action="view")
def list_events(request):
    """GET /api/v1/event - Lista eventos activos con búsqueda y filtro de fechas."""
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    qs = Event.objects.select_related("event_created_by").all()

    search = (request.GET.get("search") or "").strip()
    if search:
        qs = qs.filter(
            Q(event_name__icontains=search)
            | Q(event_description__icontains=search)
            | Q(event_address__icontains=search)
        )

    start_date = parse_date((request.GET.get("start_date") or "").strip())
    if start_date:
        qs = qs.filter(event_date__date__gte=start_date)

    end_date = parse_date((request.GET.get("end_date") or "").strip())
    if end_date:
        qs = qs.filter(event_date__date__lte=end_date)

    events_data = []
    for ev in qs.order_by("event_date", "event_id"):
        item = ev.to_dict()
        item["schedule_count"] = ev.schedules.count()
        events_data.append(item)

    return JsonResponse({
        "success": True,
        "message": "Eventos obtenidos con éxito.",
        "data": events_data,
    }, status=200)


@require_permission(endpoint="event", action="create")
def create_event(request):
    """POST /api/v1/event/create - Crea un nuevo evento académico."""
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    data = _parse_body(request)
    name = (data.get("event_name") or "").strip()
    description = (data.get("event_description") or "").strip() or None
    address = (data.get("event_address") or "").strip() or None
    event_dt = _parse_event_datetime(data.get("event_date"))

    if not name:
        return JsonResponse({"success": False, "message": "El nombre del evento es obligatorio.", "data": None}, status=400)
    if event_dt is None:
        return JsonResponse({"success": False, "message": "La fecha del evento es obligatoria o tiene un formato inválido.", "data": None}, status=400)

    # Restricción de negocio: día hábil (Lunes=1 .. Viernes=5)
    local_dt = timezone.localtime(event_dt)
    if local_dt.isoweekday() > 5:
        return JsonResponse({
            "success": False,
            "message": "La fecha del evento debe corresponder a un día hábil (lunes a viernes).",
            "data": None,
        }, status=400)

    user_id = request.user.get("user_id") if isinstance(request.user, dict) else None
    event = Event.objects.create(
        event_name=name,
        event_description=description,
        event_address=address,
        event_date=event_dt,
        event_created_by_id=user_id,
    )

    return JsonResponse({
        "success": True,
        "message": "Evento creado exitosamente.",
        "data": event.to_dict(),
    }, status=201)


@require_permission(endpoint="event", action="view")
def detail_event(request, event_id):
    """GET /api/v1/event/<event_id> - Detalle del evento con agenda y tópicos ordenados."""
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    event = Event.objects.select_related("event_created_by").filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "Evento no encontrado.", "data": None}, status=404)

    schedules = list(
        Schedule.objects.select_related("event", "topic")
        .filter(event_id=event.event_id)
        .order_by("schedule_hour", "schedule_id")
    )

    payload = event.to_dict()
    payload["schedules"] = [s.to_dict() for s in schedules]
    payload["topics"] = _build_topics_summary(schedules)

    return JsonResponse({
        "success": True,
        "message": "Detalle del evento obtenido con éxito.",
        "data": payload,
    }, status=200)


@require_permission(endpoint="event", action="update")
def update_event(request, event_id):
    """PUT/PATCH /api/v1/event/<event_id>/update - Actualiza un evento."""
    if request.method not in ("PUT", "PATCH"):
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "Evento no encontrado.", "data": None}, status=404)

    data = _parse_body(request)
    if "event_name" in data:
        name = (data.get("event_name") or "").strip()
        if not name:
            return JsonResponse({"success": False, "message": "El nombre del evento no puede estar vacío.", "data": None}, status=400)
        event.event_name = name

    if "event_description" in data:
        event.event_description = (data.get("event_description") or "").strip() or None

    if "event_address" in data:
        event.event_address = (data.get("event_address") or "").strip() or None

    if "event_date" in data:
        event_dt = _parse_event_datetime(data.get("event_date"))
        if event_dt is None:
            return JsonResponse({"success": False, "message": "Formato de fecha inválido.", "data": None}, status=400)
        local_dt = timezone.localtime(event_dt)
        if local_dt.isoweekday() > 5:
            return JsonResponse({
                "success": False,
                "message": "La fecha del evento debe corresponder a un día hábil (lunes a viernes).",
                "data": None,
            }, status=400)
        event.event_date = event_dt

    user_id = request.user.get("user_id") if isinstance(request.user, dict) else None
    event.event_updated_by_id = user_id
    event.event_updated_at = timezone.now()
    event.save()

    return JsonResponse({
        "success": True,
        "message": "Evento actualizado exitosamente.",
        "data": event.to_dict(),
    }, status=200)


@require_permission(endpoint="event", action="delete")
def delete_event(request, event_id):
    """DELETE /api/v1/event/<event_id>/delete - Elimina un evento y su programación."""
    if request.method != "DELETE":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "Evento no encontrado.", "data": None}, status=404)

    with transaction.atomic():
        Schedule.objects.filter(event_id=event.event_id).delete()
        event.delete()

    return JsonResponse({
        "success": True,
        "message": "Evento eliminado exitosamente.",
        "data": None,
    }, status=200)


# ==============================================================================
# SCHEDULE (CRUD + ORDEN DE TOPICS Y ARTÍCULOS)
# ==============================================================================

@require_permission(endpoint="event", action="view")
def list_schedules(request, event_id=None):
    """
    GET /api/v1/schedule?event_id=&topic_id=
    GET /api/v1/event/<event_id>/schedule
    Lista franjas de programación ordenadas cronológicamente.
    """
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    qs = Schedule.objects.select_related("event", "topic").all()

    target_event_id = event_id or request.GET.get("event_id")
    if target_event_id:
        try:
            qs = qs.filter(event_id=int(target_event_id))
        except (TypeError, ValueError):
            return JsonResponse({"success": False, "message": "event_id inválido.", "data": None}, status=400)

    topic_id = request.GET.get("topic_id")
    if topic_id:
        try:
            qs = qs.filter(topic_id=int(topic_id))
        except (TypeError, ValueError):
            return JsonResponse({"success": False, "message": "topic_id inválido.", "data": None}, status=400)

    schedules = list(qs.order_by("event_id", "schedule_hour", "schedule_id"))

    return JsonResponse({
        "success": True,
        "message": "Programación obtenida con éxito.",
        "data": [s.to_dict() for s in schedules],
        "topics": _build_topics_summary(schedules) if target_event_id else [],
    }, status=200)


@require_permission(endpoint="event", action="create")
def create_schedule(request):
    """POST /api/v1/schedule/create - Crea una franja en el cronograma de un evento."""
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    data = _parse_body(request)
    event_id = data.get("event_id")
    topic_id = data.get("topic_id")
    application_id = data.get("application_id")
    hour = _parse_schedule_time(data.get("schedule_hour"))

    if not event_id:
        return JsonResponse({"success": False, "message": "El event_id es obligatorio.", "data": None}, status=400)
    if hour is None:
        return JsonResponse({"success": False, "message": "La hora (schedule_hour) es obligatoria en formato HH:MM.", "data": None}, status=400)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "El evento indicado no existe.", "data": None}, status=404)

    topic = None
    if topic_id is not None and topic_id != "":
        topic = Topic.objects.filter(topic_id=topic_id, topic_active=True, topic_delete=False).first()
        if topic is None:
            return JsonResponse({"success": False, "message": "El tópico indicado no existe o está inactivo.", "data": None}, status=404)

    if Schedule.objects.filter(event_id=event.event_id, schedule_hour=hour).exists():
        return JsonResponse({
            "success": False,
            "message": f"Ya existe una programación registrada a las {hour.strftime('%H:%M')} en este evento.",
            "data": None,
        }, status=409)

    schedule = Schedule.objects.create(
        event=event,
        topic=topic,
        application_id=int(application_id) if application_id not in (None, "") else None,
        schedule_hour=hour,
    )

    return JsonResponse({
        "success": True,
        "message": "Franja de programación creada exitosamente.",
        "data": schedule.to_dict(),
    }, status=201)


@require_permission(endpoint="event", action="view")
def detail_schedule(request, schedule_id):
    """GET /api/v1/schedule/<schedule_id> - Detalle de una franja de programación."""
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    schedule = Schedule.objects.select_related("event", "topic").filter(schedule_id=schedule_id).first()
    if schedule is None:
        return JsonResponse({"success": False, "message": "Programación no encontrada.", "data": None}, status=404)

    return JsonResponse({
        "success": True,
        "message": "Detalle de programación obtenido con éxito.",
        "data": schedule.to_dict(),
    }, status=200)


@require_permission(endpoint="event", action="update")
def update_schedule(request, schedule_id):
    """PUT/PATCH /api/v1/schedule/<schedule_id>/update - Actualiza una franja de programación."""
    if request.method not in ("PUT", "PATCH"):
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    schedule = Schedule.objects.select_related("event", "topic").filter(schedule_id=schedule_id).first()
    if schedule is None:
        return JsonResponse({"success": False, "message": "Programación no encontrada.", "data": None}, status=404)

    data = _parse_body(request)

    if "event_id" in data and data.get("event_id"):
        event = Event.objects.filter(event_id=data.get("event_id")).first()
        if event is None:
            return JsonResponse({"success": False, "message": "El evento indicado no existe.", "data": None}, status=404)
        schedule.event = event

    if "topic_id" in data:
        topic_id = data.get("topic_id")
        if topic_id in (None, ""):
            schedule.topic = None
        else:
            topic = Topic.objects.filter(topic_id=topic_id, topic_active=True, topic_delete=False).first()
            if topic is None:
                return JsonResponse({"success": False, "message": "El tópico indicado no existe o está inactivo.", "data": None}, status=404)
            schedule.topic = topic

    if "application_id" in data:
        app_id = data.get("application_id")
        schedule.application_id = int(app_id) if app_id not in (None, "") else None

    if "schedule_hour" in data:
        hour = _parse_schedule_time(data.get("schedule_hour"))
        if hour is None:
            return JsonResponse({"success": False, "message": "Formato de hora inválido. Use HH:MM.", "data": None}, status=400)
        conflict = (
            Schedule.objects.filter(event_id=schedule.event_id, schedule_hour=hour)
            .exclude(schedule_id=schedule.schedule_id)
            .exists()
        )
        if conflict:
            return JsonResponse({
                "success": False,
                "message": f"Ya existe otra programación a las {hour.strftime('%H:%M')} en este evento.",
                "data": None,
            }, status=409)
        schedule.schedule_hour = hour

    schedule.save()

    return JsonResponse({
        "success": True,
        "message": "Programación actualizada exitosamente.",
        "data": schedule.to_dict(),
    }, status=200)


@require_permission(endpoint="event", action="delete")
def delete_schedule(request, schedule_id):
    """DELETE /api/v1/schedule/<schedule_id>/delete - Elimina una franja del cronograma."""
    if request.method != "DELETE":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    schedule = Schedule.objects.filter(schedule_id=schedule_id).first()
    if schedule is None:
        return JsonResponse({"success": False, "message": "Programación no encontrada.", "data": None}, status=404)

    schedule.delete()
    return JsonResponse({
        "success": True,
        "message": "Franja de programación eliminada exitosamente.",
        "data": None,
    }, status=200)


@require_permission(endpoint="event", action="update")
def reorder_event_topics(request, event_id):
    """
    PUT/POST /api/v1/event/<event_id>/schedule/reorder-topics
    Reordena los tópicos dentro de la agenda de un evento.
    Body aceptado:
      - { "topic_ids": [3, 1, 2], "start_hour": "08:00", "slot_minutes": 30 }
      - o { "schedule_ids": [12, 8, 15], "start_hour": "08:00", "slot_minutes": 30 }
    Si no se envía start_hour, reutiliza las franjas horarias existentes en orden ascendente.
    """
    if request.method not in ("PUT", "PATCH", "POST"):
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "Evento no encontrado.", "data": None}, status=404)

    data = _parse_body(request)
    topic_ids = data.get("topic_ids")
    schedule_ids = data.get("schedule_ids")

    existing = list(
        Schedule.objects.select_related("event", "topic")
        .filter(event_id=event.event_id)
        .order_by("schedule_hour", "schedule_id")
    )
    if not existing:
        return JsonResponse({
            "success": False,
            "message": "El evento no tiene franjas de programación para reordenar.",
            "data": None,
        }, status=400)

    if isinstance(schedule_ids, list) and schedule_ids:
        by_id = {s.schedule_id: s for s in existing}
        ordered_slots = [by_id[int(sid)] for sid in schedule_ids if int(sid) in by_id]
        seen_ids = {s.schedule_id for s in ordered_slots}
        ordered_slots.extend([s for s in existing if s.schedule_id not in seen_ids])
    elif isinstance(topic_ids, list) and topic_ids:
        normalized_topics = [int(tid) for tid in topic_ids]
        by_topic = {}
        unassigned = []
        for s in existing:
            if s.topic_id is None:
                unassigned.append(s)
            else:
                by_topic.setdefault(s.topic_id, []).append(s)

        ordered_slots = []
        used_topics = set()
        for tid in normalized_topics:
            if tid in by_topic and tid not in used_topics:
                ordered_slots.extend(by_topic[tid])
                used_topics.add(tid)

        for s in existing:
            if s.topic_id is not None and s.topic_id not in used_topics:
                ordered_slots.append(s)
        ordered_slots.extend(unassigned)
    else:
        return JsonResponse({
            "success": False,
            "message": "Debes enviar 'topic_ids' o 'schedule_ids' como una lista ordenada.",
            "data": None,
        }, status=400)

    start_hour = _parse_schedule_time(data.get("start_hour"))
    slot_minutes = int(data.get("slot_minutes") or 30)
    if slot_minutes <= 0:
        slot_minutes = 30

    if start_hour is not None:
        base_dt = datetime.combine(datetime.today().date(), start_hour)
        new_hours = [
            (base_dt + timedelta(minutes=idx * slot_minutes)).time()
            for idx in range(len(ordered_slots))
        ]
    else:
        new_hours = [s.schedule_hour for s in existing]

    with transaction.atomic():
        for slot, assigned_hour in zip(ordered_slots, new_hours):
            if slot.schedule_hour != assigned_hour:
                slot.schedule_hour = assigned_hour
                slot.save(update_fields=["schedule_hour"])

    refreshed = list(
        Schedule.objects.select_related("event", "topic")
        .filter(event_id=event.event_id)
        .order_by("schedule_hour", "schedule_id")
    )

    return JsonResponse({
        "success": True,
        "message": "Orden de tópicos actualizado exitosamente.",
        "data": {
            "event_id": event.event_id,
            "schedules": [s.to_dict() for s in refreshed],
            "topics": _build_topics_summary(refreshed),
        },
    }, status=200)


@require_permission(endpoint="event", action="update")
def reorder_topic_articles(request, event_id, topic_id):
    """
    PUT/POST /api/v1/event/<event_id>/topic/<topic_id>/reorder-articles
    Actualiza article_order de los artículos asociados a un tópico del evento.
    Body: { "article_ids": [10, 4, 7] }
    """
    if request.method not in ("PUT", "PATCH", "POST"):
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "Evento no encontrado.", "data": None}, status=404)

    data = _parse_body(request)
    article_ids = data.get("article_ids")
    if not isinstance(article_ids, list) or not article_ids:
        return JsonResponse({
            "success": False,
            "message": "Debes enviar 'article_ids' con la lista ordenada de artículos.",
            "data": None,
        }, status=400)

    user_id = request.user.get("user_id") if isinstance(request.user, dict) else None
    now = timezone.now()

    with transaction.atomic():
        for order_idx, raw_id in enumerate(article_ids, start=1):
            Article.objects.filter(
                article_id=int(raw_id),
                topic_id=topic_id,
                article_delete=False,
            ).update(
                article_order=order_idx,
                article_updated_by_id=user_id,
                article_updated_at=now,
            )

    articles = Article.objects.filter(
        topic_id=topic_id,
        article_active=True,
        article_delete=False,
    ).order_by("article_order", "article_id")

    return JsonResponse({
        "success": True,
        "message": "Orden de artículos del tópico actualizado exitosamente.",
        "data": [
            {
                "article_id": art.article_id,
                "article_subject": art.article_subject,
                "article_order": art.article_order,
                "article_status": art.article_status,
            }
            for art in articles
        ],
    }, status=200)