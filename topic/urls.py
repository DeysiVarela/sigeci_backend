from django.urls import re_path
from .views import (
    list_topics,
    get_topic,
    create_topic,
    update_topic,
    delete_topic,
)

urlpatterns = [
    re_path(r"^topic/?$", list_topics, name="topic-list"),
    re_path(r"^topic/create/?$", create_topic, name="topic-create"),
    re_path(r"^topic/(?P<topic_id>\d+)/?$", get_topic, name="topic-detail"),
    re_path(r"^topic/(?P<topic_id>\d+)/update/?$", update_topic, name="topic-update"),
    re_path(r"^topic/(?P<topic_id>\d+)/delete/?$", delete_topic, name="topic-delete"),
]