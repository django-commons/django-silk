from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from silk.config import SilkyConfig
from silk.middleware import silky_reverse
from silk.models import Request, SQLQuery


class TestViewSQL(TestCase):
    def test_request_sql_loads_only_the_requested_page(self):
        start = timezone.now()
        request = Request.objects.create(path='/example', method='GET', start_time=start)
        SQLQuery.objects.bulk_create([
            SQLQuery(
                request=request,
                query='SELECT %s' % i,
                start_time=start + timedelta(seconds=i),
            )
            for i in range(12)
        ])
        url = silky_reverse('request_sql', kwargs={'request_id': request.pk})
        original_from_db = SQLQuery.from_db.__func__
        loaded_queries = []

        def count_from_db(cls, *args, **kwargs):
            query = original_from_db(cls, *args, **kwargs)
            loaded_queries.append(query.pk)
            return query

        with (
            patch.object(SilkyConfig(), 'SILKY_AUTHENTICATION', False),
            patch.object(SilkyConfig(), 'SILKY_AUTHORISATION', False),
            patch.object(SQLQuery, 'from_db', classmethod(count_from_db)),
        ):
            response = self.client.get(url, {'per_page': 5, 'page': 2})

        self.assertEqual(response.status_code, 200)
        page = response.context['items']
        self.assertEqual(page.paginator.count, 12)
        self.assertEqual(page.number, 2)
        self.assertEqual([q.query for q in page], ['SELECT %s' % i for i in range(6, 1, -1)])
        self.assertEqual(
            [q.start_time_relative for q in page],
            [timedelta(seconds=i) for i in range(6, 1, -1)],
        )
        self.assertEqual(loaded_queries, [q.pk for q in page])

    def test_request_sql_paginates_tied_start_times_by_primary_key(self):
        start = timezone.now()
        request = Request.objects.create(path='/example', method='GET', start_time=start)
        queries = SQLQuery.objects.bulk_create([
            SQLQuery(request=request, query='SELECT %s' % i, start_time=start)
            for i in range(12)
        ])
        url = silky_reverse('request_sql', kwargs={'request_id': request.pk})
        actual = []
        expected = sorted([query.pk for query in queries], reverse=True)

        with (
            patch.object(SilkyConfig(), 'SILKY_AUTHENTICATION', False),
            patch.object(SilkyConfig(), 'SILKY_AUTHORISATION', False),
        ):
            for number in (1, 2, 3):
                response = self.client.get(url, {'per_page': 5, 'page': number})
                self.assertEqual(response.status_code, 200)
                page = response.context['items']
                self.assertEqual(page.paginator.object_list.query.order_by, ('-start_time', '-pk'))
                actual.extend(query.pk for query in page)

        self.assertEqual(actual, expected)
