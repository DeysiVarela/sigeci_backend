from django.urls import re_path
from .views import (
    list_events,
    create_event,
    detail_event,
    update_event,
    delete_event,
    list_schedules,
    create_schedule,
    detail_schedule,
    update_schedule,
    delete_schedule,
    reorder_event_topics,
    reorder_topic_articles,
)

urlpatterns = [
    # Eventos
    re_path(r"^event/?$", list_events, name="event-list"),
    re_path(r"^event/create/?$", create_event, name="event-create"),
    re_path(r"^event/(?P<event_id>\d+)/?$", detail_event, name="event-detail"),
    re_path(r"^event/(?P<event_id>\d+)/update/?$", update_event, name="event-update"),
    re_path(r"^event/(?P<event_id>\d+)/delete/?$", delete_event, name="event-delete"),

    # Schedule por evento + ordenamiento de topics y artículos
    re_path(r"^event/(?P<event_id>\d+)/schedule/?$", list_schedules, name="event-schedule-list"),
    re_path(r"^event/(?P<event_id>\d+)/schedule/reorder-topics/?$", reorder_event_topics, name="event-schedule-reorder-topics"),
    re_path(r"^event/(?P<event_id>\d+)/topic/(?P<topic_id>\d+)/reorder-articles/?$", reorder_topic_articles, name="event-topic-reorder-articles"),

    # Schedule general (CRUD)
    re_path(r"^schedule/?$", list_schedules, name="schedule-list"),
    re_path(r"^schedule/create/?$", create_schedule, name="schedule-create"),
    re_path(r"^schedule/(?P<schedule_id>\d+)/?$", detail_schedule, name="schedule-detail"),
    re_path(r"^schedule/(?P<schedule_id>\d+)/update/?$", update_schedule, name="schedule-update"),
    re_path(r"^schedule/(?P<schedule_id>\d+)/delete/?$", delete_schedule, name="schedule-delete"),
]