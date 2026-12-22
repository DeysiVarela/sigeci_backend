import json
from django.http import JsonResponse
from django.utils import timezone
from django.db import connection, transaction
from util.utilDB import queryDB
from util.auth_service import require_permission
from util.uploads.uploads import delete_file, generate_download_url

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from .models import Article, ArticleAttached, ArticleReviewer, Coauthor, Topic


def _parse_body(request):
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}


MAX_COAUTHORS = 10


def _validate_coauthors(raw_coauthors, author_email=None):
    """Valida la lista `coauthors` recibida al crear o editar un artículo.

    Cada elemento usa los nombres de deploy/schema.sql: coauthor_fullname,
    coauthor_email, coauthor_collage (opcional) y, al editar, coauthor_id.
    Devuelve (lista_limpia, mensaje_de_error). Si hay error, la lista es None.
    """
    if not isinstance(raw_coauthors, list):
        return None, "El campo 'coauthors' debe ser una lista."
    if len(raw_coauthors) > MAX_COAUTHORS:
        return None, f"Un artículo puede tener máximo {MAX_COAUTHORS} coautores."

    clean = []
    seen_emails = set()
    seen_ids = set()
    author_email = (author_email or "").strip().lower()

    for index, item in enumerate(raw_coauthors, start=1):
        prefix = f"Coautor {index}: "
        if not isinstance(item, dict):
            return None, prefix + "formato inválido."

        fullname = str(item.get("coauthor_fullname") or "").strip()
        email = str(item.get("coauthor_email") or "").strip()
        collage = str(item.get("coauthor_collage") or "").strip()

        if not fullname:
            return None, prefix + "el nombre completo es obligatorio."
        if len(fullname) > 150:
            return None, prefix + "el nombre completo no puede superar 150 caracteres."
        if not email:
            return None, prefix + "el correo es obligatorio."
        if len(email) > 120:
            return None, prefix + "el correo no puede superar 120 caracteres."
        try:
            validate_email(email)
        except ValidationError:
            return None, prefix + "el correo no es válido."
        if len(collage) > 200:
            return None, prefix + "la institución no puede superar 200 caracteres."

        email_key = email.lower()
        if email_key in seen_emails:
            return None, prefix + "el correo está repetido en la lista de coautores."
        if author_email and email_key == author_email:
            return None, prefix + "el correo corresponde al autor principal."
        seen_emails.add(email_key)

        coauthor_id = item.get("coauthor_id")
        if coauthor_id is not None:
            if isinstance(coauthor_id, bool) or not isinstance(coauthor_id, int):
                return None, prefix + "coauthor_id debe ser un número entero."
            if coauthor_id in seen_ids:
                return None, prefix + "coauthor_id está repetido."
            seen_ids.add(coauthor_id)

        clean.append({
            "coauthor_id": coauthor_id,
            "coauthor_fullname": fullname,
            "coauthor_email": email,
            "coauthor_collage": collage or None,
        })

    return clean, None


def _user_email(user_id):
    if not user_id:
        return None
    rows = queryDB("select user_email from users where user_id = %s", [user_id])
    return rows[0]["user_email"] if rows else None


