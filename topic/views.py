from django.http import JsonResponse
from util.auth_service import require_permission
from util.utilDB import queryDB


@require_permission(endpoint="article", action="view")
def list_topics(request):
    """Listar temas activos."""
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "message": "Método no permitido.",
            "data": None,
        }, status=405)

    topics = queryDB("""
        select
            topic_id,
            topic_subject,
            topic_description
        from topic
        where topic_active = true
          and topic_delete = false
        order by topic_id asc
    """, None)

    return JsonResponse({
        "success": True,
        "message": "Temas obtenidos con éxito.",
        "data": topics,
    }, status=200)
