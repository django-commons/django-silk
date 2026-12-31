import base64
import json
from unittest.mock import Mock, patch

from django.test import TestCase

from silk.config import SilkyConfig
from silk.model_factory import RequestModelFactory, ResponseModelFactory
from silk.models import Request

CLEANSED = RequestModelFactory.CLEANSED_SUBSTITUTE
DEFAULT_SENSITIVE_KEYS = {'username', 'api', 'token', 'key', 'secret', 'password', 'signature'}


def _make_mock_response(content, content_type='application/json; charset=UTF-8', status_code=200):
    response = Mock()
    response.content = content
    response.status_code = status_code
    response.headers = {'content-type': content_type}
    response.get = response.headers.get
    return response


class MaskSensitiveDataInResponseTest(TestCase):
    def setUp(self):
        self.request_model = Request.objects.create(
            path='/api/test/',
            encoded_headers='{}',
            method='GET',
            query_params='',
        )
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = False
        SilkyConfig().SILKY_SENSITIVE_KEYS = DEFAULT_SENSITIVE_KEYS
        SilkyConfig().SILKY_JSON_ENSURE_ASCII = True

    def tearDown(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = False
        SilkyConfig().SILKY_SENSITIVE_KEYS = DEFAULT_SENSITIVE_KEYS
        SilkyConfig().SILKY_JSON_ENSURE_ASCII = True

    def _build_factory(self, response):
        with patch('silk.model_factory.DataCollector') as mock_collector:
            mock_collector.return_value.request = self.request_model
            return ResponseModelFactory(response)

    def test_response_body_unmasked_by_default(self):
        payload = {'x': 'public', 'password': 'testpassword', 'token': 'testtoken'}
        response = _make_mock_response(json.dumps(payload).encode('utf-8'))
        factory = self._build_factory(response)

        body, content = factory.body()
        self.assertEqual(json.loads(body), payload)
        self.assertEqual(json.loads(content.decode('utf-8')), payload)

        silky_response = factory.construct_response_model()
        raw_decoded = base64.b64decode(silky_response.raw_body).decode('utf-8')
        self.assertEqual(json.loads(silky_response.body), payload)
        self.assertEqual(json.loads(raw_decoded), payload)

    def test_masks_sensitive_keys_in_body_and_raw_body(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = True
        payload = {
            'x': 'testunmasked',
            'username': 'test_username',
            'Password': 'testpassword',
            'prefixed-secret-suffix': 'testsecret',
            'api_token': 'testtoken',
        }
        response = _make_mock_response(json.dumps(payload).encode('utf-8'))
        factory = self._build_factory(response)

        silky_response = factory.construct_response_model()
        raw_decoded = base64.b64decode(silky_response.raw_body).decode('utf-8')

        for serialized in (silky_response.body, raw_decoded):
            self.assertIn('testunmasked', serialized)
            self.assertNotIn('test_username', serialized)
            self.assertNotIn('testpassword', serialized)
            self.assertNotIn('testsecret', serialized)
            self.assertNotIn('testtoken', serialized)

            parsed = json.loads(serialized)
            self.assertEqual(parsed['x'], 'testunmasked')
            self.assertEqual(parsed['username'], CLEANSED)
            self.assertEqual(parsed['Password'], CLEANSED)
            self.assertEqual(parsed['prefixed-secret-suffix'], CLEANSED)
            self.assertEqual(parsed['api_token'], CLEANSED)

    def test_masks_all_json_content_types(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = True
        for content_type in ('application/x-json', 'text/json', 'application/vnd.api+json', 'application/problem+json; charset=UTF-8', 'Application/JSON'):
            with self.subTest(content_type=content_type):
                response = _make_mock_response(b'{"x": "public", "token": "hidden"}', content_type=content_type)
                silky_response = self._build_factory(response).construct_response_model()
                raw_decoded = base64.b64decode(silky_response.raw_body).decode('utf-8')
                for serialized in (silky_response.body, raw_decoded):
                    self.assertEqual(json.loads(serialized), {'x': 'public', 'token': CLEANSED})
                silky_response.delete()

                response = _make_mock_response(b'{"token": "hidden"', content_type=content_type)
                with self.assertLogs('silk.model_factory', level='WARNING'):
                    body, content = self._build_factory(response).body()
                self.assertEqual(body, '')
                self.assertEqual(content, 'Raw body not parseable.')

    def test_masks_nested_and_batched_json_responses(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = True
        payload = [
            {'public': 'ok', 'user': {'name': 'alice', 'secret': 'hidden1'}},
            {'public': 'yes', 'items': [{'token': 'hidden2', 'label': 'keep'}]},
        ]
        response = _make_mock_response(json.dumps(payload))
        factory = self._build_factory(response)

        body, content = factory.body()
        for serialized in (body, content):
            self.assertNotIn('hidden1', serialized)
            self.assertNotIn('hidden2', serialized)
            parsed = json.loads(serialized)
            self.assertEqual(parsed[0]['public'], 'ok')
            self.assertEqual(parsed[0]['user']['name'], 'alice')
            self.assertEqual(parsed[0]['user']['secret'], CLEANSED)
            self.assertEqual(parsed[1]['items'][0]['token'], CLEANSED)
            self.assertEqual(parsed[1]['items'][0]['label'], 'keep')

    def test_respects_custom_and_empty_sensitive_keys(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = True
        SilkyConfig().SILKY_SENSITIVE_KEYS = {'custom_secret'}
        payload = {'custom_secret': 'hide_me', 'password': 'leave_me'}
        factory = self._build_factory(_make_mock_response(json.dumps(payload)))

        body, content = factory.body()
        for serialized in (body, content):
            parsed = json.loads(serialized)
            self.assertEqual(parsed['custom_secret'], CLEANSED)
            self.assertEqual(parsed['password'], 'leave_me')

        SilkyConfig().SILKY_SENSITIVE_KEYS = set()
        factory = self._build_factory(_make_mock_response(json.dumps(payload)))
        body, content = factory.body()
        self.assertEqual(json.loads(body), payload)
        self.assertEqual(json.loads(content), payload)

    def test_masks_non_ascii_with_ensure_ascii_false(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = True
        SilkyConfig().SILKY_JSON_ENSURE_ASCII = False
        payload = {'token': 'secreto', 'label': 'café'}
        response = _make_mock_response(
            json.dumps(payload, ensure_ascii=False).encode('utf-8'),
            content_type='application/json; charset=ascii',
        )
        factory = self._build_factory(response)

        body, content = factory.body()
        decoded_body = json.loads(body)
        decoded_content = json.loads(content.decode('utf-8'))
        self.assertEqual(decoded_body['token'], CLEANSED)
        self.assertEqual(decoded_body['label'], 'café')
        self.assertEqual(decoded_content['token'], CLEANSED)
        self.assertEqual(decoded_content['label'], 'café')

    def test_leaves_non_json_and_binary_responses_untouched(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = True

        html_content = b'<html><body>password=should_stay</body></html>'
        html_factory = self._build_factory(_make_mock_response(html_content, content_type='text/html'))
        body, content = html_factory.body()
        self.assertEqual(body, '')
        self.assertEqual(content, html_content)

        binary_content = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
        bin_factory = self._build_factory(_make_mock_response(binary_content, content_type='image/png'))
        body, content = bin_factory.body()
        self.assertEqual(body, '')
        self.assertEqual(content, binary_content)

    def test_handles_invalid_json_gracefully(self):
        SilkyConfig().SILKY_MASK_RESPONSE_BODY = True
        invalid_json = b'{not valid json'
        factory = self._build_factory(_make_mock_response(invalid_json, content_type='application/json'))

        with self.assertLogs('silk.model_factory', level='WARNING'):
            body, content = factory.body()

        self.assertEqual(body, '')
        self.assertEqual(content, 'Raw body not parseable.')

        with self.assertLogs('silk.model_factory', level='WARNING'):
            silky_response = factory.construct_response_model()

        self.assertEqual(
            base64.b64decode(silky_response.raw_body).decode('utf-8'),
            'Raw body not parseable.',
        )

        SilkyConfig().SILKY_MASK_RESPONSE_BODY = False
        unmasked_factory = self._build_factory(_make_mock_response(invalid_json, content_type='application/json'))
        with self.assertLogs('silk.model_factory', level='WARNING'):
            body, content = unmasked_factory.body()

        self.assertEqual(body, '')
        self.assertEqual(content, invalid_json)
