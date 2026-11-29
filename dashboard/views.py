from datetime import datetime
from django.db import connection
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from users.models import Profile
from util.auth_service import require_permission
from util.uploads.uploads import generate_download_url

# IN_REVIEW es el estado por defecto de una asignación nueva: sigue pendiente para el jurado.
PENDING_STATUSES = {"PENDING", "IN_REVIEW"}


@csrf_exempt
def get_metrics(request):
    """
    GET /api/v1/dashboard
    Retorna métricas generales para el Dashboard ejecutando una consulta SQL directa.
    """
    if request.method != "GET":
        return JsonResponse({"detail": "Método no permitido."}, status=405)

    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            sql_query = """
                SELECT 
                    FLOOR(RANDOM() * 401 + 100)::INT AS new_orders,
                    ROUND((RANDOM() * 100)::NUMERIC, 2) AS bounce_rate,
                    FLOOR(RANDOM() * 801 + 200)::INT AS user_registrations,
                    FLOOR(RANDOM() * 4001 + 1000)::INT AS unique_visitors,
                    FLOOR(RANDOM() * 46 + 5)::INT AS total_articles
            """
        else:
            sql_query = """
                SELECT 
                    ABS(RANDOM() % 401) + 100 AS new_orders,
                    ROUND(ABS(RANDOM() % 10000) / 100.0, 2) AS bounce_rate,
                    ABS(RANDOM() % 801) + 200 AS user_registrations,
                    ABS(RANDOM() % 4001) + 1000 AS unique_visitors,
                    ABS(RANDOM() % 46) + 5 AS total_articles
            """
        cursor.execute(sql_query)
        row = cursor.fetchone()
        columns = [col[0] for col in cursor.description]
        metrics = dict(zip(columns, row))

    return JsonResponse({
        "status": "success",
        "data": metrics,
    }, status=200)


