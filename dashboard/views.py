from datetime import datetime
from django.db import connection
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from users.models import Profile
from util.auth_service import require_permission
from util.uploads.uploads import generate_download_url
from util.utilDB import queryDB

PENDING_STATUSES = {"PENDING", "IN_REVIEW"}
ALLOWED_REVIEWER_PROFILES = {"ADMIN", "REVIEWER", "JURADO", "COMMITTEE", "COMITE"}

MONTH_NAMES_ES = {
    1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr",
    5: "May", 6: "Jun", 7: "Jul", 8: "Ago",
    9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic",
}


def _build_monthly_series(month_counts, today):
    """
    Construye una serie mensual continua (rellenando con 0 los meses sin asignaciones)
    cubriendo al menos los últimos 6 meses hasta el mes actual.
    """
    end_ym = (today.year, today.month)
    start_year = today.year
    start_month = today.month - 5
    while start_month <= 0:
        start_month += 12
        start_year -= 1
    start_ym = (start_year, start_month)

    if month_counts:
        min_ym = min(month_counts.keys())
        if min_ym < start_ym:
            start_ym = min_ym

    series = []
    cur_y, cur_m = start_ym
    while (cur_y, cur_m) <= end_ym:
        key = f"{cur_y:04d}-{cur_m:02d}"
        label = f"{MONTH_NAMES_ES[cur_m]} {cur_y}"
        series.append({
            "month": key,
            "label": label,
            "assigned": month_counts.get((cur_y, cur_m), 0),
        })
        cur_m += 1
        if cur_m > 12:
            cur_m = 1
            cur_y += 1

    return series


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
    Retorna métricas de evaluación, distribución por tópico, serie mensual y listado
    de artículos asignados al jurado autenticado usando el esquema real de Supabase.
    """
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    auth_user = request.user if isinstance(request.user, dict) else {}
    target_user_id = auth_user.get("user_id")

    if not target_user_id:
        return JsonResponse({
            "success": False,
            "message": "No se pudo determinar el usuario jurado autenticado.",
            "data": None,
        }, status=401)

    try:
        user_profile = Profile.objects.filter(pk=int(auth_user.get("profile_id"))).first()
    except (TypeError, ValueError):
        user_profile = None

    profile_name = (user_profile.profile_name or "").strip().upper() if user_profile else ""
    if profile_name not in ALLOWED_REVIEWER_PROFILES:
        return JsonResponse({
            "success": False,
            "message": "No tienes permiso para acceder al panel de jurado.",
            "data": None,
        }, status=403)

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
            if profile_name != "ADMIN":
                return JsonResponse({
                    "success": False,
                    "message": "No tienes permiso para consultar el dashboard de otro usuario.",
                    "data": None,
                }, status=403)
            target_user_id = requested_user_id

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
            COALESCE(NULLIF(TRIM(ar.status), ''), 'PENDING') AS article_status,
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
    month_counts = {}
    assignments = []

    for row in raw_rows:
        norm_status = (row["status"] or "PENDING").upper()
        is_pending = norm_status in PENDING_STATUSES
        is_approved = norm_status in ("APPROVED", "APROBADO")
        is_rejected = norm_status in ("REJECTED", "RECHAZADO")

        if is_pending:
            pending_count += 1
        else:
            completed_count += 1
            if is_approved:
                approved_count += 1
            elif is_rejected:
                rejected_count += 1

        created_at = row["article_reviewer_created_at"]
        if created_at is not None:
            if isinstance(created_at, datetime):
                local_dt = timezone.localtime(created_at) if timezone.is_aware(created_at) else created_at
                ym = (local_dt.year, local_dt.month)
            else:
                ym = (created_at.year, created_at.month)
            month_counts[ym] = month_counts.get(ym, 0) + 1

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
    by_month = _build_monthly_series(month_counts, today)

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
            "by_month": by_month,
            "assignments": assignments,
        },
    }, status=200)


@require_permission(endpoint="home", action="view")
def get_author_dashboard(request):
    """
    GET /api/v1/dashboard/author
    Retorna las métricas del autor autenticado.
    """
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)
    
    auth_user = request.user if isinstance(request.user, dict) else {}
    user_id = auth_user.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "No se pudo determinar el autor autenticado.",
            "data": None,
        }, status=401)

    if str(auth_user.get("profile_id")) != "3":
        return JsonResponse({
            "success": False,
            "message": "No tienes permiso para acceder al panel de autor.",
            "data": None,
        }, status=403)
    summary = queryDB("""
        SELECT
            COUNT(DISTINCT app.application_id)::INTEGER AS total_applications,

            COUNT(DISTINCT CASE
                WHEN app.application_status = 'CON AVAL PARA PUBLICACIÓN'
                THEN a.article_id
            END)::INTEGER AS published_articles,

            COUNT(DISTINCT CASE
                WHEN app.application_status IN (
                    'ACEPTADO',
                    'CON AVAL PARA PRESENTACIÓN',
                    'CON AVAL PARA PUBLICACIÓN'
                )
                THEN a.article_id
            END)::INTEGER AS approved_articles,

            COUNT(DISTINCT CASE
                WHEN app.application_status = 'RECHAZADO'
                THEN a.article_id
            END)::INTEGER AS rejected_articles,

            COUNT(DISTINCT CASE
                WHEN EXISTS (
                    SELECT 1
                    FROM article_reviewer ar
                    WHERE ar.article_id = a.article_id
                      AND ar.article_reviewer_active = TRUE
                      AND ar.article_reviewer_delete = FALSE
                )
                THEN a.article_id
            END)::INTEGER AS assigned_articles

        FROM article a
        LEFT JOIN application app
            ON app.article_id = a.article_id
           AND app.application_active = TRUE
           AND app.application_delete = FALSE
        WHERE a.article_created_by = %s
          AND a.article_active = TRUE
          AND a.article_delete = FALSE
    """, [user_id])

    monthly = queryDB("""
        SELECT
            TO_CHAR(
                DATE_TRUNC('month', app.application_created_at),
                'YYYY-MM'
            ) AS month,
            COUNT(DISTINCT app.application_id)::INTEGER AS total
        FROM application app
        INNER JOIN article a
            ON a.article_id = app.article_id
        WHERE a.article_created_by = %s
            AND a.article_active = TRUE
            AND a.article_delete = FALSE
            AND app.application_active = TRUE
            AND app.application_delete = FALSE
        GROUP BY DATE_TRUNC('month', app.application_created_at)
        ORDER BY DATE_TRUNC('month', app.application_created_at)
    """, [user_id])
    by_topic = queryDB("""
        SELECT
            t.topic_id,
            t.topic_subject,
            COUNT(DISTINCT app.application_id)::INTEGER AS total_applications
        FROM article a
        INNER JOIN application app
            ON app.article_id = a.article_id
           AND app.application_active = TRUE
           AND app.application_delete = FALSE
        INNER JOIN topic t
            ON t.topic_id = a.topic_id
        WHERE a.article_created_by = %s
          AND a.article_active = TRUE
          AND a.article_delete = FALSE
          AND t.topic_active = TRUE
          AND t.topic_delete = FALSE
        GROUP BY t.topic_id, t.topic_subject
        ORDER BY total_applications DESC, t.topic_subject ASC
    """, [user_id])
    metrics = summary[0] if summary else {
        "total_applications": 0,
        "published_articles": 0,
        "approved_articles": 0,
        "rejected_articles": 0,
        "assigned_articles": 0,
    }

    metrics["total_applications"] = int(metrics["total_applications"] or 0)
    metrics["published_articles"] = int(metrics["published_articles"] or 0)
    metrics["approved_articles"] = int(metrics["approved_articles"] or 0)
    metrics["rejected_articles"] = int(metrics["rejected_articles"] or 0)
    metrics["assigned_articles"] = int(metrics["assigned_articles"] or 0)

    return JsonResponse({
        "success": True,
        "message": "Dashboard del autor obtenido con éxito.",
        "data": {
            "author_id": user_id,
            "summary": metrics,
            "by_month": monthly,
            "by_topic": by_topic,
        },
    }, status=200)



@require_permission(endpoint="home", action="view")
def get_admin_dashboard(request):
    """
    GET /api/v1/dashboard/admin
    Retorna las métricas generales para el Dashboard del administrador.
    """
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    auth_user = request.user if isinstance(request.user, dict) else {}
    user_id = auth_user.get("user_id")

    if not user_id:
        return JsonResponse({
            "success": False,
            "message": "No se pudo determinar el administrador autenticado.",
            "data": None,
        }, status=401)

    if str(auth_user.get("profile_id")) != "1":
        return JsonResponse({
            "success": False,
            "message": "No tienes permiso para acceder al panel de administrador.",
            "data": None,
        }, status=403)

    summary = queryDB("""
        SELECT
            (
                SELECT COUNT(*)::INTEGER
                FROM article
                WHERE article_active = TRUE
                  AND article_delete = FALSE
            ) AS total_articles,

            (
                SELECT COUNT(DISTINCT a.article_id)::INTEGER
                FROM article a
                INNER JOIN application app
                    ON app.article_id = a.article_id
                WHERE a.article_active = TRUE
                  AND a.article_delete = FALSE
                  AND app.application_active = TRUE
                  AND app.application_delete = FALSE
                  AND app.application_status IN (
                      'ACEPTADO',
                      'CON AVAL PARA PRESENTACIÓN',
                      'CON AVAL PARA PUBLICACIÓN'
                  )
            ) AS approved_articles,

            (
                SELECT COUNT(DISTINCT a.article_id)::INTEGER
                FROM article a
                INNER JOIN application app
                    ON app.article_id = a.article_id
                WHERE a.article_active = TRUE
                  AND a.article_delete = FALSE
                  AND app.application_active = TRUE
                  AND app.application_delete = FALSE
                  AND app.application_status = 'RECHAZADO'
            ) AS rejected_articles,

                        (
                SELECT COUNT(DISTINCT u.user_id)::INTEGER
                FROM users u
                INNER JOIN user_profiles up
                    ON up.user_id = u.user_id
                WHERE up.profile_id = 3
                  AND u.user_active = TRUE
                  AND u.user_delete = FALSE
            ) AS total_authors,

            (
                SELECT COUNT(DISTINCT u.user_id)::INTEGER
                FROM users u
                INNER JOIN user_profiles up
                    ON up.user_id = u.user_id
                WHERE up.profile_id = 2
                  AND u.user_active = TRUE
                  AND u.user_delete = FALSE
            ) AS total_reviewers
    """)

    by_topic = queryDB("""
        SELECT
            t.topic_id,
            t.topic_subject,
            COUNT(a.article_id)::INTEGER AS total_articles
        FROM topic t
        LEFT JOIN article a
            ON a.topic_id = t.topic_id
           AND a.article_active = TRUE
           AND a.article_delete = FALSE
        WHERE t.topic_active = TRUE
          AND t.topic_delete = FALSE
        GROUP BY t.topic_id, t.topic_subject
        ORDER BY total_articles DESC, t.topic_subject ASC
    """)


    metrics = summary[0] if summary else {
        "total_articles": 0,
        "approved_articles": 0,
        "rejected_articles": 0,
        "total_authors": 0,
        "total_reviewers": 0,
    }

    metrics["total_articles"] = int(metrics["total_articles"] or 0)
    metrics["approved_articles"] = int(metrics["approved_articles"] or 0)
    metrics["rejected_articles"] = int(metrics["rejected_articles"] or 0)
    metrics["total_authors"] = int(metrics["total_authors"] or 0)
    metrics["total_reviewers"] = int(metrics["total_reviewers"] or 0)

    return JsonResponse({
        "success": True,
        "message": "Dashboard del administrador obtenido con éxito.",
        "data": {
            "summary": metrics,
            "by_topic": by_topic,
        },
    }, status=200)
