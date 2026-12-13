import json
from django.http import JsonResponse
from django.utils import timezone
from django.db import connection, transaction
from util.utilDB import queryDB
from util.auth_service import require_permission
from util.uploads.uploads import delete_file, generate_download_url

from .models import Article, ArticleAttached, ArticleReviewer, Topic


def _parse_body(request):
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}


def article_collection_dispatch(request):
    """Despachador por método HTTP para /api/v1/article (sin decorador para no duplicar ni cruzar permisos)."""
    if request.method == "GET":
        return list_articles(request)
    if request.method == "POST":
        return create_article(request)
    return JsonResponse({
        "success": False,
        "message": "Método no permitido.",
        "data": None,
    }, status=405)


def article_detail_dispatch(request, article_id):
    """Despachador por método HTTP para /api/v1/article/<article_id>."""
    if request.method == "GET":
        return detail_article(request, article_id)
    if request.method in ("PUT", "PATCH"):
        return update_article(request, article_id)
    if request.method == "DELETE":
        return delete_article(request, article_id)
    return JsonResponse({
        "success": False,
        "message": "Método no permitido.",
        "data": None,
    }, status=405)


@require_permission(endpoint="topic", action="view")
def list_topics(request):
    """Listar temas no eliminados (por defecto activos; si ?all=true incluye inactivos)."""
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Método no permitido."}, status=405)

    include_inactive = str(request.GET.get("all", "")).lower() == "true"
    filters = {"topic_delete": False}
    if not include_inactive:
        filters["topic_active"] = True

    topics = Topic.objects.filter(**filters).order_by("topic_id")
    return JsonResponse({
        "success": True,
        "message": "Temas obtenidos con éxito.",
        "data": [t.to_dict() for t in topics]
    }, status=200)


@require_permission(endpoint="topic", action="create")
def create_topic(request):
    """Crear un nuevo tema / línea temática."""
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Método no permitido."}, status=405)

    data = _parse_body(request)
    if not data and request.POST:
        data = request.POST.dict()

    topic_subject = (data.get("topic_subject") or "").strip()
    topic_description = (data.get("topic_description") or "").strip()

    if not topic_subject:
        return JsonResponse({
            "success": False,
            "message": "El campo 'topic_subject' es obligatorio.",
        }, status=400)

    if len(topic_subject) > 150:
        return JsonResponse({
            "success": False,
            "message": "El campo 'topic_subject' no puede superar los 150 caracteres.",
        }, status=400)

    if Topic.objects.filter(topic_subject__iexact=topic_subject, topic_delete=False).exists():
        return JsonResponse({
            "success": False,
            "message": "Ya existe un tema registrado con ese nombre.",
        }, status=400)

    actor_id = request.user.get("user_id")
    topic = Topic.objects.create(
        topic_subject=topic_subject,
        topic_description=topic_description or None,
        topic_active=True,
        topic_delete=False,
        topic_created_by_id=actor_id,
    )

    return JsonResponse({
        "success": True,
        "message": "Tema creado con éxito.",
        "data": topic.to_dict(),
    }, status=201)


@require_permission(endpoint="topic", action="view")
def detail_topic(request, topic_id):
    """Consultar detalle, actualizar o eliminar un tema según el método HTTP."""
    if request.method in ("PUT", "PATCH"):
        return update_topic(request, topic_id)
    if request.method == "DELETE":
        return delete_topic(request, topic_id)
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Método no permitido."}, status=405)

    topic = Topic.objects.filter(pk=topic_id, topic_delete=False).first()
    if not topic:
        return JsonResponse({"success": False, "message": "Tema no encontrado."}, status=404)

    return JsonResponse({
        "success": True,
        "message": "Tema obtenido con éxito.",
        "data": topic.to_dict(),
    }, status=200)


