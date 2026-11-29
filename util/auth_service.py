
import jwt
import os
import logging
from functools import wraps
from util.enum.Codes import Codes
from django.db import connection
from django.http import JsonResponse
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny

logger = logging.getLogger(__name__)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")

# Decodificamos token
def decode_token(token_header):
    if not token_header:
        return None
    token = token_header.split(" ")[1] if token_header.startswith("Bearer ") else token_header
    try:
        payload = jwt.decode(token, key=SECRET_KEY, algorithms=["HS256"])
        return payload
    except Exception as e:
        logger.error(f"Error al decodificar token: {e}")
        return None

# Validar seed Token
def validate_seed_token(user_id, user_seed_token):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM users WHERE user_id = %s AND user_seed_token = %s",
            [user_id, user_seed_token]
        )
        row = cursor.fetchone()
        return bool(row and row[0])


# validamos permisos del usuario para su peticion
def check_permission(user_id, profile, endpoint, action):
    """True si el perfil (que además pertenece al usuario) tiene `action` sobre `endpoint`.
    Une los permisos de todas las filas del recurso; sin filas => False (403, no 500)."""
    try:
        profile = int(profile)
    except (TypeError, ValueError):
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT pa.profile_action_permissions
               FROM profile_action pa
               INNER JOIN profile p ON pa.profile_id = p.profile_id
               INNER JOIN user_profiles up ON up.profile_id = p.profile_id
               WHERE pa.profile_id = %s
                 AND up.user_id = %s
                 AND pa.profile_action_action = %s""",
            [profile, user_id, endpoint]
        )
        permissions = set()
        for (value,) in cursor.fetchall():
            permissions.update(p.strip() for p in (value or "").split("|") if p.strip())
    return action in permissions


def require_permission(endpoint: str, action: str):
    def decorator(func):
        @wraps(func)
        def wrapper(request, *args, **kwargs):
            token = request.headers.get("Authorization")
            profile = request.headers.get("profile")
            payload = decode_token(token)
            if not payload:
                return JsonResponse({
                    "message": Codes.UNAUTHORIZED.value,
                    "success": False,
                    "internMessage": "Token inválido o expirado"
                }, status=401)
            user_id         = payload.get("user_id")
            user_seed_token = payload.get("user_seed_token")

            user = {
                "user_id":          user_id,
                "profile_id":       profile,
                "user_seed_token":  user_seed_token
            }
            
            request.user = user

            if not validate_seed_token(user_id, user_seed_token):
                return JsonResponse({
                    "message": Codes.NOT_PERMISSION.value,
                    "success": False,
                    "internMessage": "Your user needs to login again",
                    "action": "closeSession"
                }, status=401)
            
            if not check_permission(user_id, profile, endpoint, action):
                return JsonResponse({
                    "message": Codes.NOT_PERMISSION.value,
                    "success": False,
                    "internMessage": "you don't have permission"
                }, status=403)

            return func(request, *args, **kwargs)
        return wrapper
    return decorator


def require_permission_drf(endpoint: str, action: str):
    def decorator(func):
        @wraps(func)
        def wrapper(self, request, *args, **kwargs):
            token = request.headers.get("Authorization")
            profile = request.headers.get("profile")
            payload = decode_token(token)
            if not payload:
                return Response({
                    "message": Codes.UNAUTHORIZED.value,
                    "success": False,
                    "internMessage": "Token inválido o expirado"
                }, status=401)
            user_id         = payload.get("user_id")
            user_seed_token = payload.get("user_seed_token")

            user = {
                "user_id":          user_id,
                "profile_id":       profile,
                "user_seed_token":  user_seed_token
            }

            request.user = user

            if not validate_seed_token(user_id, user_seed_token):
                return Response({
                    "message": Codes.NOT_PERMISSION.value,
                    "success": False,
                    "internMessage": "Your user needs to login again",
                    "action": "closeSession"
                }, status=401)

            if not check_permission(user_id, profile, endpoint, action):
                return Response({
                    "message": Codes.NOT_PERMISSION.value,
                    "success": False,
                    "internMessage": "you don't have permission"
                }, status=403)

            return func(self, request, *args, **kwargs)
        return wrapper
    return decorator


class SigeciAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]