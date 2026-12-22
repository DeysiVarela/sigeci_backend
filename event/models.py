from django.db import models
from article.models import Topic


class Event(models.Model):
    event_id = models.AutoField(primary_key=True)
    event_name = models.CharField(max_length=200)
    event_description = models.TextField(blank=True, null=True)
    event_address = models.CharField(max_length=255, blank=True, null=True)
    event_date = models.DateTimeField()
    event_end_date = models.DateField()
    event_application_date = models.DateField(null=True, blank=True)
    event_review_end_date = models.DateField(null=True, blank=True)
    event_fix_application_date = models.DateField(null=True, blank=True)
    event_fix_review_end_date = models.DateField(null=True, blank=True)
    event_post_date = models.DateField(null=True, blank=True)
    event_review_post_date = models.DateField(null=True, blank=True)
    event_post_schedule = models.DateField(null=True, blank=True)

    event_created_by = models.ForeignKey(
        "users.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="event_created_by",
        related_name="+",
    )
    event_created_at = models.DateTimeField(auto_now_add=True)
    event_updated_by = models.ForeignKey(
        "users.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="event_updated_by",
        related_name="+",
    )
    event_updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "event"
        managed = False
        ordering = ["event_date", "event_id"]

    def __str__(self):
        return f"{self.event_id}: {self.event_name}"

    def to_dict(self):
        created_by_name = None
        if self.event_created_by_id and self.event_created_by:
            full_name = f"{self.event_created_by.user_name} {self.event_created_by.user_lastname}".strip()
            created_by_name = full_name or self.event_created_by.user_email

        return {
            "event_id": self.event_id,
            "event_name": self.event_name,
            "event_description": self.event_description,
            "event_address": self.event_address,
            "event_date": self.event_date.isoformat() if self.event_date else None,
            "event_end_date": self.event_end_date.isoformat() if self.event_end_date else None,
            "event_application_date": self.event_application_date.isoformat() if self.event_application_date else None,
            "event_review_end_date": self.event_review_end_date.isoformat() if self.event_review_end_date else None,
            "event_fix_application_date": self.event_fix_application_date.isoformat() if self.event_fix_application_date else None,
            "event_fix_review_end_date": self.event_fix_review_end_date.isoformat() if self.event_fix_review_end_date else None,
            "event_post_date": self.event_post_date.isoformat() if self.event_post_date else None,
            "event_review_post_date": self.event_review_post_date.isoformat() if self.event_review_post_date else None,
            "event_post_schedule": self.event_post_schedule.isoformat() if self.event_post_schedule else None,
            "event_created_by": self.event_created_by_id,
            "event_created_by_name": created_by_name,
            "event_created_at": self.event_created_at.isoformat() if self.event_created_at else None,
            "event_updated_by": self.event_updated_by_id,
            "event_updated_at": self.event_updated_at.isoformat() if self.event_updated_at else None,
        }


class Schedule(models.Model):
    schedule_id = models.AutoField(primary_key=True)
    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        db_column="event_id",
        related_name="schedules",
    )
    schedule_date = models.DateField()
    topic = models.ForeignKey(
        Topic,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="topic_id",
        related_name="schedules",
    )
    application_id = models.IntegerField(null=True, blank=True)
    schedule_hour = models.TimeField()

    class Meta:
        db_table = "schedule"
        managed = False
        ordering = ["schedule_date", "schedule_hour", "schedule_id"]

    def __str__(self):
        return f"Schedule {self.schedule_id} - Event {self.event_id} @ {self.schedule_hour}"

    def to_dict(self):
        return {
            "schedule_id": self.schedule_id,
            "event_id": self.event_id,
            "event_name": self.event.event_name if self.event_id and self.event else None,
            "schedule_date": self.schedule_date.isoformat() if self.schedule_date else None,
            "topic_id": self.topic_id,
            "topic_subject": self.topic.topic_subject if self.topic_id and self.topic else None,
            "topic_description": self.topic.topic_description if self.topic_id and self.topic else None,
            "application_id": self.application_id,
            "schedule_hour": self.schedule_hour.strftime("%H:%M:%S") if self.schedule_hour else None,
            "schedule_hour_short": self.schedule_hour.strftime("%H:%M") if self.schedule_hour else None,
        }