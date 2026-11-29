from django.urls import re_path
from .views import (
    article_collection_dispatch,
    article_detail_dispatch,
)

urlpatterns = [
    re_path(r"^article/?$", article_collection_dispatch, name="article-list"),
    re_path(r"^article/(?P<article_id>\d+)/?$", article_detail_dispatch, name="article-detail"),
]