@require_permission(endpoint="topic", action="update")
def update_topic(request, topic_id):
    """Actualizar un tema existente."""
    if request.method not in ("PUT", "PATCH", "POST"):
        return JsonResponse({"success": False, "message": "Método no permitido."}, status=405)

    topic = Topic.objects.filter(pk=topic_id, topic_delete=False).first()
    if not topic:
        return JsonResponse({"success": False, "message": "Tema no encontrado."}, status=404)

    data = _parse_body(request)
    if not data and request.POST:
        data = request.POST.dict()

    if "topic_subject" in data:
        topic_subject = (data.get("topic_subject") or "").strip()
        if not topic_subject:
            return JsonResponse({
                "success": False,
                "message": "El campo 'topic_subject' es obligatorio.",
            }, status=400)
        if len(topic_subject) > 150:
            return JsonResponse({
                "success": False,
                "message": "El campo 'topic_subject' no puede superar los 150 caracteres.",
            }, status=400)
        if Topic.objects.filter(topic_subject__iexact=topic_subject, topic_delete=False).exclude(pk=topic.topic_id).exists():
            return JsonResponse({
                "success": False,
                "message": "Ya existe un tema registrado con ese nombre.",
            }, status=400)
        topic.topic_subject = topic_subject

    if "topic_description" in data:
        desc = (data.get("topic_description") or "").strip()
        topic.topic_description = desc or None

    if "topic_active" in data:
        topic.topic_active = bool(data.get("topic_active"))

    actor_id = request.user.get("user_id")
    if actor_id:
        topic.topic_updated_by_id = actor_id
    topic.topic_updated_at = timezone.now()
    topic.save()

    return JsonResponse({
        "success": True,
        "message": "Tema actualizado con éxito.",
        "data": topic.to_dict(),
    }, status=200)


@require_permission(endpoint="topic", action="delete")
def delete_topic(request, topic_id):
    """Borrado lógico de un tema."""
    if request.method not in ("DELETE", "POST"):
        return JsonResponse({"success": False, "message": "Método no permitido."}, status=405)

    topic = Topic.objects.filter(pk=topic_id, topic_delete=False).first()
    if not topic:
        return JsonResponse({"success": False, "message": "Tema no encontrado."}, status=404)

    if Article.objects.filter(topic_id=topic, article_delete=False).exists():
        return JsonResponse({
            "success": False,
            "message": "No se puede eliminar el tema porque tiene artículos asociados.",
        }, status=400)

    actor_id = request.user.get("user_id")
    topic.topic_delete = True
    topic.topic_active = False
    if actor_id:
        topic.topic_updated_by_id = actor_id
    topic.topic_updated_at = timezone.now()
    topic.save(update_fields=["topic_delete", "topic_active", "topic_updated_by", "topic_updated_at"])

    return JsonResponse({
        "success": True,
        "message": "Tema eliminado con éxito.",
        "data": None,
    }, status=200)


@require_permission(endpoint="article", action="view")
def list_articles(request):
    profile = str(request.user.get("profile_id"))
    user = request.user.get("user_id")
    articles = []
    match profile:
        case "1":  # admin
            articles = queryDB("""
                select 
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                left join users u
                    on u.user_id = ar.article_created_by
                where ar.article_delete = false
                order by ar.article_id desc
            """, None)
        case "2":  # reviewer
            articles = queryDB("""
                select distinct
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                inner join article_reviewer rv
                    on rv.article_id = ar.article_id
                    and rv.user_id = %s
                    and rv.article_reviewer_active = true
                    and rv.article_reviewer_delete = false
                left join users u
                    on u.user_id = ar.article_created_by
                where ar.article_active = true
                  and ar.article_delete = false
                order by ar.article_id desc
            """, [user])
        case "3":  # author
            articles = queryDB("""
                select 
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                left join users u
                    on u.user_id = ar.article_created_by
                where ar.article_created_by = %s
                  and ar.article_delete = false
                order by ar.article_id desc
            """, [user])

    return JsonResponse({
        "success": True,
        "message": "Artículos obtenidos con éxito.",
        "data": articles
    }, safe=False, status=200)