def _save_coauthors(article, coauthors, actor_id):
    """Deja los coautores del artículo igual a la lista recibida.

    - Con coauthor_id existente en este artículo: se actualiza.
    - Sin coauthor_id: se crea.
    - Los que ya estaban y no vienen en la lista: borrado lógico.
    Debe llamarse dentro de transaction.atomic().
    """
    now = timezone.now()
    existing = {
        c.coauthor_id: c
        for c in Coauthor.objects.filter(article=article, coauthor_delete=False)
    }
    kept_ids = set()

    for item in coauthors:
        coauthor_id = item["coauthor_id"]
        if coauthor_id is not None:
            current = existing.get(coauthor_id)
            if current is None:
                raise ValueError(f"El coautor {coauthor_id} no pertenece a este artículo.")
            current.coauthor_fullname = item["coauthor_fullname"]
            current.coauthor_email = item["coauthor_email"]
            current.coauthor_collage = item["coauthor_collage"]
            current.coauthor_active = True
            current.coauthor_updated_by_id = actor_id
            current.coauthor_updated_at = now
            current.save()
            kept_ids.add(coauthor_id)
        else:
            Coauthor.objects.create(
                article=article,
                coauthor_fullname=item["coauthor_fullname"],
                coauthor_email=item["coauthor_email"],
                coauthor_collage=item["coauthor_collage"],
                coauthor_created_by_id=actor_id,
            )

    for coauthor_id, current in existing.items():
        if coauthor_id not in kept_ids:
            current.coauthor_delete = True
            current.coauthor_active = False
            current.coauthor_updated_by_id = actor_id
            current.coauthor_updated_at = now
            current.save()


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
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name,
                    ap.application_status
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                left join users u
                    on u.user_id = ar.article_created_by
                left join lateral (
                    select a2.application_status
                    from application a2
                    where a2.article_id = ar.article_id
                      and a2.application_active = true
                      and a2.application_delete = false
                    order by a2.application_id desc
                    limit 1
                ) ap on true
                where ar.article_active = true
                  and ar.article_delete = false
                order by ar.article_id desc
            """, None)
        case "2":  # reviewer
            articles = queryDB("""
                select distinct
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name,
                    ap.application_status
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
                left join lateral (
                    select a2.application_status
                    from application a2
                    where a2.article_id = ar.article_id
                      and a2.application_active = true
                      and a2.application_delete = false
                    order by a2.application_id desc
                    limit 1
                ) ap on true
                where ar.article_active = true
                  and ar.article_delete = false
                order by ar.article_id desc
            """, [user])
        case "3":  # author
            articles = queryDB("""
                select 
                    ar.*,
                    tp.topic_subject,
                    trim(coalesce(u.user_name, '') || ' ' || coalesce(u.user_lastname, '')) as article_created_by_name,
                    ap.application_status
                from article ar
                inner join topic tp
                    on tp.topic_id = ar.topic_id
                left join users u
                    on u.user_id = ar.article_created_by
                left join lateral (
                    select a2.application_status
                    from application a2
                    where a2.article_id = ar.article_id
                      and a2.application_active = true
                      and a2.application_delete = false
                    order by a2.application_id desc
                    limit 1
                ) ap on true
                where ar.article_created_by = %s
                  and ar.article_active = true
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
                  and ar.article_active = true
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
                  and ar.article_active = true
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

    if article.get("article_copyright_url"):
        article["article_copyright_url"] = generate_download_url(article["article_copyright_url"])

    latest_attachment = attachments[0] if attachments else None
    article["article_attached_url"] = latest_attachment["article_attached_url"] if latest_attachment else None
    article["article_attached_version"] = latest_attachment["article_attached_version"] if latest_attachment else None
    article["attachments"] = attachments
    article["coauthors"] = queryDB("""
        select coauthor_id, article_id, coauthor_fullname, coauthor_email, coauthor_collage
        from coauthor
        where article_id = %s
          and coauthor_active = true
          and coauthor_delete = false
        order by coauthor_id
    """, [article_id])

    article["applications"] = queryDB("""
        select
            ap.application_id,
            ap.article_id,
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
            ap.application_created_at
        from application ap
        inner join event ev
            on ev.event_id = ap.event_id
        where ap.article_id = %s
          and ap.application_active = true
          and ap.application_delete = false
        order by ap.application_id desc
    """, [article_id])

    # Evaluaciones del artículo, segmentadas por perfil:
    # admin: todas, con el nombre del jurado;
    # jurado: todas de forma anónima, marcando la suya con is_mine;
    # autor: todas pero anónimas, y el comentario solo cuando ya hay veredicto.
    review_columns = """
            rv.article_reviewer_id,
            rv.article_attached_id,
            att.article_attached_version,
            rv.status,
            case when rv.status in ('APPROVED', 'REJECTED') then rv.comment else null end as comment,
            rv.article_reviewer_updated_at
    """
    review_from = """
        from article_reviewer rv
        inner join article_attached att
            on att.article_attached_id = rv.article_attached_id
            and att.article_attached_active = true
            and att.article_attached_delete = false
    """
    review_where = """
        where rv.article_id = %s
          and rv.article_reviewer_active = true
          and rv.article_reviewer_delete = false
    """
    review_order = " order by rv.article_attached_id, rv.article_reviewer_id"

    if profile == "1":
        article["reviews"] = queryDB(
            "select " + review_columns + """,
            rv.user_id,
            trim(coalesce(ru.user_name, '') || ' ' || coalesce(ru.user_lastname, '')) as reviewer_name
            """ + review_from + """
        left join users ru
            on ru.user_id = rv.user_id
            """ + review_where + review_order,
            [article_id],
        )
    elif profile == "2":
        article["reviews"] = queryDB(
            "select " + review_columns + """,
            case when rv.user_id = %s then true else false end as is_mine
            """ + review_from + review_where + review_order,
            [user, article_id],
        )
    else:
        article["reviews"] = queryDB(
            "select " + review_columns + review_from + review_where + review_order,
            [article_id],
        )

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

    coauthors = []
    if "coauthors" in data:
        coauthors, coauthors_error = _validate_coauthors(
            data["coauthors"],
            author_email=_user_email(created_by_id),
        )
        if coauthors_error:
            return JsonResponse({
                "success": False,
                "message": coauthors_error,
                "data": None,
            }, status=400)
        if any(item["coauthor_id"] is not None for item in coauthors):
            return JsonResponse({
                "success": False,
                "message": "Al crear un artículo los coautores no deben incluir coauthor_id.",
                "data": None,
            }, status=400)

    with transaction.atomic():
        article = Article.objects.create(
            article_subject=subject,
            article_description=data.get("article_description", ""),
            topic_id_id=topic_id,
            article=content,
            article_date=data.get("article_date"),
            article_copyright_url=(data.get("article_copyright_url") or "").strip() or None,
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

        _save_coauthors(article, coauthors, created_by_id)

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
        article = Article.objects.get(pk=article_id, article_active=True, article_delete=False)
    except Article.DoesNotExist:
        return JsonResponse({
            "success": False,
            "message": "Artículo no encontrado.",
            "data": None,
        }, status=404)

    data = _parse_body(request)
    if not data and request.POST:
        data = request.POST.dict()

    coauthors = None
    if "coauthors" in data:
        coauthors, coauthors_error = _validate_coauthors(
            data["coauthors"],
            author_email=_user_email(article.article_created_by_id),
        )
        if coauthors_error:
            return JsonResponse({
                "success": False,
                "message": coauthors_error,
                "data": None,
            }, status=400)
        own_ids = set(
            Coauthor.objects.filter(article=article, coauthor_delete=False)
            .values_list("coauthor_id", flat=True)
        )
        unknown_ids = [
            item["coauthor_id"] for item in coauthors
            if item["coauthor_id"] is not None and item["coauthor_id"] not in own_ids
        ]
        if unknown_ids:
            return JsonResponse({
                "success": False,
                "message": f"El coautor {unknown_ids[0]} no pertenece a este artículo.",
                "data": None,
            }, status=400)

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

    if "article_copyright_url" in data:
        copyright_url = (data.get("article_copyright_url") or "").strip()
        article.article_copyright_url = copyright_url or None

    updated_by_id = request.user.get("user_id")
    if updated_by_id:
        article.article_updated_by_id = updated_by_id
    article.article_updated_at = timezone.now()

    attached_url = data.get("article_attached_url")
    created_attachment = None
    replaced_initial_attachment = None
    next_version = None
    event_deadlines = None

    if attached_url:
        latest_att = article.attachments.filter(
            article_attached_active=True,
            article_attached_delete=False,
        ).order_by("-article_attached_id").first()

        if not latest_att:
            next_version = "1.0"

        elif latest_att.article_attached_version == "1.0":
            # Si aún no está ACEPTADO ni tiene veredictos, permitir reemplazar el PDF inicial (v1.0).
            has_verdicts = ArticleReviewer.objects.filter(
                article_attached=latest_att,
                status__in=("APPROVED", "REJECTED"),
                article_reviewer_active=True,
                article_reviewer_delete=False,
            ).exists()
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        ap.application_status,
                        ev.event_application_date,
                        ev.event_fix_application_date,
                        ev.event_fix_review_end_date,
                        ev.event_post_date,
                        ev.event_review_post_date
                    FROM application ap
                    INNER JOIN event ev ON ev.event_id = ap.event_id
                    WHERE ap.article_id = %s
                      AND ap.application_active = TRUE
                      AND ap.application_delete = FALSE
                    ORDER BY ap.application_id DESC
                    """,
                    [article_id],
                )
                app_rows = cursor.fetchall()

            application_statuses = {row[0] for row in app_rows}
            event_deadlines = app_rows[0] if app_rows else None

            if "ACEPTADO" in application_statuses:
                next_version = "2.0"
            elif not app_rows or (
                not has_verdicts
                and "CON AVAL PARA PRESENTACIÓN" not in application_statuses
                and "CON AVAL PARA PUBLICACIÓN" not in application_statuses
                and "RECHAZADO" not in application_statuses
            ):
                today = timezone.localtime(timezone.now()).date()
                if event_deadlines and event_deadlines[1] is not None and today > event_deadlines[1]:
                    return JsonResponse({
                        "success": False,
                        "message": f"La fecha límite para reemplazar la propuesta inicial ({event_deadlines[1].isoformat()}) ya cerró.",
                        "data": None,
                    }, status=400)
                replaced_initial_attachment = latest_att
            else:
                return JsonResponse({
                    "success": False,
                    "message": "El artículo debe estar aceptado antes de registrar la versión para presentación.",
                    "data": None,
                }, status=409)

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
            today = timezone.localtime(timezone.now()).date()
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        ap.application_status,
                        ev.event_fix_application_date,
                        ev.event_fix_review_end_date,
                        ev.event_post_date,
                        ev.event_review_post_date
                    FROM application ap
                    INNER JOIN event ev ON ev.event_id = ap.event_id
                    WHERE ap.article_id = %s
                      AND ap.application_active = TRUE
                      AND ap.application_delete = FALSE
                    ORDER BY ap.application_id DESC
                    """,
                    [article_id]
                )
                app_rows = cursor.fetchall()

            if not app_rows:
                return JsonResponse({
                    "success": False,
                    "message": "No existe una postulación activa para este artículo.",
                    "data": None,
                }, status=404)

            application_statuses = {row[0] for row in app_rows}
            event_deadlines = app_rows[0]

            if next_version == "2.0":
                if "ACEPTADO" not in application_statuses:
                    return JsonResponse({
                        "success": False,
                        "message": "El artículo debe estar aceptado antes de registrar la versión para presentación.",
                        "data": None,
                    }, status=409)
                if event_deadlines[1] is not None and today > event_deadlines[1]:
                    return JsonResponse({
                        "success": False,
                        "message": f"La fecha límite para entregar la versión corregida ({event_deadlines[1].isoformat()}) ya cerró.",
                        "data": None,
                    }, status=400)

            if next_version == "3.0":
                if "CON AVAL PARA PRESENTACIÓN" not in application_statuses:
                    return JsonResponse({
                        "success": False,
                        "message": "El artículo debe tener aval para presentación antes de registrar la versión para publicación.",
                        "data": None,
                    }, status=409)
                if event_deadlines[3] is not None and today > event_deadlines[3]:
                    return JsonResponse({
                        "success": False,
                        "message": f"La fecha límite para entregar la versión final ({event_deadlines[3].isoformat()}) ya cerró.",
                        "data": None,
                    }, status=400)

                if not article.article_copyright_url or not article.article_copyright_url.strip():
                    return JsonResponse({
                        "success": False,
                        "message": "Debe adjuntar el documento de cesión de copyright.",
                        "data": None,
                    }, status=400)

    try:
        with transaction.atomic():
            article.save()
            if replaced_initial_attachment is not None:
                replaced_initial_attachment.article_attached_url = attached_url
                replaced_initial_attachment.article_attached_updated_by_id = updated_by_id
                replaced_initial_attachment.article_attached_updated_at = timezone.now()
                replaced_initial_attachment.save(update_fields=[
                    "article_attached_url",
                    "article_attached_updated_by",
                    "article_attached_updated_at",
                ])
            elif attached_url:
                created_attachment = ArticleAttached.objects.create(
                    article=article,
                    article_attached_url=attached_url,
                    article_attached_version=next_version,
                    article_attached_created_by_id=updated_by_id,
                )
                if next_version in ("2.0", "3.0"):
                    deadline = None
                    if event_deadlines:
                        deadline = event_deadlines[2] if next_version == "2.0" else event_deadlines[4]
                    _replicate_original_reviewers_for_attached(
                        article.article_id,
                        created_attachment,
                        updated_by_id,
                        evaluation_deadline=deadline,
                    )
            if coauthors is not None:
                _save_coauthors(article, coauthors, updated_by_id)
    except ValueError as exc:
        return JsonResponse({
            "success": False,
            "message": str(exc),
            "data": None,
        }, status=400)

    return JsonResponse({
        "success": True,
        "message": "Artículo actualizado con éxito.",
        "data": article.to_dict(),
    }, status=200)


