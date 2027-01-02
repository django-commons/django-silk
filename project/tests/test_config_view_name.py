from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.http import HttpResponse
from django.test import RequestFactory, TestCase

from silk.collector import DataCollector
from silk.config import SilkyConfig
from silk.errors import SilkNotConfigured
from silk.middleware import SilkyMiddleware, silky_reverse
from silk.models import Profile, Request
from silk.profiling.profiler import silk_profile


class TestViewNameFunc(TestCase):
    def setUp(self):
        settings = patch.multiple(
            SilkyConfig(),
            SILKY_AUTHENTICATION=False,
            SILKY_AUTHORISATION=False,
            SILKY_PYTHON_PROFILER_BINARY=False,
            SILKY_INTERCEPT_STATUS_CODES=None,
            SILKY_VIEW_NAME_FUNC=lambda request: request.operation,
        )
        settings.start()
        self.addCleanup(settings.stop)

    def record(self, operation, path='/example_app/'):
        def view(request):
            request.operation = operation
            return HttpResponse('ok')

        response = SilkyMiddleware(view)(RequestFactory().post(path))
        self.assertEqual(response.content, b'ok')
        return Request.objects.get(pk=DataCollector().request.pk)

    def test_operations_on_one_path(self):
        first = self.record('Books')
        self.record('Authors')
        self.record('Books')
        self.assertEqual(first.path, '/example_app/')
        self.assertEqual(first.view_name, 'Books')
        detail = self.client.get(silky_reverse('request_detail', args=[first.pk]))
        self.assertIn('http://testserver/example_app/', detail.context['curl'])
        self.assertIn('/example_app/', detail.context['client'])

        summary = self.client.get(silky_reverse('summary'))
        longest = summary.context['longest_queries_by_view']
        self.assertCountEqual([r.view_name for r in longest], ['Books', 'Authors'])

        filtered = self.client.post(silky_reverse('requests'), {
            'filter-viewname-typ': 'ViewNameFilter',
            'filter-viewname-value': 'Books',
        })
        self.assertEqual([r.view_name for r in filtered.context['results']], ['Books', 'Books'])

    def test_cards_and_rows_show_escaped_names(self):
        self.record('Books & Authors')
        for style in ('card', 'row'):
            with self.subTest(style=style):
                response = self.client.get(silky_reverse('requests'), {'view_style': style})
                self.assertContains(response, '<strong class="request-view-name">Books &amp; Authors</strong>', html=True)

    def test_fallback_to_resolved_name(self):
        for value in (None, '', '   ', 42, 'bad\x00name', '\ud800'):
            with self.subTest(value=value):
                self.assertEqual(self.record(value).view_name, 'example_app:index')

    def test_unresolved_path(self):
        self.assertIsNone(self.record(None, '/missing/').view_name)

    def test_long_name_uses_existing_limit(self):
        self.assertEqual(len(self.record('a' * 200).view_name), 190)

    def test_skips_discarded_responses(self):
        config = SilkyConfig()
        config.SILKY_INTERCEPT_STATUS_CODES = {500}
        config.SILKY_VIEW_NAME_FUNC = Mock()
        SilkyMiddleware(lambda request: HttpResponse())(RequestFactory().get('/example_app/'))
        config.SILKY_VIEW_NAME_FUNC.assert_not_called()

    def test_skips_callback_if_the_collector_was_cleared(self):
        def view(request):
            DataCollector().clear()
            return HttpResponse('ok')

        callback = Mock()
        SilkyConfig().SILKY_VIEW_NAME_FUNC = callback
        response = SilkyMiddleware(view)(RequestFactory().get('/example_app/'))
        self.assertEqual(response.content, b'ok')
        callback.assert_not_called()

    def test_invalid_setting(self):
        SilkyConfig().SILKY_VIEW_NAME_FUNC = 'invalid'
        with self.assertRaises(SilkNotConfigured):
            SilkyMiddleware(lambda request: HttpResponse())

    def test_callback_failure_keeps_the_response_and_default_name(self):
        @silk_profile()
        def view_name(request):
            raise ValueError

        SilkyConfig().SILKY_VIEW_NAME_FUNC = view_name
        with self.assertLogs('silk.middleware', level='WARNING') as logs:
            self.assertEqual(self.record('Books').view_name, 'example_app:index')
        self.assertIn('ValueError', logs.output[0])
        self.assertFalse(Profile.objects.exists())

    def test_only_view_queries_and_profiles_are_recorded(self):
        @silk_profile()
        def view(request):
            User.objects.filter(username='in_view').exists()
            return HttpResponse('ok')

        @silk_profile()
        def view_name(request):
            User.objects.filter(username='in_callback').exists()
            return 'Books'

        SilkyConfig().SILKY_VIEW_NAME_FUNC = view_name
        SilkyMiddleware(view)(RequestFactory().get('/example_app/'))
        recorded = Request.objects.get(pk=DataCollector().request.pk)
        self.assertEqual(recorded.view_name, 'Books')
        self.assertIn('in_view', recorded.queries.get().query)
        self.assertEqual(list(Profile.objects.values_list('name', 'request_id')), [('view', recorded.pk)])

    def test_no_callback_keeps_path_only(self):
        SilkyConfig().SILKY_VIEW_NAME_FUNC = None
        self.assertEqual(self.record('Books').view_name, 'example_app:index')
        response = self.client.get(silky_reverse('requests'))
        self.assertNotContains(response, 'class="request-view-name"')
        self.assertContains(response, '/example_app/')
