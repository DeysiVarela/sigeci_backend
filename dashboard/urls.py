from django.urls import re_path
from .views import get_metrics, get_reviewer_dashboard
from .views import get_author_dashboard, get_admin_dashboard

urlpatterns = [
    re_path(r"^dashboard/?$", get_metrics, name="dashboard"),
    re_path(r"^dashboard/reviewer/?$", get_reviewer_dashboard, name="dashboard-reviewer"),
    re_path(r"^dashboard/author/?$", get_author_dashboard, name="dashboard-author"),
    re_path(r"^dashboard/admin/?$", get_admin_dashboard, name="dashboard-admin"),
]