@require_permission(endpoint="article", action="inactive")
def deactivate_article(request, article_id):
    """Deshabilitar un artículo (acción definitiva: no se vuelve a habilitar).

    El artículo deja de aparecer en las consultas y en la agenda, pero se
    conserva en la base de datos junto con su histórico. Solo el administrador.
    """
    if request.method not in ("PUT", "PATCH"):
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    if str(request.user.get("profile_id")) != "1":
        return JsonResponse({
            "success": False,
            "message": "No tienes permisos para esta acción.",
            "data": None,
        }, status=403)

    try:
        article = Article.objects.get(pk=article_id, article_active=True, article_delete=False)
    except Article.DoesNotExist:
        return JsonResponse({
            "success": False,
            "message": "Artículo no encontrado.",
            "data": None,
        }, status=404)

    article.article_active = False
    article.article_updated_by_id = request.user.get("user_id")
    article.article_updated_at = timezone.now()
    article.save(update_fields=["article_active", "article_updated_by", "article_updated_at"])

    return JsonResponse({
        "success": True,
        "message": "Artículo deshabilitado con éxito.",
        "data": None,
    }, status=200)


def _replicate_original_reviewers_for_attached(article_id, attached, actor_id, evaluation_deadline=None):
    """Replica automáticamente los 3 revisores originales de v1.0 en v2.0 o v3.0."""
    initial_attachment = ArticleAttached.objects.filter(
        article_id=article_id,
        article_attached_version="1.0",
        article_attached_active=True,
        article_attached_delete=False,
    ).order_by("article_attached_id").first()

    if not initial_attachment:
        return []

    original_reviewer_ids = list(
        ArticleReviewer.objects.filter(
            article_id=article_id,
            article_attached=initial_attachment,
            article_reviewer_active=True,
            article_reviewer_delete=False,
        ).values_list("user_id", flat=True).distinct()
    )

    if len(original_reviewer_ids) != 3:
        return []

    already_assigned = ArticleReviewer.objects.filter(
        article_id=article_id,
        article_attached=attached,
        article_reviewer_active=True,
        article_reviewer_delete=False,
    ).exists()
    if already_assigned:
        return original_reviewer_ids

    for reviewer_id in original_reviewer_ids:
        ArticleReviewer.objects.create(
            article_id=article_id,
            article_attached=attached,
            user_id=reviewer_id,
            status="IN_REVIEW",
            evaluation_deadline=evaluation_deadline,
            article_reviewer_created_by_id=actor_id,
        )
    return original_reviewer_ids