@require_permission(endpoint="article", action="view")
def detail_article(request, article_id):
    profile = str(request.user.get("profile_id"))
    user = request.user.get("user_id")
    rows = []

    match profile:
        case "1":  # admin
            rows = queryDB("""
                select
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                left join users u
                    on u.user_id = ar.article_created_by
                where ar.article_id = %s
                  and ar.article_delete = false
                limit 1
            """, [article_id])
        case "2":  # reviewer
            rows = queryDB("""
                select distinct
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                inner join article_reviewer rv
                    on rv.article_id = ar.article_id
                    and rv.user_id = %s
                    and rv.article_reviewer_active = true
                    and rv.article_reviewer_delete = false
                left join users u
                    on u.user_id = ar.article_created_by
                where ar.article_id = %s
                  and ar.article_active = true
                  and ar.article_delete = false
                limit 1
            """, [user, article_id])
        case "3":  # author
            rows = queryDB("""
                select
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                left join users u
                    on u.user_id = ar.article_created_by
                where ar.article_id = %s
                  and ar.article_created_by = %s
                  and ar.article_delete = false
                limit 1
            """, [article_id, user])
        case _:
            return JsonResponse({
                "success": False,
                "message": "No tienes permisos para ver este artículo.",
                "data": None,
            }, status=403)

    if not rows:
        return JsonResponse({
            "success": False,
            "message": "Artículo no encontrado.",
            "data": None,
        }, status=404)

    article = rows[0]
    attachments = queryDB("""
        select *
        from article_attached
        where article_id = %s
          and article_attached_active = true
          and article_attached_delete = false
        order by article_attached_id desc
    """, [article_id])

    for att in attachments:
        if att.get("article_attached_url"):
            att["article_attached_url"] = generate_download_url(att["article_attached_url"])

    latest_attachment = attachments[0] if attachments else None
    article["article_attached_url"] = latest_attachment["article_attached_url"] if latest_attachment else None
    article["article_attached_version"] = latest_attachment["article_attached_version"] if latest_attachment else None
    article["attachments"] = attachments

    return JsonResponse({
        "success": True,
        "message": "Artículo obtenido con éxito.",
        "data": article
    }, status=200)


@require_permission(endpoint="article", action="create")
def create_article(request):
    """Crear un nuevo artículo."""
    if request.method != "POST":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    data = _parse_body(request)
    if not data and request.POST:
        data = request.POST.dict()

    subject = data.get("article_subject")
    content = data.get("article")
    topic_id = data.get("topic_id")

    if not subject or not content or not topic_id:
        return JsonResponse({
            "success": False,
            "message": "Los campos 'article_subject', 'topic_id' y 'article' son obligatorios.",
            "data": None,
        }, status=400)

    created_by_id = request.user.get("user_id")

    article = Article.objects.create(
        article_subject=subject,
        article_description=data.get("article_description", ""),
        topic_id_id=topic_id,
        article=content,
        article_date=data.get("article_date") or data.get("published_at"),
        article_created_by_id=created_by_id,
    )

    attached_url = data.get("article_attached_url")
    if attached_url:
        ArticleAttached.objects.create(
            article=article,
            article_attached_url=attached_url,
            article_attached_version="1.0",
            article_attached_created_by_id=created_by_id,
        )

    return JsonResponse({
        "success": True,
        "message": "Artículo creado con éxito.",
        "data": article.to_dict(),
    }, status=201)


