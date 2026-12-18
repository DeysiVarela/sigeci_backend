import json
from contextlib import nullcontext
from datetime import date, time
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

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