@require_permission(endpoint="article", action="view")
def list_article_attachments(request, article_id):
    """GET /api/v1/article/<article_id>/attachments - Lista las versiones adjuntas del artículo."""
    if request.method != "GET":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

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

    return JsonResponse({
        "success": True,
        "message": "Adjuntos obtenidos con éxito.",
        "data": attachments,
    }, status=200)


@require_permission(endpoint="article", action="update")
def create_article_attachment(request, article_id):
    """POST /api/v1/article/<article_id>/attachments/create - Sube una nueva versión PDF del artículo."""
    if request.method != "POST":
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    article = Article.objects.filter(pk=article_id, article_active=True, article_delete=False).first()
    if not article:
        return JsonResponse({"success": False, "message": "Artículo no encontrado.", "data": None}, status=404)

    data = _parse_body(request)
    attached_url = (data.get("article_attached_url") or "").strip()
    if not attached_url:
        return JsonResponse({
            "success": False,
            "message": "El campo 'article_attached_url' es obligatorio.",
            "data": None,
        }, status=400)

    if "article_copyright_url" in data:
        article.article_copyright_url = (data.get("article_copyright_url") or "").strip() or None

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

    event_deadlines = None
    if next_version in ("2.0", "3.0"):
        today = timezone.localtime(timezone.now()).date()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    ap.application_status,
                    ev.event_fix_application_date,
                    ev.event_fix_review_end_date,
                    ev.event_post_date,
                    ev.event_review_post_date
                FROM application ap
                INNER JOIN event ev ON ev.event_id = ap.event_id
                WHERE ap.article_id = %s
                  AND ap.application_active = TRUE
                  AND ap.application_delete = FALSE
                ORDER BY ap.application_id DESC
                """,
                [article_id],
            )
            app_rows = cursor.fetchall()

        if not app_rows:
            return JsonResponse({
                "success": False,
                "message": "No existe una postulación activa para este artículo.",
                "data": None,
            }, status=404)

        statuses = {row[0] for row in app_rows}
        event_deadlines = app_rows[0]

        if next_version == "2.0":
            if "ACEPTADO" not in statuses:
                return JsonResponse({
                    "success": False,
                    "message": "El artículo debe estar aceptado antes de registrar la versión para presentación.",
                    "data": None,
                }, status=409)
            if event_deadlines[1] is not None and today > event_deadlines[1]:
                return JsonResponse({
                    "success": False,
                    "message": f"La fecha límite para entregar la versión corregida ({event_deadlines[1].isoformat()}) ya cerró.",
                    "data": None,
                }, status=400)

        if next_version == "3.0":
            if "CON AVAL PARA PRESENTACIÓN" not in statuses:
                return JsonResponse({
                    "success": False,
                    "message": "El artículo debe tener aval para presentación antes de registrar la versión para publicación.",
                    "data": None,
                }, status=409)
            if event_deadlines[3] is not None and today > event_deadlines[3]:
                return JsonResponse({
                    "success": False,
                    "message": f"La fecha límite para entregar la versión final ({event_deadlines[3].isoformat()}) ya cerró.",
                    "data": None,
                }, status=400)
            if not article.article_copyright_url or not article.article_copyright_url.strip():
                return JsonResponse({
                    "success": False,
                    "message": "Debe adjuntar el documento de cesión de copyright.",
                    "data": None,
                }, status=400)

    actor_id = request.user.get("user_id")
    with transaction.atomic():
        if "article_copyright_url" in data:
            article.article_updated_by_id = actor_id
            article.article_updated_at = timezone.now()
            article.save(update_fields=["article_copyright_url", "article_updated_by", "article_updated_at"])

        attached = ArticleAttached.objects.create(
            article=article,
            article_attached_url=attached_url,
            article_attached_version=next_version,
            article_attached_created_by_id=actor_id,
        )
        replicated_reviewers = []
        if next_version in ("2.0", "3.0"):
            deadline = None
            if event_deadlines:
                deadline = event_deadlines[2] if next_version == "2.0" else event_deadlines[4]
            replicated_reviewers = _replicate_original_reviewers_for_attached(
                article.article_id,
                attached,
                actor_id,
                evaluation_deadline=deadline,
            )

    return JsonResponse({
        "success": True,
        "message": "Adjunto registrado con éxito.",
        "data": {
            "article_attached_id": attached.article_attached_id,
            "article_id": article.article_id,
            "article_attached_version": attached.article_attached_version,
            "article_attached_url": generate_download_url(attached.article_attached_url),
            "replicated_reviewers": replicated_reviewers,
        },
    }, status=201)


@require_permission(endpoint="article", action="update")
def delete_article_attachment(request, article_id, attached_id):
    """DELETE /api/v1/article/<article_id>/attachments/<attached_id>/delete - Borrado lógico de un adjunto."""
    if request.method not in ("DELETE", "POST"):
        return JsonResponse({"success": False, "message": "Método no permitido.", "data": None}, status=405)

    attached = ArticleAttached.objects.filter(
        article_attached_id=attached_id,
        article_id=article_id,
        article_attached_active=True,
        article_attached_delete=False,
    ).first()
    if not attached:
        return JsonResponse({"success": False, "message": "Adjunto no encontrado.", "data": None}, status=404)

    has_verdicts = ArticleReviewer.objects.filter(
        article_attached=attached,
        status__in=("APPROVED", "REJECTED"),
        article_reviewer_active=True,
        article_reviewer_delete=False,
    ).exists()
    if has_verdicts:
        return JsonResponse({
            "success": False,
            "message": "No es posible eliminar una versión que ya tiene evaluaciones registradas.",
            "data": None,
        }, status=409)

    actor_id = request.user.get("user_id")
    attached.article_attached_active = False
    attached.article_attached_delete = True
    attached.article_attached_updated_by_id = actor_id
    attached.article_attached_updated_at = timezone.now()
    attached.save(update_fields=[
        "article_attached_active",
        "article_attached_delete",
        "article_attached_updated_by",
        "article_attached_updated_at",
    ])

    return JsonResponse({
        "success": True,
        "message": "Adjunto eliminado con éxito.",
        "data": None,
    }, status=200)


@require_permission(endpoint="article", action="view")
def assign_article_reviewers(request, article_id):
    """
    Asigna los tres revisores iniciales (de forma manual o aleatoria) o replica
    los revisores originales en las etapas de presentación y publicación.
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

                if reviewer_ids is None:
                    # Asignación aleatoria de 3 revisores activos (excluyendo al autor del artículo).
                    author_id = Article.objects.values_list(
                        "article_created_by_id", flat=True
                    ).get(pk=article_id)

                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT user_id
                            FROM (
                                SELECT DISTINCT u.user_id
                                FROM users u
                                INNER JOIN user_profiles up
                                    ON up.user_id = u.user_id
                                WHERE up.profile_id = 2
                                  AND u.user_active = TRUE
                                  AND u.user_delete = FALSE
                                  AND u.user_id IS DISTINCT FROM %s
                            ) AS eligible_reviewers
                            ORDER BY RANDOM()
                            LIMIT 3
                            """,
                            [author_id],
                        )
                        reviewer_ids = [row[0] for row in cursor.fetchall()]

                    if len(reviewer_ids) != 3:
                        return JsonResponse({
                            "success": False,
                            "message": "No hay suficientes revisores activos disponibles para asignación aleatoria.",
                            "data": None,
                        }, status=409)
                else:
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

            # Verificar que todos sean usuarios con perfil Reviewer (tabla intermedia user_profiles).
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COUNT(DISTINCT u.user_id)
                    FROM users u
                    INNER JOIN user_profiles up
                        ON up.user_id = u.user_id
                    WHERE u.user_id = ANY(%s)
                      AND up.profile_id = 2
                      AND u.user_active = TRUE
                      AND u.user_delete = FALSE
                    """,
                    [reviewer_ids],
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
def update_article_reviewers(request, article_id):
    """
    PUT/PATCH /api/v1/article/<article_id>/reviewers/update
    Permite al administrador editar/reasignar los 3 jurados de una versión
    mientras no existan evaluaciones (APPROVED/REJECTED) registradas en esa versión.
    """
    if request.method not in ("PUT", "PATCH"):
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    if str(request.user.get("profile_id")) != "1":
        return JsonResponse({
            "success": False,
            "message": "Solo el administrador puede editar los jurados asignados.",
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

    has_verdicts = ArticleReviewer.objects.filter(
        article_id=article_id,
        article_attached=attached,
        status__in=("APPROVED", "REJECTED"),
        article_reviewer_active=True,
        article_reviewer_delete=False,
    ).exists()

    if has_verdicts:
        return JsonResponse({
            "success": False,
            "message": "No es posible editar los jurados porque ya hay evaluaciones registradas en esta versión.",
            "data": None,
        }, status=409)

    reviewer_ids = data.get("reviewer_ids")
    author_id = Article.objects.values_list("article_created_by_id", flat=True).get(pk=article_id)

    if reviewer_ids is None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT user_id
                FROM (
                    SELECT DISTINCT u.user_id
                    FROM users u
                    INNER JOIN user_profiles up
                        ON up.user_id = u.user_id
                    WHERE up.profile_id = 2
                      AND u.user_active = TRUE
                      AND u.user_delete = FALSE
                      AND u.user_id IS DISTINCT FROM %s
                ) AS eligible_reviewers
                ORDER BY RANDOM()
                LIMIT 3
                """,
                [author_id],
            )
            reviewer_ids = [row[0] for row in cursor.fetchall()]

        if len(reviewer_ids) != 3:
            return JsonResponse({
                "success": False,
                "message": "No hay suficientes revisores activos disponibles para asignación aleatoria.",
                "data": None,
            }, status=409)
    else:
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
        if author_id in reviewer_ids:
            return JsonResponse({
                "success": False,
                "message": "El autor del artículo no puede ser asignado como jurado.",
                "data": None,
            }, status=400)

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COUNT(DISTINCT u.user_id)
            FROM users u
            INNER JOIN user_profiles up
                ON up.user_id = u.user_id
            WHERE u.user_id = ANY(%s)
              AND up.profile_id = 2
              AND u.user_active = TRUE
              AND u.user_delete = FALSE
            """,
            [reviewer_ids],
        )
        valid_reviewers = cursor.fetchone()[0]

    if valid_reviewers != 3:
        return JsonResponse({
            "success": False,
            "message": "Todos los usuarios seleccionados deben ser revisores activos.",
            "data": None,
        }, status=400)

    now = timezone.now()
    with transaction.atomic():
        # Desactivar los revisores actuales de esta versión que ya no estén seleccionados.
        ArticleReviewer.objects.filter(
            article_id=article_id,
            article_attached=attached,
            article_reviewer_active=True,
            article_reviewer_delete=False,
        ).exclude(user_id__in=reviewer_ids).update(
            article_reviewer_active=False,
            article_reviewer_delete=True,
            article_reviewer_updated_by_id=actor_id,
            article_reviewer_updated_at=now,
        )

        # Respetar la restricción UNIQUE (article_id, article_attached_id, user_id): reactivar/actualizar si ya existe en esta versión.
        for reviewer_id in reviewer_ids:
            existing = ArticleReviewer.objects.filter(
                article_id=article_id,
                article_attached=attached,
                user_id=reviewer_id,
            ).first()
            if existing:
                existing.status = "IN_REVIEW"
                existing.comment = None
                existing.article_reviewer_active = True
                existing.article_reviewer_delete = False
                existing.article_reviewer_updated_by_id = actor_id
                existing.article_reviewer_updated_at = now
                existing.save(update_fields=[
                    "status",
                    "comment",
                    "article_reviewer_active",
                    "article_reviewer_delete",
                    "article_reviewer_updated_by",
                    "article_reviewer_updated_at",
                ])
            else:
                ArticleReviewer.objects.create(
                    article_id=article_id,
                    article_attached=attached,
                    user_id=reviewer_id,
                    status="IN_REVIEW",
                    article_reviewer_created_by_id=actor_id,
                )

    return JsonResponse({
        "success": True,
        "message": "Jurados actualizados correctamente.",
        "data": {
            "article_id": article_id,
            "article_attached_id": attached.article_attached_id,
            "article_attached_version": attached.article_attached_version,
            "reviewer_ids": reviewer_ids,
        },
    }, status=200)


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

    # Validar fecha límite de revisión según la etapa del adjunto.
    stage_version = assignment.article_attached.article_attached_version
    today = timezone.localtime(timezone.now()).date()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                ev.event_review_end_date,
                ev.event_fix_review_end_date,
                ev.event_review_post_date
            FROM application ap
            INNER JOIN event ev ON ev.event_id = ap.event_id
            WHERE ap.article_id = %s
              AND ap.application_active = TRUE
              AND ap.application_delete = FALSE
            ORDER BY ap.application_id DESC
            LIMIT 1
            """,
            [assignment.article_id],
        )
        deadline_row = cursor.fetchone()

    if deadline_row:
        stage_deadline = None
        if stage_version == "1.0":
            stage_deadline = deadline_row[0]
        elif stage_version == "2.0":
            stage_deadline = deadline_row[1]
        elif stage_version == "3.0":
            stage_deadline = deadline_row[2]
        if stage_deadline is not None and today > stage_deadline:
            return JsonResponse({
                "success": False,
                "message": f"La fecha límite de revisión para esta etapa ({stage_deadline.isoformat()}) ya cerró.",
                "data": None,
            }, status=400)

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