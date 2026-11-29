from django.urls import re_path
from .views import list_topics

urlpatterns = [
    re_path(r"^topic/?$", list_topics, name="topic-list"),
]
