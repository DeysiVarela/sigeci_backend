import json
from django.http import JsonResponse
from django.utils import timezone
from util.utilDB import queryDB
from util.auth_service import require_permission
from util.uploads.uploads import delete_file, generate_download_url

from .models import Article, ArticleAttached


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
        article_date=data.get("article_date") if data.get("article_date") else timezone.now().date(),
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
