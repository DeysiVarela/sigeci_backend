import json
from django.http import JsonResponse
from django.utils import timezone
from django.db import connection
from django.db.models import Max
from util.utilDB import queryDB
from util.auth_service import require_permission
from util.uploads.uploads import delete_file, generate_download_url

from .models import Article, ArticleAttached, Topic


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
    next_order = (Article.objects.aggregate(max_order=Max("article_order"))["max_order"] or 0) + 1

    article = Article.objects.create(
        article_subject=subject,
        article_description=data.get("article_description", ""),
        topic_id_id=topic_id,
        article=content,
        article_date=data.get("article_date") or data.get("published_at"),
        article_order=next_order,
        article_created_by_id=created_by_id,
    )

    attached_url = data.get("article_attached_url")
    if attached_url:
        ArticleAttached.objects.create(
            article=article,
            article_attached_url=attached_url,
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
        existing_attachments = article.attachments.filter(
            article_attached_active=True,
            article_attached_delete=False,
        )
        for att in existing_attachments:
            if att.article_attached_url and att.article_attached_url != attached_url:
                delete_file(att.article_attached_url)

        latest_att = existing_attachments.first()
        if latest_att:
            latest_att.article_attached_url = attached_url
            if updated_by_id:
                latest_att.article_attached_updated_by_id = updated_by_id
            latest_att.article_attached_updated_at = timezone.now()
            latest_att.save()
        else:
            ArticleAttached.objects.create(
                article=article,
                article_attached_url=attached_url,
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