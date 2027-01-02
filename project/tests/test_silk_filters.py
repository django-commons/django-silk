from datetime import datetime, timezone

from django.template import Context, Template
from django.test import TestCase
from django.utils import timezone as django_timezone
from freezegun import freeze_time

from silk.templatetags.silk_filters import silk_date_time


@freeze_time('2024-05-17 18:30:00')
class TestSilkDateTime(TestCase):
    def test_today_uses_the_day_of_the_displayed_time(self):
        template = Template('{% load silk_filters %}{{ dt|silk_date_time }}')
        with django_timezone.override('Asia/Tokyo'):
            today = datetime(2024, 5, 17, 18, tzinfo=timezone.utc)
            yesterday = datetime(2024, 5, 17, 14, tzinfo=timezone.utc)
            self.assertEqual(template.render(Context({'dt': today})), '03:00:00.000')
            self.assertEqual(template.render(Context({'dt': yesterday})), '2024.05.17 23:00:00.000')

    def test_today(self):
        dt = datetime(2024, 5, 17, 12, 0, 5, 123456, tzinfo=timezone.utc)
        self.assertEqual(silk_date_time(dt), '12:00:05.123')

    def test_today_keeps_leading_zeros_of_milliseconds(self):
        dt = datetime(2024, 5, 17, 12, 0, 5, 7000, tzinfo=timezone.utc)
        self.assertEqual(silk_date_time(dt), '12:00:05.007')

    def test_today_does_not_lose_the_second_near_its_end(self):
        dt = datetime(2024, 5, 17, 12, 0, 5, 999600, tzinfo=timezone.utc)
        self.assertEqual(silk_date_time(dt), '12:00:05.999')

    def test_earlier_day_shows_seconds(self):
        dt = datetime(2024, 5, 16, 12, 0, 5, 123456, tzinfo=timezone.utc)
        self.assertEqual(silk_date_time(dt), '2024.05.16 12:00:05.123')

    def test_earlier_day_does_not_lose_the_second_near_its_end(self):
        dt = datetime(2024, 5, 16, 23, 59, 59, 999999, tzinfo=timezone.utc)
        self.assertEqual(silk_date_time(dt), '2024.05.16 23:59:59.999')
