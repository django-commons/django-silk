from datetime import timedelta
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from silk.middleware import silky_reverse
from silk.views.summary import SummaryView

from .factories import RequestMinFactory, ResponseFactory, SQLQueryFactory
from .test_lib.assertion import dict_contains


def add_request(view_name, time_taken, query_times=(), **kwargs):
    request = RequestMinFactory(view_name=view_name, time_taken=time_taken, **kwargs)
    for query_time in query_times:
        SQLQueryFactory(request=request, time_taken=query_time)
    return request


class TestSummaryView(TestCase):
    def get_context(self):
        response = self.client.get(silky_reverse('summary'))
        self.assertEqual(response.status_code, 200)
        return response.context

    def assertRequests(self, requests, expected):
        # The id of an unsaved request is a UUID, and that of a loaded one is a string
        self.assertEqual([r.pk for r in requests], [str(r.pk) for r in expected])

    def test_no_requests(self):
        context = self.get_context()
        self.assertEqual(context['num_requests'], 0)
        for average in ('avg_overall_time', 'avg_num_queries', 'avg_time_spent_on_queries'):
            self.assertIsNone(context[average])
        for requests in ('longest_queries_by_view', 'most_time_spent_in_db', 'most_queries'):
            self.assertEqual(context[requests], [])

    def test_averages(self):
        add_request('a', 100, [10, 20])
        add_request('a', 200, [30])
        add_request('b', 600)  # counts as 0 queries, but not in the average query time
        add_request(None, None, [None])  # a request and a query that did not finish
        context = self.get_context()
        self.assertEqual(context['num_requests'], 4)
        self.assertEqual(context['avg_overall_time'], 300)
        self.assertEqual(context['avg_num_queries'], 1)
        self.assertEqual(context['avg_time_spent_on_queries'], 30)

    def test_longest_request_of_each_view(self):
        requests = [add_request(f'view{i}', 100 * i) for i in range(1, 7)]
        add_request('view6', 1)
        add_request('unfinished', None)
        # The five slowest views, each with its slowest request
        self.assertRequests(self.get_context()['longest_queries_by_view'], requests[:0:-1])

    def test_database_figures_rank_views_by_their_total(self):
        for _ in range(3):
            add_request('busy', 1, [10, 10])
        busiest = add_request('busy', 1, [10, 10, 20])
        others = [add_request(f'view{i}', 1, [10 + i] * (3 + i)) for i in range(1, 6)]
        add_request('no queries', 1)
        # view1 has more in one request than any request of the busy view, but the lowest total
        expected = [*others[:0:-1], busiest]
        context = self.get_context()
        self.assertRequests(context['most_time_spent_in_db'], expected)
        self.assertRequests(context['most_queries'], expected)

    def test_requests_without_a_view_name(self):
        request = add_request(None, 5, [3])
        context = self.get_context()
        for requests in ('longest_queries_by_view', 'most_time_spent_in_db', 'most_queries'):
            self.assertRequests(context[requests], [request])

    def test_request_deleted_while_the_page_loads(self):
        kept = add_request('kept', 100, [10])
        deleted = add_request('deleted', 200, [20, 30])
        load_requests = SummaryView._load_requests

        def delete_and_load(view, *row_lists):
            deleted.delete()
            return load_requests(view, *row_lists)

        with patch.object(SummaryView, '_load_requests', delete_and_load):
            context = self.get_context()
        for requests in ('longest_queries_by_view', 'most_time_spent_in_db', 'most_queries'):
            self.assertRequests(context[requests], [kept])

    def test_filters_apply_to_every_figure(self):
        recent = add_request('a', 100, [10])
        add_request('a', 900, [80, 90], start_time=timezone.now() - timedelta(hours=2))
        context = self.client.post(silky_reverse('summary'), {
            'filter-seconds-value': 3600,
            'filter-seconds-typ': 'SecondsFilter',
        }).context
        self.assertEqual(context['num_requests'], 1)
        self.assertEqual(context['avg_overall_time'], 100)
        self.assertEqual(context['avg_num_queries'], 1)
        self.assertEqual(context['avg_time_spent_on_queries'], 10)
        for requests in ('longest_queries_by_view', 'most_time_spent_in_db', 'most_queries'):
            self.assertRequests(context[requests], [recent])

    def test_query_count_does_not_grow_with_views(self):
        def page_queries(view_name):
            SQLQueryFactory(request=ResponseFactory(request__view_name=view_name).request, time_taken=1.5)
            with CaptureQueriesContext(connection) as queries:
                self.get_context()
            return len(queries)

        one_view = page_queries('view0')
        for i in range(1, 5):
            self.assertEqual(page_queries(f'view{i}'), one_view)

    def test_view_without_session_and_auth_middlewares(self):
        """
        Filters are not present because there is no `session` to store them.
        """
        with self.modify_settings(MIDDLEWARE={
            'remove': [
                'django.contrib.sessions.middleware.SessionMiddleware',
                'django.contrib.auth.middleware.AuthenticationMiddleware',
                'django.contrib.messages.middleware.MessageMiddleware',
            ],
        }):
            # test filters on POST
            seconds = 3600
            response = self.client.post(silky_reverse('summary'), {
                'filter-seconds-value': seconds,
                'filter-seconds-typ': 'SecondsFilter',
            })
            context = response.context
            self.assertTrue(dict_contains({
                'filters': {
                    'seconds': {'typ': 'SecondsFilter', 'value': seconds, 'str': f'>{seconds} seconds ago'}
                }
            }, context))