@require_permission(endpoint="article", action="update")
def update_article(request, article_id):
    """Actualizar un artículo existente."""
    if request.method not in ("PUT", "PATCH"):
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    try:
        article = Article.objects.get(pk=article_id, article_delete=False)
    except Article.DoesNotExist:
        return JsonResponse({
            "success": False,
            "message": "Artículo no encontrado.",
            "data": None,
        }, status=404)

    data = _parse_body(request)
    if not data and request.POST:
        data = request.POST.dict()

    if "article_subject" in data:
        article.article_subject = data["article_subject"]

    if "article_description" in data:
        article.article_description = data["article_description"]

    if "article" in data:
        article.article = data["article"]

    if "topic_id" in data:
        article.topic_id_id = data["topic_id"]

    if "article_date" in data and data["article_date"]:
        article.article_date = data["article_date"]

    updated_by_id = request.user.get("user_id")
    if updated_by_id:
        article.article_updated_by_id = updated_by_id
    article.article_updated_at = timezone.now()

    attached_url = data.get("article_attached_url")


    if attached_url:
        latest_att = article.attachments.filter(
            article_attached_active=True,
            article_attached_delete=False,
        ).order_by("-article_attached_id").first()

        if not latest_att:
            next_version = "1.0"

        elif latest_att.article_attached_version == "1.0":
            next_version = "2.0"

        elif latest_att.article_attached_version == "2.0":
            next_version = "3.0"

        else:
            return JsonResponse({
                "success": False,
                "message": "El artículo ya tiene registrada su versión final para publicación.",
                "data": None,
            }, status=409)

        # Validar que la postulación pueda avanzar a la siguiente etapa.
        if next_version in ("2.0", "3.0"):
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT application_status
                    FROM application
                    WHERE article_id = %s
                      AND application_delete = FALSE
                    """,
                    [article_id]
                )
                application_statuses = {
                    row[0] for row in cursor.fetchall()
                }

            if not application_statuses:
                return JsonResponse({
                    "success": False,
                    "message": "No existe una postulación activa para este artículo.",
                    "data": None,
                }, status=404)

            if next_version == "2.0" and "ACEPTADO" not in application_statuses:
                return JsonResponse({
                    "success": False,
                    "message": "El artículo debe estar aceptado antes de registrar la versión para presentación.",
                    "data": None,
                }, status=409)

            if next_version == "3.0":
                if "CON AVAL PARA PRESENTACIÓN" not in application_statuses:
                    return JsonResponse({
                        "success": False,
                        "message": "El artículo debe tener aval para presentación antes de registrar la versión para publicación.",
                        "data": None,
                    }, status=409)

                if not article.article_copyright_url or not article.article_copyright_url.strip():
                    return JsonResponse({
                        "success": False,
                        "message": "Debe adjuntar el documento de cesión de copyright.",
                        "data": None,
                    }, status=400)

        ArticleAttached.objects.create(
            article=article,
            article_attached_url=attached_url,
            article_attached_version=next_version,
            article_attached_created_by_id=updated_by_id,
        )


    article.save()
    return JsonResponse({
        "success": True,
        "message": "Artículo actualizado con éxito.",
        "data": article.to_dict(),
    }, status=200)


@require_permission(endpoint="article", action="delete")
def delete_article(request, article_id):
    """Eliminar un artículo."""
    if request.method != "DELETE":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    try:
        article = Article.objects.get(pk=article_id, article_delete=False)
    except Article.DoesNotExist:
        return JsonResponse({
            "success": False,
            "message": "Artículo no encontrado.",
            "data": None,
        }, status=404)

    article.article_delete = True
    article.article_active = False
    article.article_updated_by_id = request.user.get("user_id")
    article.article_updated_at = timezone.now()
    article.save(update_fields=["article_delete", "article_active", "article_updated_by", "article_updated_at"])

    return JsonResponse({
        "success": True,
        "message": "Artículo eliminado exitosamente.",
        "data": None,
    }, status=200)


@require_permission(endpoint="article", action="view")
def assign_article_reviewers(request, article_id):
    """
    Asigna los tres revisores iniciales o replica los revisores originales
    en las etapas de presentación y publicación.
    """
    if request.method != "POST":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    # Solo el administrador puede asignar revisores.
    if str(request.user.get("profile_id")) != "1":
        return JsonResponse({
            "success": False,
            "message": "Solo el administrador puede asignar revisores.",
            "data": None,
        }, status=403)

    data = _parse_body(request)
    attached_id = data.get("article_attached_id")
    actor_id = request.user.get("user_id")

    if not attached_id:
        return JsonResponse({
            "success": False,
            "message": "El campo article_attached_id es obligatorio.",
            "data": None,
        }, status=400)

    attached = ArticleAttached.objects.filter(
        article_attached_id=attached_id,
        article_id=article_id,
        article_attached_active=True,
        article_attached_delete=False,
    ).first()

    if not attached:
        return JsonResponse({
            "success": False,
            "message": "Versión del artículo no encontrada.",
            "data": None,
        }, status=404)

    try:
        with transaction.atomic():

            # Obtener revisores originales.
            initial_attachment = ArticleAttached.objects.filter(
                article_id=article_id,
                article_attached_version="1.0",
                article_attached_active=True,
                article_attached_delete=False,
            ).order_by("article_attached_id").first()

            if attached.article_attached_version == "1.0":

                existing_assignments = ArticleReviewer.objects.filter(
                    article_id=article_id,
                    article_attached=attached,
                    article_reviewer_active=True,
                    article_reviewer_delete=False,
                ).exists()

                if existing_assignments:
                    return JsonResponse({
                        "success": False,
                        "message": "La evaluación inicial ya tiene una asignación.",
                        "data": None,
                    }, status=409)

                reviewer_ids = data.get("reviewer_ids")

                if not isinstance(reviewer_ids, list):
                    return JsonResponse({
                        "success": False,
                        "message": "Debe enviar una lista reviewer_ids.",
                        "data": None,
                    }, status=400)

                try:
                    reviewer_ids = [int(uid) for uid in reviewer_ids]
                except (TypeError, ValueError):
                    return JsonResponse({
                        "success": False,
                        "message": "Los identificadores de revisores deben ser números.",
                        "data": None,
                    }, status=400)

                if len(reviewer_ids) != 3 or len(set(reviewer_ids)) != 3:
                    return JsonResponse({
                        "success": False,
                        "message": "Debe seleccionar exactamente tres revisores diferentes.",
                        "data": None,
                    }, status=400)

            else:
                if not initial_attachment:
                    return JsonResponse({
                        "success": False,
                        "message": "Primero debe existir una asignación inicial.",
                        "data": None,
                    }, status=409)

                original_reviewers = ArticleReviewer.objects.filter(
                    article_id=article_id,
                    article_attached=initial_attachment,
                    article_reviewer_active=True,
                    article_reviewer_delete=False,
                ).values_list("user_id", flat=True).distinct()

                reviewer_ids = list(original_reviewers)

                if len(reviewer_ids) != 3:
                    return JsonResponse({
                        "success": False,
                        "message": "No se encontraron exactamente tres revisores originales.",
                        "data": None,
                    }, status=409)

                # Validar la secuencia de las etapas.
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT application_status
                        FROM application
                        WHERE article_id = %s
                            AND application_delete = FALSE
                        """,
                        [article_id]
                    )
                    application_status = cursor.fetchall()

                    if not application_status:
                        return JsonResponse({
                            "success": False,
                            "message": "No existe una postulación para este artículo.",
                            "data": None,
                        }, status=404)

                    statuses = {row[0] for row in application_status}

                if attached.article_attached_version == "2.0":
                    if "ACEPTADO" not in statuses:
                        return JsonResponse({
                            "success": False,
                            "message": "El artículo debe estar aceptado antes de asignar la revisión de presentación.",
                            "data": None,
                        }, status=409)

                elif attached.article_attached_version == "3.0":
                    if "CON AVAL PARA PRESENTACIÓN" not in statuses:
                        return JsonResponse({
                            "success": False,
                            "message": "El artículo debe tener aval para presentación antes de la revisión de publicación.",
                            "data": None,
                        }, status=409)

                    article = Article.objects.get(pk=article_id)

                    if not article.article_copyright_url:
                        return JsonResponse({
                            "success": False,
                            "message": "Debe adjuntar el documento de cesión de copyright.",
                            "data": None,
                        }, status=400)

            # Verificar que todos sean usuarios con perfil Reviewer.
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COUNT(DISTINCT user_id)
                    FROM users
                    WHERE user_id = ANY(%s)
                      AND profile_id = 2
                      AND user_active = TRUE
                      AND user_delete = FALSE
                    """,
                    [reviewer_ids]
                )
                valid_reviewers = cursor.fetchone()[0]

            if valid_reviewers != 3:
                return JsonResponse({
                    "success": False,
                    "message": "Todos los usuarios seleccionados deben ser revisores activos.",
                    "data": None,
                }, status=400)

            if ArticleReviewer.objects.filter(
                article_id=article_id,
                article_attached=attached,
                article_reviewer_active=True,
                article_reviewer_delete=False,
            ).exists():
                return JsonResponse({
                    "success": False,
                    "message": "Esta versión ya tiene revisores asignados.",
                    "data": None,
                }, status=409)

            for reviewer_id in reviewer_ids:
                ArticleReviewer.objects.create(
                    article_id=article_id,
                    article_attached=attached,
                    user_id=reviewer_id,
                    status="IN_REVIEW",
                    article_reviewer_created_by_id=actor_id,
            )

        return JsonResponse({
            "success": True,
            "message": "Revisores asignados correctamente.",
            "data": {
                "article_id": article_id,
                "article_attached_id": attached.article_attached_id,
                "article_attached_version": attached.article_attached_version,
                "reviewer_ids": reviewer_ids,
            },
        }, status=201)

    except Exception as e:
        return JsonResponse({
            "success": False,
            "message": "No fue posible asignar los revisores.",
            "data": str(e),
        }, status=500)


@require_permission(endpoint="article", action="view")
def submit_article_review(request, reviewer_id):
    """
    Registra el voto del revisor autenticado sobre su propia asignación.
    """
    if request.method != "PATCH":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    if str(request.user.get("profile_id")) != "2":
        return JsonResponse({
            "success": False,
            "message": "Solo los revisores pueden registrar evaluaciones.",
            "data": None,
        }, status=403)

    assignment = ArticleReviewer.objects.filter(
        article_reviewer_id=reviewer_id,
        user_id=request.user.get("user_id"),
        article_reviewer_active=True,
        article_reviewer_delete=False,
    ).select_related("article_attached").first()

    if not assignment:
        return JsonResponse({
            "success": False,
            "message": "No existe una asignación de revisión para este usuario.",
            "data": None,
        }, status=404)

    latest_attachment = ArticleAttached.objects.filter(
        article_id=assignment.article_id,
        article_attached_active=True,
        article_attached_delete=False,
    ).order_by("-article_attached_id").first()

    if (
        not latest_attachment
        or assignment.article_attached_id != latest_attachment.article_attached_id
    ):
        return JsonResponse({
            "success": False,
            "message": "No se pueden registrar evaluaciones sobre versiones anteriores del artículo.",
            "data": None,
        }, status=409)

    data = _parse_body(request)
    verdict = data.get("status")

    if verdict not in ("APPROVED", "REJECTED"):
        return JsonResponse({
            "success": False,
            "message": "El estado debe ser APPROVED o REJECTED.",
            "data": None,
        }, status=400)

    if assignment.status in ("APPROVED", "REJECTED"):
        return JsonResponse({
            "success": False,
            "message": "Esta evaluación ya fue registrada.",
            "data": None,
        }, status=409)

    assignment.status = verdict
    assignment.comment = data.get("comment")
    assignment.article_reviewer_updated_by_id = request.user.get("user_id")
    assignment.article_reviewer_updated_at = timezone.now()
    assignment.save(update_fields=[
        "status",
        "comment",
        "article_reviewer_updated_by",
        "article_reviewer_updated_at",
    ])

    return JsonResponse({
        "success": True,
        "message": "Evaluación registrada correctamente.",
        "data": {
            "article_reviewer_id": assignment.article_reviewer_id,
            "article_id": assignment.article_id,
            "article_attached_id": assignment.article_attached_id,
            "status": assignment.status,
        },
    }, status=200)
