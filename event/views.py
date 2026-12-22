import json
from datetime import datetime, time, timedelta

from django.db import connection, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime, parse_time

from article.models import Topic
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


def _parse_event_end_date(value):
    if not value:
        return None
    return parse_date(str(value).strip())


EVENT_PHASE_DATE_FIELDS = (
    "event_application_date",
    "event_review_end_date",
    "event_fix_application_date",
    "event_fix_review_end_date",
    "event_post_date",
    "event_review_post_date",
    "event_post_schedule",
)


def _parse_phase_dates(data, existing_event=None):
    """Parsea y valida las 7 fechas límite de fase del evento."""
    parsed = {}
    for field in EVENT_PHASE_DATE_FIELDS:
        if field in data:
            raw = data.get(field)
            if raw is None or str(raw).strip() == "":
                parsed[field] = None
            else:
                d = parse_date(str(raw).strip())
                if d is None:
                    return None, f"Formato inválido para '{field}'. Use YYYY-MM-DD."
                parsed[field] = d
        elif existing_event is not None:
            parsed[field] = getattr(existing_event, field)
        else:
            parsed[field] = None

    sequence = [
        ("event_application_date", "fecha límite de postulación"),
        ("event_review_end_date", "fecha límite de revisión inicial"),
        ("event_fix_application_date", "fecha límite de versión corregida"),
        ("event_fix_review_end_date", "fecha límite de aval de presentación"),
        ("event_post_date", "fecha límite de versión final"),
        ("event_review_post_date", "fecha límite de aval de publicación"),
    ]
    prev_field = None
    prev_label = None
    prev_date = None
    for field, label in sequence:
        current = parsed.get(field)
        if current is None:
            continue
        if prev_date is not None and current < prev_date:
            return (
                None,
                f"La {label} ({field}) no puede ser anterior a la {prev_label} ({prev_field}).",
            )
        prev_field = field
        prev_label = label
        prev_date = current

    return parsed, None


def _event_date_range_error(start_date, end_date):
    if start_date.isoweekday() > 5:
        return "La fecha inicial del evento debe corresponder a un día hábil (lunes a viernes)."
    if end_date < start_date:
        return "La fecha final del evento no puede ser anterior a la fecha inicial."
    return None


def _build_initial_schedule_rows(event_id, start_date, end_date, topics):
    rows = []
    current_date = start_date
    while current_date <= end_date:
        for topic_index, topic in enumerate(topics):
            slot_start = datetime.combine(current_date, time(8, 0))
            slot_hour = (slot_start + timedelta(minutes=topic_index * 30)).time()
            rows.append(Schedule(
                event_id=event_id,
                schedule_date=current_date,
                topic_id=topic.topic_id,
                application_id=None,
                schedule_hour=slot_hour,
            ))
        current_date += timedelta(days=1)
    return rows


def _shift_schedule_dates(schedules, start_date_shift, start_date, end_date):
    shifted_schedules = [
        (schedule, schedule.schedule_date + timedelta(days=start_date_shift))
        for schedule in schedules
    ]
    if any(
        schedule_date < start_date or schedule_date > end_date
        for _, schedule_date in shifted_schedules
    ):
        return None
    return shifted_schedules


