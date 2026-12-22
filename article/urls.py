from django.urls import re_path
from .views import (
    article_collection_dispatch,
    article_detail_dispatch,
    list_topics,
    create_topic,
    detail_topic,
    update_topic,
    delete_topic,
    create_article,
    update_article,
    deactivate_article,
    list_article_attachments,
    create_article_attachment,
    delete_article_attachment,
    assign_article_reviewers,
    update_article_reviewers,
    submit_article_review,
)

urlpatterns = [
    re_path(r"^topic/?$", list_topics, name="topic-list"),
    re_path(r"^topic/create/?$", create_topic, name="topic-create"),
    re_path(r"^topic/(?P<topic_id>\d+)/?$", detail_topic, name="topic-detail"),
    re_path(r"^topic/(?P<topic_id>\d+)/update/?$", update_topic, name="topic-update"),
    re_path(r"^topic/(?P<topic_id>\d+)/delete/?$", delete_topic, name="topic-delete"),

    re_path(r"^article/?$", article_collection_dispatch, name="article-list"),
    re_path(r"^article/create/?$", create_article, name="article-create"),
    re_path(r"^article/(?P<article_id>\d+)/?$", article_detail_dispatch, name="article-detail"),
    re_path(r"^article/(?P<article_id>\d+)/update/?$", update_article, name="article-update"),
    re_path(r"^article/(?P<article_id>\d+)/inactive/?$", deactivate_article, name="article-inactive"),
    re_path(r"^article/(?P<article_id>\d+)/attachments/?$", list_article_attachments, name="article-attachments-list"),
    re_path(r"^article/(?P<article_id>\d+)/attachments/create/?$", create_article_attachment, name="article-attachments-create"),
    re_path(r"^article/(?P<article_id>\d+)/attachments/(?P<attached_id>\d+)/delete/?$", delete_article_attachment, name="article-attachments-delete"),
    re_path(
        r"^article/(?P<article_id>\d+)/reviewers/assign/?$",
        assign_article_reviewers,
        name="article-reviewers-assign",
    ),
    re_path(
        r"^article/(?P<article_id>\d+)/reviewers/update/?$",
        update_article_reviewers,
        name="article-reviewers-update",
    ),
    re_path(
        r"^article/reviewer/(?P<reviewer_id>\d+)/review/?$",
        submit_article_review,
        name="article-review-submit",
    ),
]