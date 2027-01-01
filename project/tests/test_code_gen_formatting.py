from unittest import TestCase
from unittest.mock import patch

import autopep8

from silk.code_generation.django_test_client import gen


class TestCodeGenFormatting(TestCase):
    def test_long_code_is_not_formatted(self):
        with patch.object(autopep8, 'fix_code', wraps=autopep8.fix_code) as fix_code:
            gen(path="/alpha/beta", method="POST", data=[0] * 10, content_type="application/json")
            fix_code.assert_called_once()
            code = gen(path="/alpha/beta", method="POST", data=[0] * 2000, content_type="application/json")
            fix_code.assert_called_once()
        self.assertIn(str([0] * 2000), code)
