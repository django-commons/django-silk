import shlex
from unittest import TestCase

from silk.code_generation.curl import curl_cmd


class TestCodeGenCurl(TestCase):
    def test_post_json(self):
        result = curl_cmd(
            url="https://example.org/alpha/beta",
            method="POST",
            body={"gamma": "delta"},
            content_type="application/json",
        )

        result_words = shlex.split(result)

        self.assertEqual(result_words, [
            'curl', '-X', 'POST',
            '-H', 'content-type: application/json',
            '--data-raw', '{"gamma": "delta"}',
            'https://example.org/alpha/beta'
        ])

    def test_post_json_array(self):
        result = curl_cmd(
            url="https://example.org/alpha/beta",
            method="POST",
            body=[{"gamma": "delta", "epsilon": True}],
            content_type="application/json",
        )

        result_words = shlex.split(result)

        self.assertEqual(result_words, [
            'curl', '-X', 'POST',
            '-H', 'content-type: application/json',
            '--data-raw', '[{"gamma": "delta", "epsilon": true}]',
            'https://example.org/alpha/beta'
        ])

    def test_non_string_query_param_value(self):
        """
        Regression test for
        https://github.com/django-commons/django-silk/issues/317

        A non-string query param value (e.g. a float, as in the
        issue's reproduction) must not raise AttributeError when
        generating the curl command.
        """
        result = curl_cmd(
            url="https://example.org/alpha/beta",
            method="GET",
            query_params={"log_time": 1543406262.021423},
            content_type="application/json",
        )

        self.assertIn("log_time=1543406262.021423", result)

    def test_multiple_query_params(self):
        result = curl_cmd(
            url="https://example.org/alpha/beta",
            method="GET",
            query_params={"q": "shoes", "page": "2"},
        )

        # punctuation_chars splits on unquoted shell operators such as "&"
        result_words = list(shlex.shlex(result, posix=True, punctuation_chars=True))

        self.assertEqual(result_words, [
            'curl', '-X', 'GET',
            'https://example.org/alpha/beta?q=shoes&page=2',
        ])

    def test_apostrophe_in_body(self):
        for content_type, body, expected in [
            ("application/json", {"note": "it's late"}, '{"note": "it\'s late"}'),
            ("application/x-www-form-urlencoded", "note=it's+late", "note=it's+late"),
            ("text/plain", "it's late", "it's late"),
        ]:
            with self.subTest(content_type=content_type):
                result = curl_cmd(
                    url="https://example.org/alpha/beta",
                    method="POST",
                    body=body,
                    content_type=content_type,
                )

                self.assertEqual(shlex.split(result), [
                    'curl', '-X', 'POST',
                    '-H', f'content-type: {content_type}',
                    '--data-raw', expected,
                    'https://example.org/alpha/beta',
                ])

    def test_json_content_type_without_body(self):
        result = curl_cmd(
            url="https://example.org/alpha/beta",
            method="GET",
            body="",
            content_type="application/json",
        )

        self.assertEqual(shlex.split(result), [
            'curl', '-X', 'GET',
            '-H', 'content-type: application/json',
            'https://example.org/alpha/beta',
        ])

    def test_newlines_in_body(self):
        for body in ["line1\nline2\n", "line1\r\nline2"]:
            with self.subTest(body=body):
                result = curl_cmd(
                    url="https://example.org/alpha/beta",
                    method="POST",
                    body=body,
                    content_type="text/plain",
                )

                self.assertEqual(shlex.split(result), [
                    'curl', '-X', 'POST',
                    '-H', 'content-type: text/plain',
                    '--data-raw', body,
                    'https://example.org/alpha/beta',
                ])

    def test_body_is_not_read_from_file(self):
        """
        curl's -d and -F read a local file when the value starts with "@"
        (or "<" for -F), however it is quoted in the shell.
        """
        for content_type, body, expected in [
            ("text/plain", "@/some/path", ['--data-raw', '@/some/path']),
            ("application/json", "@/some/path", ['--data-raw', '@/some/path']),
            ("application/x-www-form-urlencoded", "@/some/path", ['--data-raw', '@/some/path']),
            ("application/x-www-form-urlencoded", {"a": "@/some/path"}, ['--form-string', 'a=@/some/path']),
            ("application/x-www-form-urlencoded", {"a": "</some/path"}, ['--form-string', 'a=</some/path']),
        ]:
            with self.subTest(content_type=content_type, body=body):
                result = curl_cmd(
                    url="https://example.org/alpha/beta",
                    method="POST",
                    body=body,
                    content_type=content_type,
                )

                result_words = shlex.split(result)

                self.assertEqual(result_words[-3:-1], expected)
