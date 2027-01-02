from unittest.mock import patch

from django.core.checks import run_checks
from django.test import SimpleTestCase, override_settings

from silk.config import SilkyConfig


class TestUIAccessCheck(SimpleTestCase):
    def _check_ids(self, authentication, authorisation, deploy=True):
        with (
            patch.object(SilkyConfig(), 'SILKY_AUTHENTICATION', authentication),
            patch.object(SilkyConfig(), 'SILKY_AUTHORISATION', authorisation),
        ):
            return [message.id for message in run_checks(include_deployment_checks=deploy)]

    def test_warns_when_ui_is_open(self):
        self.assertIn('silk.W001', self._check_ids(False, False))

    def test_no_warning_when_access_is_restricted(self):
        for authentication, authorisation in [(True, False), (False, True), (True, True)]:
            with self.subTest(authentication=authentication, authorisation=authorisation):
                self.assertNotIn('silk.W001', self._check_ids(authentication, authorisation))

    def test_only_runs_as_a_deployment_check(self):
        self.assertNotIn('silk.W001', self._check_ids(False, False, deploy=False))


class TestDuplicateMiddlewareCheck(SimpleTestCase):
    def _check_ids(self, middleware):
        with override_settings(MIDDLEWARE=middleware):
            return [message.id for message in run_checks()]

    def test_error_when_middleware_listed_twice(self):
        ids = self._check_ids([
            'django.contrib.sessions.middleware.SessionMiddleware',
            'silk.middleware.SilkyMiddleware',
            'silk.middleware.SilkyMiddleware',
        ])
        self.assertIn('silk.E001', ids)

    def test_no_error_when_middleware_listed_once(self):
        ids = self._check_ids([
            'django.contrib.sessions.middleware.SessionMiddleware',
            'silk.middleware.SilkyMiddleware',
        ])
        self.assertNotIn('silk.E001', ids)
