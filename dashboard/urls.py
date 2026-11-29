from django.urls import re_path
from .views import get_metrics, get_reviewer_dashboard

urlpatterns = [
    re_path(r"^dashboard/?$", get_metrics, name="dashboard"),
    re_path(r"^dashboard/reviewer/?$", get_reviewer_dashboard, name="dashboard-reviewer"),
]