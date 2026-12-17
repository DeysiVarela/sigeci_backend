from django.db import models

from article.models import Article
from event.models import Event


class Application(models.Model):
    """Postulación de un artículo a un evento. La tabla se crea con deploy/schema.sql (no con migraciones)."""

    application_id = models.AutoField(primary_key=True)
    article = models.ForeignKey(
        Article,
        on_delete=models.DO_NOTHING,
        db_column="article_id",
        related_name="+",
    )
    event = models.ForeignKey(
        Event,
        on_delete=models.DO_NOTHING,
        db_column="event_id",
        related_name="+",
    )
    application_status = models.CharField(max_length=50, default="PENDING")
    application_active = models.BooleanField(default=True)
    application_delete = models.BooleanField(default=False)

    # Campos de auditoría
    application_created_by = models.ForeignKey(
        "users.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="application_created_by",
        related_name="+",
    )
    application_created_at = models.DateTimeField(auto_now_add=True)
    application_updated_by = models.ForeignKey(
        "users.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="application_updated_by",
        related_name="+",
    )
    application_updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "application"
        managed = False
        ordering = ["-application_id"]

    def __str__(self):
        return f"{self.application_id}: article {self.article_id} -> event {self.event_id}"

    def to_dict(self):
        return {
            "application_id": self.application_id,
            "article_id": self.article_id,
            "event_id": self.event_id,
            "application_status": self.application_status,
            "application_active": self.application_active,
            "application_created_by": self.application_created_by_id,
            "application_created_at": self.application_created_at.isoformat() if self.application_created_at else None,
        }
