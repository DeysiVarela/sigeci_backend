import json
from contextlib import nullcontext
from datetime import date, time
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test import RequestFactory, SimpleTestCase, TransactionTestCase

from article.models import Topic
from .models import Event, Schedule
from .views import (
    _build_initial_schedule_rows,
    _event_date_range_error,
    _shift_schedule_dates,
    create_event,
)


class EventScheduleGenerationTests(SimpleTestCase):
    def setUp(self):
        self.request_factory = RequestFactory()

    def test_builds_one_topic_header_per_day_including_weekends(self):
        topics = [
            SimpleNamespace(topic_id=2),
            SimpleNamespace(topic_id=5),
        ]

        rows = _build_initial_schedule_rows(
            event_id=17,
            start_date=date(2026, 12, 18),
            end_date=date(2026, 12, 20),
            topics=topics,
        )

        self.assertEqual(len(rows), 6)
        self.assertEqual(
            [row.schedule_date for row in rows],
            [
                date(2026, 12, 18), date(2026, 12, 18),
                date(2026, 12, 19), date(2026, 12, 19),
                date(2026, 12, 20), date(2026, 12, 20),
            ],
        )
        self.assertEqual(
            [row.schedule_hour for row in rows[:2]],
            [time(8, 0), time(8, 30)],
        )
        self.assertTrue(all(row.application_id is None for row in rows))

    def test_start_must_be_weekday_but_end_may_include_weekend(self):
        self.assertIsNone(
            _event_date_range_error(date(2026, 12, 18), date(2026, 12, 20))
        )
        self.assertIsNotNone(
            _event_date_range_error(date(2026, 12, 19), date(2026, 12, 20))
        )

    def test_end_date_cannot_precede_start_date(self):
        self.assertIsNotNone(
            _event_date_range_error(date(2026, 12, 18), date(2026, 12, 17))
        )

    def test_schedule_dates_shift_with_event_start(self):
        schedules = [
            SimpleNamespace(schedule_date=date(2026, 12, 18)),
            SimpleNamespace(schedule_date=date(2026, 12, 19)),
        ]

        shifted = _shift_schedule_dates(
            schedules,
            start_date_shift=1,
            start_date=date(2026, 12, 19),
            end_date=date(2026, 12, 21),
        )

        self.assertEqual(
            [schedule_date for _, schedule_date in shifted],
            [date(2026, 12, 19), date(2026, 12, 20)],
        )

    def test_schedule_range_change_is_rejected_if_it_would_exclude_slots(self):
        schedules = [SimpleNamespace(schedule_date=date(2026, 12, 20))]

        shifted = _shift_schedule_dates(
            schedules,
            start_date_shift=0,
            start_date=date(2026, 12, 18),
            end_date=date(2026, 12, 19),
        )

        self.assertIsNone(shifted)

    @patch("event.views.transaction.atomic", return_value=nullcontext())
    @patch("event.views.Schedule.objects.bulk_create")
    @patch("event.views.Event.objects.create")
    @patch("event.views.Topic.objects.filter")
    def test_create_event_persists_initial_schedules_for_each_date_and_topic(
        self,
        topic_filter,
        event_create,
        schedule_bulk_create,
        atomic,
    ):
        topics = [
            SimpleNamespace(topic_id=2),
            SimpleNamespace(topic_id=5),
        ]
        topic_filter.return_value.order_by.return_value = topics
        event_create.return_value = SimpleNamespace(
            event_id=17,
            to_dict=lambda: {"event_id": 17},
        )
        request = self.request_factory.post(
            "/api/v1/event/create",
            data=json.dumps({
                "event_name": "SIGECI Summit",
                "event_date": "2026-12-18",
                "event_end_date": "2026-12-20",
            }),
            content_type="application/json",
        )
        request.user = {"user_id": 27}

        response = create_event.__wrapped__(request)

        self.assertEqual(response.status_code, 201)
        event_create.assert_called_once()
        created_event = event_create.call_args.kwargs
        self.assertEqual(created_event["event_name"], "SIGECI Summit")
        self.assertEqual(created_event["event_date"].date(), date(2026, 12, 18))
        self.assertEqual(created_event["event_end_date"], date(2026, 12, 20))
        self.assertEqual(created_event["event_created_by_id"], 27)
        rows = schedule_bulk_create.call_args[0][0]
        self.assertEqual(len(rows), 6)
        self.assertEqual(
            {row.schedule_date for row in rows},
            {date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 20)},
        )
        atomic.assert_called_once()

    @patch("event.views.Event.objects.create")
    @patch("event.views.Topic.objects.filter")
    def test_create_event_rejects_weekend_start_before_writing(
        self,
        topic_filter,
        event_create,
    ):
        request = self.request_factory.post(
            "/api/v1/event/create",
            data=json.dumps({
                "event_name": "SIGECI Summit",
                "event_date": "2026-12-19",
                "event_end_date": "2026-12-20",
            }),
            content_type="application/json",
        )
        request.user = {"user_id": 27}

        response = create_event.__wrapped__(request)

        self.assertEqual(response.status_code, 400)
        topic_filter.assert_not_called()
        event_create.assert_not_called()


class EventApiTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._created_event_tables = []
        tables = set(connection.introspection.table_names())

        with connection.schema_editor() as schema_editor:
            for model in (Event, Schedule):
                if model._meta.db_table not in tables:
                    schema_editor.create_model(model)
                    cls._created_event_tables.append(model)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as schema_editor:
            for model in reversed(cls._created_event_tables):
                schema_editor.delete_model(model)
        super().tearDownClass()

    def _fixture_teardown(self):
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM schedule")
            cursor.execute("DELETE FROM event")
        super()._fixture_teardown()

    def setUp(self):
        self.auth_patches = (
            patch(
                "util.auth_service.decode_token",
                return_value={"user_id": None, "user_seed_token": "test-seed"},
            ),
            patch("util.auth_service.validate_seed_token", return_value=True),
            patch("util.auth_service.check_permission", return_value=True),
        )
        for auth_patch in self.auth_patches:
            auth_patch.start()
            self.addCleanup(auth_patch.stop)

        self.client.defaults["HTTP_AUTHORIZATION"] = "Bearer test-token"
        self.client.defaults["HTTP_PROFILE"] = "1"
        self.active_topics = [
            Topic.objects.create(topic_subject="Tema de prueba A"),
            Topic.objects.create(topic_subject="Tema de prueba B"),
        ]
        self.inactive_topic = Topic.objects.create(
            topic_subject="Tema inactivo", topic_active=False
        )
        self.deleted_topic = Topic.objects.create(
            topic_subject="Tema eliminado", topic_delete=True
        )

    def create_event(self, start_date="2026-12-18", end_date="2026-12-18"):
        response = self.client.post(
            "/api/v1/event/create",
            data=json.dumps({
                "event_name": "Evento de pruebas API",
                "event_date": f"{start_date}T08:00:00-05:00",
                "event_end_date": end_date,
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["data"]["event_id"]

    def test_create_generates_inclusive_daily_slots_for_active_topics(self):
        response = self.client.post(
            "/api/v1/event/create",
            data=json.dumps({
                "event_name": "Evento de rango inclusivo",
                "event_date": "2026-12-18T08:00:00-05:00",
                "event_end_date": "2026-12-20",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201, response.content)
        event_id = response.json()["data"]["event_id"]
        rows = list(
            Schedule.objects.filter(event_id=event_id)
            .order_by("schedule_date", "schedule_hour")
            .values_list("schedule_date", "topic_id", "schedule_hour")
        )

        self.assertEqual(len(rows), 6)
        for day in (date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 20)):
            day_rows = [row for row in rows if row[0] == day]
            self.assertEqual(
                [(row[1], row[2]) for row in day_rows],
                [
                    (self.active_topics[0].topic_id, time(8, 0)),
                    (self.active_topics[1].topic_id, time(8, 30)),
                ],
            )
        self.assertNotIn(self.inactive_topic.topic_id, [row[1] for row in rows])
        self.assertNotIn(self.deleted_topic.topic_id, [row[1] for row in rows])

    def test_update_extends_range_and_rejects_shrink_that_excludes_slots(self):
        event_id = self.create_event()

        response = self.client.put(
            f"/api/v1/event/{event_id}/update",
            data=json.dumps({"event_end_date": "2026-12-20"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Schedule.objects.filter(event_id=event_id).count(), 6)
        self.assertEqual(
            set(
                Schedule.objects.filter(event_id=event_id)
                .values_list("schedule_date", flat=True)
            ),
            {date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 20)},
        )

        response = self.client.put(
            f"/api/v1/event/{event_id}/update",
            data=json.dumps({"event_end_date": "2026-12-18"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(Schedule.objects.filter(event_id=event_id).count(), 6)

    def test_schedule_api_creates_filters_and_reorders_by_date(self):
        event_id = self.create_event(
            start_date="2026-12-18",
            end_date="2026-12-19",
        )
        saturday = "2026-12-19"

        create_response = self.client.post(
            "/api/v1/schedule/create",
            data=json.dumps({
                "event_id": event_id,
                "topic_id": self.active_topics[0].topic_id,
                "schedule_date": saturday,
                "schedule_hour": "09:00",
            }),
            content_type="application/json",
        )
        self.assertEqual(create_response.status_code, 201, create_response.content)
        created_schedule_id = create_response.json()["data"]["schedule_id"]
        self.assertEqual(
            Schedule.objects.get(schedule_id=created_schedule_id).schedule_date,
            date(2026, 12, 19),
        )

        inactive_response = self.client.post(
            "/api/v1/schedule/create",
            data=json.dumps({
                "event_id": event_id,
                "topic_id": self.inactive_topic.topic_id,
                "schedule_date": saturday,
                "schedule_hour": "09:30",
            }),
            content_type="application/json",
        )
        self.assertEqual(inactive_response.status_code, 404)

        with patch("event.views._build_topics_summary", return_value=[]):
            filtered_response = self.client.get(
                f"/api/v1/event/{event_id}/schedule",
                {"schedule_date": saturday},
            )
        self.assertEqual(filtered_response.status_code, 200)
        filtered_rows = filtered_response.json()["data"]
        self.assertEqual(len(filtered_rows), 3)
        self.assertEqual(
            {row["schedule_date"] for row in filtered_rows},
            {saturday},
        )

        with patch("event.views._build_topics_summary", return_value=[]):
            reorder_response = self.client.put(
                f"/api/v1/event/{event_id}/schedule/reorder-topics",
                data=json.dumps({
                    "schedule_date": "2026-12-18",
                    "topic_ids": [
                        self.active_topics[1].topic_id,
                        self.active_topics[0].topic_id,
                    ],
                    "start_hour": "10:00",
                    "slot_minutes": 30,
                }),
                content_type="application/json",
            )

        self.assertEqual(reorder_response.status_code, 200, reorder_response.content)
        reordered = reorder_response.json()["data"]["schedules"]
        self.assertEqual(
            [(row["topic_id"], row["schedule_hour_short"]) for row in reordered],
            [
                (self.active_topics[1].topic_id, "10:00"),
                (self.active_topics[0].topic_id, "10:30"),
            ],
        )

    def test_create_api_rejects_weekend_start_and_end_before_start(self):
        invalid_ranges = (
            ("2026-12-19T08:00:00-05:00", "2026-12-20"),
            ("2026-12-18T08:00:00-05:00", "2026-12-17"),
        )

        for event_date, event_end_date in invalid_ranges:
            response = self.client.post(
                "/api/v1/event/create",
                data=json.dumps({
                    "event_name": "Rango inválido",
                    "event_date": event_date,
                    "event_end_date": event_end_date,
                }),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 400, response.content)

        self.assertFalse(Event.objects.exists())
        self.assertFalse(Schedule.objects.exists())

    def test_create_api_rolls_back_event_when_schedule_creation_fails(self):
        with patch(
            "event.views.Schedule.objects.bulk_create",
            side_effect=RuntimeError("schedule insert failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "schedule insert failed"):
                self.client.post(
                    "/api/v1/event/create",
                    data=json.dumps({
                        "event_name": "Evento transaccional",
                        "event_date": "2026-12-18T08:00:00-05:00",
                        "event_end_date": "2026-12-19",
                    }),
                    content_type="application/json",
                )

        self.assertFalse(
            Event.objects.filter(event_name="Evento transaccional").exists()
        )
        self.assertFalse(Schedule.objects.exists())

    def test_update_event_shifts_existing_schedules_with_start_date(self):
        event_id = self.create_event(
            start_date="2026-12-18",
            end_date="2026-12-20",
        )

        response = self.client.put(
            f"/api/v1/event/{event_id}/update",
            data=json.dumps({
                "event_date": "2026-12-21T08:00:00-05:00",
                "event_end_date": "2026-12-23",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        rows = list(
            Schedule.objects.filter(event_id=event_id)
            .order_by("schedule_date", "schedule_hour")
            .values_list("schedule_date", "topic_id", "schedule_hour")
        )
        self.assertEqual(len(rows), 6)
        self.assertEqual(
            {row[0] for row in rows},
            {date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)},
        )
        for schedule_date in (date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)):
            day_rows = [row for row in rows if row[0] == schedule_date]
            self.assertEqual(
                [(row[1], row[2]) for row in day_rows],
                [
                    (self.active_topics[0].topic_id, time(8, 0)),
                    (self.active_topics[1].topic_id, time(8, 30)),
                ],
            )

    def test_update_schedule_date_must_remain_inside_event_range(self):
        event_id = self.create_event(
            start_date="2026-12-18",
            end_date="2026-12-19",
        )
        schedule = Schedule.objects.filter(event_id=event_id).order_by("schedule_hour").first()

        valid_response = self.client.put(
            f"/api/v1/schedule/{schedule.schedule_id}/update",
            data=json.dumps({
                "schedule_date": "2026-12-19",
                "schedule_hour": "09:00",
            }),
            content_type="application/json",
        )

        self.assertEqual(valid_response.status_code, 200, valid_response.content)
        schedule.refresh_from_db()
        self.assertEqual(schedule.schedule_date, date(2026, 12, 19))
        self.assertEqual(schedule.schedule_hour, time(9, 0))

        invalid_response = self.client.put(
            f"/api/v1/schedule/{schedule.schedule_id}/update",
            data=json.dumps({
                "schedule_date": "2026-12-20",
                "schedule_hour": "09:30",
            }),
            content_type="application/json",
        )

        self.assertEqual(invalid_response.status_code, 400, invalid_response.content)
        schedule.refresh_from_db()
        self.assertEqual(schedule.schedule_date, date(2026, 12, 19))
        self.assertEqual(schedule.schedule_hour, time(9, 0))

    def test_reorder_apis_require_schedule_date_within_event_range(self):
        event_id = self.create_event()

        reorder_topics_path = f"/api/v1/event/{event_id}/schedule/reorder-topics"
        reorder_articles_path = (
            f"/api/v1/event/{event_id}/topic/"
            f"{self.active_topics[0].topic_id}/reorder-articles"
        )
        invalid_requests = (
            (reorder_topics_path, {"topic_ids": [topic.topic_id for topic in self.active_topics]}),
            (reorder_topics_path, {
                "schedule_date": "2026-12-19",
                "topic_ids": [topic.topic_id for topic in self.active_topics],
            }),
            (reorder_articles_path, {"article_ids": [1]}),
            (reorder_articles_path, {
                "schedule_date": "2026-12-19",
                "article_ids": [1],
            }),
        )

        for path, payload in invalid_requests:
            response = self.client.put(
                path,
                data=json.dumps(payload),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 400, response.content)