def _get_topic_articles_for_event(event_id, topic_id, schedule_date):
    """
    Obtiene los artículos postulados a un evento en un tópico ordenados según la programación oficial
    en `schedule` (`schedule.application_id` -> `application.application_id` -> `article.article_id`).
    """
    if topic_id is None:
        return []

    sql = """
        SELECT
            a.article_id,
            a.article_subject,
            a.article_description,
            a.article_created_by,
            ap.application_id,
            ap.application_status,
            MIN(s.schedule_hour) AS scheduled_hour,
            MIN(s.schedule_id) AS first_schedule_id
        FROM application ap
        INNER JOIN article a
            ON a.article_id = ap.article_id
        LEFT JOIN schedule s
            ON s.event_id = ap.event_id
           AND s.topic_id = a.topic_id
           AND s.application_id = ap.application_id
           AND s.schedule_date = %s
        WHERE ap.event_id = %s
          AND ap.application_active = TRUE
          AND ap.application_delete = FALSE
          AND a.topic_id = %s
          AND a.article_active = TRUE
          AND a.article_delete = FALSE
        GROUP BY
            a.article_id,
            a.article_subject,
            a.article_description,
            a.article_created_by,
            ap.application_id,
            ap.application_status
        ORDER BY
            MIN(s.schedule_hour) ASC NULLS LAST,
            MIN(s.schedule_id) ASC NULLS LAST,
            a.article_id ASC
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, [schedule_date, event_id, topic_id])
        rows = cursor.fetchall()

    return [
        {
            "article_id": row[0],
            "article_subject": row[1],
            "article_description": row[2],
            "article_created_by": row[3],
            "application_id": row[4],
            "application_status": row[5],
            "article_status": row[5],
            "article_order": idx,
            "schedule_hour": row[6].strftime("%H:%M") if row[6] else None,
        }
        for idx, row in enumerate(rows, start=1)
    ]


def _build_topics_summary(schedules, event_id=None):
    """Agrupa las franjas de un evento por tópico respetando el orden horario."""
    grouped = []
    index_by_topic = {}

    for item in schedules:
        tid = item.topic_id
        key = (item.schedule_date, tid if tid is not None else "unassigned")
        if key not in index_by_topic:
            target_ev_id = event_id if event_id is not None else item.event_id
            topic_articles = (
                _get_topic_articles_for_event(target_ev_id, tid, item.schedule_date)
                if tid is not None else []
            )

            entry = {
                "topic_order": len(grouped) + 1,
                "schedule_date": item.schedule_date.isoformat() if item.schedule_date else None,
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
        qs = qs.filter(event_end_date__gte=start_date)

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
    event_end_date = _parse_event_end_date(data.get("event_end_date"))

    if not name:
        return JsonResponse({"success": False, "message": "El nombre del evento es obligatorio.", "data": None}, status=400)
    if event_dt is None:
        return JsonResponse({"success": False, "message": "La fecha del evento es obligatoria o tiene un formato inválido.", "data": None}, status=400)
    if event_end_date is None:
        return JsonResponse({
            "success": False,
            "message": "La fecha final del evento es obligatoria o tiene un formato inválido.",
            "data": None,
        }, status=400)

    start_date = timezone.localtime(event_dt).date()
    date_range_error = _event_date_range_error(start_date, event_end_date)
    if date_range_error:
        return JsonResponse({"success": False, "message": date_range_error, "data": None}, status=400)

    phase_dates, phase_error = _parse_phase_dates(data)
    if phase_error:
        return JsonResponse({"success": False, "message": phase_error, "data": None}, status=400)

    user_id = request.user.get("user_id") if isinstance(request.user, dict) else None
    topics = list(
        Topic.objects.filter(topic_active=True, topic_delete=False).order_by("topic_id")
    )
    with transaction.atomic():
        event = Event.objects.create(
            event_name=name,
            event_description=description,
            event_address=address,
            event_date=event_dt,
            event_end_date=event_end_date,
            event_created_by_id=user_id,
            **phase_dates,
        )
        schedule_rows = _build_initial_schedule_rows(
            event.event_id, start_date, event_end_date, topics
        )
        if schedule_rows:
            Schedule.objects.bulk_create(schedule_rows)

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
        .order_by("schedule_date", "schedule_hour", "schedule_id")
    )

    payload = event.to_dict()
    payload["schedules"] = [s.to_dict() for s in schedules]
    payload["topics"] = _build_topics_summary(schedules, event_id=event.event_id)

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
    else:
        event_dt = event.event_date

    if "event_end_date" in data:
        event_end_date = _parse_event_end_date(data.get("event_end_date"))
        if event_end_date is None:
            return JsonResponse({"success": False, "message": "Formato de fecha final inválido.", "data": None}, status=400)
    else:
        event_end_date = event.event_end_date

    start_date = timezone.localtime(event_dt).date()
    date_range_error = _event_date_range_error(start_date, event_end_date)
    if date_range_error:
        return JsonResponse({"success": False, "message": date_range_error, "data": None}, status=400)

    phase_dates, phase_error = _parse_phase_dates(data, existing_event=event)
    if phase_error:
        return JsonResponse({"success": False, "message": phase_error, "data": None}, status=400)

    previous_start_date = timezone.localtime(event.event_date).date()
    start_date_shift = (start_date - previous_start_date).days
    date_range_changed = (
        start_date != previous_start_date or event_end_date != event.event_end_date
    )
    schedules = list(Schedule.objects.filter(event_id=event.event_id))
    shifted_schedules = _shift_schedule_dates(
        schedules, start_date_shift, start_date, event_end_date
    )
    if shifted_schedules is None:
        return JsonResponse({
            "success": False,
            "message": "El nuevo rango dejaría horarios existentes fuera del evento. Reorganiza esos horarios antes de cambiar las fechas.",
            "data": None,
        }, status=409)

    if "event_date" in data:
        event.event_date = event_dt
    event.event_end_date = event_end_date
    for field, value in phase_dates.items():
        setattr(event, field, value)

    user_id = request.user.get("user_id") if isinstance(request.user, dict) else None
    event.event_updated_by_id = user_id
    event.event_updated_at = timezone.now()

    with transaction.atomic():
        event.save()
        if start_date_shift:
            for schedule, schedule_date in shifted_schedules:
                schedule.schedule_date = schedule_date
            Schedule.objects.bulk_update(
                [schedule for schedule, _ in shifted_schedules],
                ["schedule_date"],
            )
        if date_range_changed:
            topics = list(
                Topic.objects.filter(topic_active=True, topic_delete=False).order_by("topic_id")
            )
            header_keys = {
                (schedule.schedule_date, schedule.topic_id)
                for schedule in schedules
                if schedule.application_id is None and schedule.topic_id is not None
            }
            missing_rows = [
                row
                for row in _build_initial_schedule_rows(
                    event.event_id, start_date, event_end_date, topics
                )
                if (row.schedule_date, row.topic_id) not in header_keys
            ]
            if missing_rows:
                Schedule.objects.bulk_create(missing_rows)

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
# SCHEDULE (CRUD + ORDEN DE TOPICS Y ARTÍCULOS VÍA SCHEDULE)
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
            target_event_id = int(target_event_id)
            qs = qs.filter(event_id=target_event_id)
        except (TypeError, ValueError):
            return JsonResponse({"success": False, "message": "event_id inválido.", "data": None}, status=400)

    topic_id = request.GET.get("topic_id")
    if topic_id:
        try:
            qs = qs.filter(topic_id=int(topic_id))
        except (TypeError, ValueError):
            return JsonResponse({"success": False, "message": "topic_id inválido.", "data": None}, status=400)

    schedule_date_value = request.GET.get("schedule_date")
    if schedule_date_value:
        schedule_date = _parse_event_end_date(schedule_date_value)
        if schedule_date is None:
            return JsonResponse({"success": False, "message": "schedule_date inválida.", "data": None}, status=400)
        qs = qs.filter(schedule_date=schedule_date)

    schedules = list(qs.order_by("event_id", "schedule_date", "schedule_hour", "schedule_id"))

    return JsonResponse({
        "success": True,
        "message": "Programación obtenida con éxito.",
        "data": [s.to_dict() for s in schedules],
        "topics": _build_topics_summary(schedules, event_id=target_event_id) if target_event_id else [],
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
    schedule_date = _parse_event_end_date(data.get("schedule_date"))

    if not event_id:
        return JsonResponse({"success": False, "message": "El event_id es obligatorio.", "data": None}, status=400)
    if schedule_date is None:
        return JsonResponse({"success": False, "message": "La schedule_date es obligatoria y debe tener formato YYYY-MM-DD.", "data": None}, status=400)
    if hour is None:
        return JsonResponse({"success": False, "message": "La hora (schedule_hour) es obligatoria en formato HH:MM.", "data": None}, status=400)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "El evento indicado no existe.", "data": None}, status=404)
    event_start_date = timezone.localtime(event.event_date).date()
    if schedule_date < event_start_date or schedule_date > event.event_end_date:
        return JsonResponse({"success": False, "message": "schedule_date debe estar dentro del rango del evento.", "data": None}, status=400)

    topic = None
    if topic_id is not None and topic_id != "":
        topic = Topic.objects.filter(topic_id=topic_id, topic_active=True, topic_delete=False).first()
        if topic is None:
            return JsonResponse({"success": False, "message": "El tópico indicado no existe o está inactivo.", "data": None}, status=404)

    if Schedule.objects.filter(
        event_id=event.event_id,
        schedule_date=schedule_date,
        schedule_hour=hour,
    ).exists():
        return JsonResponse({
            "success": False,
            "message": f"Ya existe una programación registrada a las {hour.strftime('%H:%M')} en esta fecha del evento.",
            "data": None,
        }, status=409)

    schedule = Schedule.objects.create(
        event=event,
        schedule_date=schedule_date,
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

    target_event = schedule.event
    if "event_id" in data and data.get("event_id"):
        target_event = Event.objects.filter(event_id=data.get("event_id")).first()
        if target_event is None:
            return JsonResponse({"success": False, "message": "El evento indicado no existe.", "data": None}, status=404)

    if "schedule_date" in data:
        schedule_date = _parse_event_end_date(data.get("schedule_date"))
        if schedule_date is None:
            return JsonResponse({"success": False, "message": "Formato de schedule_date inválido.", "data": None}, status=400)
    else:
        schedule_date = schedule.schedule_date

    event_start_date = timezone.localtime(target_event.event_date).date()
    if schedule_date < event_start_date or schedule_date > target_event.event_end_date:
        return JsonResponse({"success": False, "message": "schedule_date debe estar dentro del rango del evento.", "data": None}, status=400)
    schedule.event = target_event
    schedule.schedule_date = schedule_date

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
        schedule.schedule_hour = hour

    conflict = (
        Schedule.objects.filter(
            event_id=target_event.event_id,
            schedule_date=schedule.schedule_date,
            schedule_hour=schedule.schedule_hour,
        )
        .exclude(schedule_id=schedule.schedule_id)
        .exists()
    )
    if conflict:
        return JsonResponse({
            "success": False,
            "message": f"Ya existe otra programación a las {schedule.schedule_hour.strftime('%H:%M')} en esta fecha del evento.",
            "data": None,
        }, status=409)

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
    Reordena los tópicos dentro de la agenda de un evento ajustando `schedule_hour`.
    """
    if request.method not in ("PUT", "PATCH", "POST"):
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "Evento no encontrado.", "data": None}, status=404)

    data = _parse_body(request)
    topic_ids = data.get("topic_ids")
    schedule_ids = data.get("schedule_ids")
    schedule_date = _parse_event_end_date(data.get("schedule_date"))
    if schedule_date is None:
        return JsonResponse({
            "success": False,
            "message": "Debes enviar schedule_date en formato YYYY-MM-DD.",
            "data": None,
        }, status=400)
    event_start_date = timezone.localtime(event.event_date).date()
    if schedule_date < event_start_date or schedule_date > event.event_end_date:
        return JsonResponse({"success": False, "message": "schedule_date debe estar dentro del rango del evento.", "data": None}, status=400)

    existing = list(
        Schedule.objects.select_related("event", "topic")
        .filter(event_id=event.event_id, schedule_date=schedule_date)
        .order_by("schedule_date", "schedule_hour", "schedule_id")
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
        .filter(event_id=event.event_id, schedule_date=schedule_date)
        .order_by("schedule_date", "schedule_hour", "schedule_id")
    )

    return JsonResponse({
        "success": True,
        "message": "Orden de tópicos actualizado exitosamente.",
        "data": {
            "event_id": event.event_id,
            "schedules": [s.to_dict() for s in refreshed],
            "topics": _build_topics_summary(refreshed, event_id=event.event_id),
        },
    }, status=200)


