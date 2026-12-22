from django.urls import re_path

from .views import (
    create_application,
    delete_application,
    detail_application,
    list_applications,
    update_application,
)

urlpatterns = [
    re_path(r"^application/?$", list_applications, name="application-list"),
    re_path(r"^application/create/?$", create_application, name="application-create"),
    re_path(r"^application/(?P<application_id>\d+)/?$", detail_application, name="application-detail"),
    re_path(r"^application/(?P<application_id>\d+)/update/?$", update_application, name="application-update"),
    re_path(r"^application/(?P<application_id>\d+)/delete/?$", delete_application, name="application-delete"),
]
