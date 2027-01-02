import json

from django.test import RequestFactory, TestCase

from silk.middleware import silky_reverse
from silk.model_factory import RequestModelFactory


class TestQueryParams(TestCase):
    def test_repeated_query_params(self):
        for method in ('get', 'post'):
            with self.subTest(method=method):
                request = getattr(RequestFactory(), method)('/search/?tag=red&tag=blue&page=2')
                recorded = RequestModelFactory(request).construct_request_model()
                response = self.client.get(silky_reverse('request_detail', kwargs={'request_id': recorded.id}))
                params = {'tag': ['red', 'blue'], 'page': '2'}
                self.assertEqual(json.loads(recorded.query_params), params)
                self.assertIn('?tag=red&tag=blue&page=2', response.context['curl'])
                if method == 'get':
                    self.assertIn("'tag': ['red', 'blue']", response.context['client'])
                else:
                    self.assertIn('?tag=red&tag=blue&page=2', response.context['client'])
