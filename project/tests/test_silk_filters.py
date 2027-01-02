from datetime import datetime, timezone

from django.template import Context, Template
from django.test import TestCase
from freezegun import freeze_time

from silk.templatetags.silk_filters import silk_date_time, sorted_filter


@freeze_time('2024-05-17 18:30:00')
class TestSilkDateTime(TestCase):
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


class TestSortedFilter(TestCase):
    def test_returns_sorted_list(self):
        self.assertEqual(sorted_filter([3, 1, 2]), [1, 2, 3])

    def test_in_template(self):
        template = Template('{% load silk_filters %}{{ value|sorted|join:"," }}')
        rendered = template.render(Context({'value': [3, 1, 2]}))
        self.assertEqual(rendered, '1,2,3')