@require_permission(endpoint="home", action="view")
def get_reviewer_dashboard(request):
    """
    GET /api/v1/dashboard/reviewer
    Retorna métricas de evaluación, distribución por tópico y listado de artículos
    asignados al jurado autenticado.
    """
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    auth_user = request.user if isinstance(request.user, dict) else {}
    target_user_id = auth_user.get("user_id")

    query_user_id = request.GET.get("user_id")
    if query_user_id:
        try:
            requested_user_id = int(query_user_id)
        except (TypeError, ValueError):
            return JsonResponse({
                "success": False,
                "message": "Parámetro user_id inválido.",
                "data": None,
            }, status=400)
        if requested_user_id != target_user_id:
            # Anti-IDOR: solo un ADMIN puede consultar el dashboard de otro jurado.
            try:
                is_admin = Profile.objects.filter(
                    pk=int(auth_user.get("profile_id")), profile_name="ADMIN"
                ).exists()
            except (TypeError, ValueError):
                is_admin = False
            if not is_admin:
                return JsonResponse({
                    "success": False,
                    "message": "No tienes permiso para consultar el dashboard de otro usuario.",
                    "data": None,
                }, status=403)
            target_user_id = requested_user_id

    if not target_user_id:
        return JsonResponse({
            "success": False,
            "message": "No se pudo determinar el usuario jurado autenticado.",
            "data": None,
        }, status=401)

    status_filter = (request.GET.get("status") or "").strip().upper()

    sql = """
        SELECT
            ar.article_reviewer_id,
            ar.article_id,
            ar.user_id AS reviewer_id,
            COALESCE(NULLIF(TRIM(ar.status), ''), 'PENDING') AS status,
            ar.comment,
            ar.evaluation_deadline,
            ar.article_reviewer_created_at,
            ar.article_reviewer_updated_at,
            a.article_subject,
            a.article_description,
            a.article_date,
            a.article_status,
            t.topic_id,
            COALESCE(t.topic_subject, 'Sin tópico') AS topic_subject,
            TRIM(CONCAT(COALESCE(u.user_name, ''), ' ', COALESCE(u.user_lastname, ''))) AS author_name,
            att.article_attached_url,
            att.article_attached_version
        FROM article_reviewer ar
        INNER JOIN article a
            ON a.article_id = ar.article_id
           AND a.article_delete = FALSE
        LEFT JOIN topic t
            ON t.topic_id = a.topic_id
        LEFT JOIN users u
            ON u.user_id = a.article_created_by
        LEFT JOIN LATERAL (
            SELECT
                aa.article_attached_url,
                aa.article_attached_version
            FROM article_attached aa
            WHERE aa.article_id = a.article_id
              AND aa.article_attached_active = TRUE
              AND aa.article_attached_delete = FALSE
            ORDER BY aa.article_attached_id DESC
            LIMIT 1
        ) att ON TRUE
        WHERE ar.user_id = %s
          AND ar.article_reviewer_active = TRUE
          AND ar.article_reviewer_delete = FALSE
        ORDER BY
            CASE WHEN COALESCE(NULLIF(TRIM(ar.status), ''), 'PENDING') = 'PENDING' THEN 0 ELSE 1 END ASC,
            ar.evaluation_deadline ASC NULLS LAST,
            ar.article_reviewer_id DESC
    """

    with connection.cursor() as cursor:
        cursor.execute(sql, [target_user_id])
        columns = [col[0] for col in cursor.description]
        raw_rows = [dict(zip(columns, row)) for row in cursor.fetchall()]

    today = timezone.localdate()
    total_assigned = len(raw_rows)
    pending_count = 0
    approved_count = 0
    rejected_count = 0
    completed_count = 0
    overdue_count = 0
    due_soon_count = 0

    topic_map = {}
    assignments = []

    for row in raw_rows:
        norm_status = (row["status"] or "PENDING").upper()
        is_pending = norm_status in PENDING_STATUSES
        is_approved = norm_status in ("APPROVED", "APROBADO")
        is_rejected = norm_status in ("REJECTED", "RECHAZADO")
        is_completed = not is_pending

        if is_pending:
            pending_count += 1
        else:
            completed_count += 1
            if is_approved:
                approved_count += 1
            elif is_rejected:
                rejected_count += 1

        deadline = row["evaluation_deadline"]
        if isinstance(deadline, datetime):
            deadline = timezone.localtime(deadline).date() if timezone.is_aware(deadline) else deadline.date()
        days_remaining = None
        is_overdue = False
        is_due_soon = False

        if deadline is not None:
            days_remaining = (deadline - today).days
            if is_pending and days_remaining < 0:
                is_overdue = True
                overdue_count += 1
            elif is_pending and 0 <= days_remaining <= 3:
                is_due_soon = True
                due_soon_count += 1

        t_key = row["topic_id"] if row["topic_id"] is not None else 0
        if t_key not in topic_map:
            topic_map[t_key] = {
                "topic_id": row["topic_id"],
                "topic_subject": row["topic_subject"],
                "total": 0,
                "pending": 0,
                "completed": 0,
            }
        topic_map[t_key]["total"] += 1
        if is_pending:
            topic_map[t_key]["pending"] += 1
        else:
            topic_map[t_key]["completed"] += 1

        if status_filter:
            if status_filter == "COMPLETED" and is_pending:
                continue
            if status_filter == "OVERDUE" and not is_overdue:
                continue
            if status_filter == "PENDING" and not is_pending:
                continue
            if status_filter not in ("PENDING", "COMPLETED", "OVERDUE") and norm_status != status_filter:
                continue

        assignments.append({
            "article_reviewer_id": row["article_reviewer_id"],
            "article_id": row["article_id"],
            "reviewer_id": row["reviewer_id"],
            "article_subject": row["article_subject"],
            "article_description": row["article_description"],
            "article_date": row["article_date"].isoformat() if row["article_date"] else None,
            "article_status": row["article_status"],
            "topic_id": row["topic_id"],
            "topic_subject": row["topic_subject"],
            "author_name": row["author_name"] or "—",
            "status": norm_status,
            "comment": row["comment"],
            "evaluation_deadline": deadline.isoformat() if deadline else None,
            "days_remaining": days_remaining,
            "is_overdue": is_overdue,
            "is_due_soon": is_due_soon,
            "article_attached_url": generate_download_url(row["article_attached_url"]) if row["article_attached_url"] else None,
            "article_attached_version": row["article_attached_version"],
            "assigned_at": (
                row["article_reviewer_created_at"].isoformat()
                if row["article_reviewer_created_at"]
                else None
            ),
            "reviewed_at": (
                row["article_reviewer_updated_at"].isoformat()
                if row["article_reviewer_updated_at"]
                else None
            ),
        })

    completion_rate = round((completed_count / total_assigned) * 100, 1) if total_assigned > 0 else 0.0

    return JsonResponse({
        "success": True,
        "message": "Dashboard del jurado obtenido con éxito.",
        "data": {
            "reviewer_id": target_user_id,
            "summary": {
                "total_assigned": total_assigned,
                "pending_count": pending_count,
                "completed_count": completed_count,
                "approved_count": approved_count,
                "rejected_count": rejected_count,
                "overdue_count": overdue_count,
                "due_soon_count": due_soon_count,
                "completion_rate": completion_rate,
            },
            "by_topic": list(topic_map.values()),
            "assignments": assignments,
        },
    }, status=200)