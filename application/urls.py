from django.urls import re_path

from .views import create_application

urlpatterns = [
    re_path(r"^application/create/?$", create_application, name="application-create"),
]