@require_permission(endpoint="event", action="update")
def reorder_topic_articles(request, event_id, topic_id):
    """
    PUT/POST /api/v1/event/<event_id>/topic/<topic_id>/reorder-articles
    Persiste el orden de presentación de los artículos de un tópico directamente en `schedule`
    (`schedule.application_id` -> `article_id`, ordenado por `schedule_hour`),
    sin modificar `article` ni depender de `application`.
    Body: { "article_ids": [10, 4, 7] }
    """
    if request.method not in ("PUT", "PATCH", "POST"):
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    event = Event.objects.filter(event_id=event_id).first()
    if event is None:
        return JsonResponse({"success": False, "message": "Evento no encontrado.", "data": None}, status=404)

    data = _parse_body(request)
    schedule_date = _parse_event_end_date(data.get("schedule_date"))
    if schedule_date is None:
        return JsonResponse({
            "success": False,
            "message": "Debes enviar schedule_date en formato YYYY-MM-DD.",
            "data": None,
        }, status=400)
    event_start_date = timezone.localtime(event.event_date).date()
    if schedule_date < event_start_date or schedule_date > event.event_end_date:
        return JsonResponse({"success": False, "message": "schedule_date debe estar dentro del rango del evento.", "data": None}, status=400)

    article_ids = data.get("article_ids")
    if not isinstance(article_ids, list) or not article_ids:
        return JsonResponse({
            "success": False,
            "message": "Debes enviar 'article_ids' con la lista ordenada de artículos.",
            "data": None,
        }, status=400)

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT MIN(schedule_hour)
                FROM schedule
                WHERE event_id = %s AND topic_id = %s AND schedule_date = %s
                """,
                [event.event_id, topic_id, schedule_date],
            )
            row_base = cursor.fetchone()
            base_hour = row_base[0] if row_base and row_base[0] else time(8, 0)
            base_dt = datetime.combine(datetime.today().date(), base_hour)

            # Eliminamos únicamente los slots de artículos previos de ese tópico en el evento
            # (preservando la franja cabecera del tópico donde application_id IS NULL)
            cursor.execute(
                """
                DELETE FROM schedule
                WHERE event_id = %s
                  AND topic_id = %s
                  AND schedule_date = %s
                  AND application_id IS NOT NULL
                """,
                [event.event_id, topic_id, schedule_date],
            )

            for idx, raw_art_id in enumerate(article_ids):
                art_id = int(raw_art_id)

                cursor.execute(
                    """
                    SELECT ap.application_id
                    FROM application ap
                    INNER JOIN article a
                        ON a.article_id = ap.article_id
                    WHERE ap.event_id = %s
                      AND ap.article_id = %s
                      AND ap.application_active = TRUE
                      AND ap.application_delete = FALSE
                      AND a.topic_id = %s
                      AND a.article_active = TRUE
                      AND a.article_delete = FALSE
                    ORDER BY ap.application_id DESC
                    LIMIT 1
                    """,
                    [event.event_id, art_id, topic_id],
                )
                app_row = cursor.fetchone()
                if not app_row:
                    continue

                slot_hour = (base_dt + timedelta(minutes=idx)).time()
                cursor.execute(
                    """
                    INSERT INTO schedule (event_id, schedule_date, topic_id, application_id, schedule_hour)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    [event.event_id, schedule_date, topic_id, app_row[0], slot_hour],
                )

    articles = _get_topic_articles_for_event(event.event_id, topic_id, schedule_date)

    return JsonResponse({
        "success": True,
        "message": "Orden de artículos del tópico actualizado exitosamente.",
        "data": articles,
    }, status=200)