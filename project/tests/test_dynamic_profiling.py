from functools import wraps
from unittest.mock import patch

from django.test import TestCase

import silk
from silk.profiling.dynamic import (
    _get_module,
    _get_parent_module,
    profile_function_or_method,
)
from silk.profiling.profiler import silk_profile

from .test_lib.assertion import dict_contains
from .util import mock_data_collector


class TestGetModule(TestCase):
    """test for _get_module"""

    def test_singular(self):
        module = _get_module('silk')
        self.assertEqual(module.__class__.__name__, 'module')
        self.assertEqual('silk', module.__name__)
        self.assertTrue(hasattr(module, 'models'))

    def test_dot(self):
        module = _get_module('silk.models')
        self.assertEqual(module.__class__.__name__, 'module')
        self.assertEqual('silk.models', module.__name__)
        self.assertTrue(hasattr(module, 'SQLQuery'))


class TestGetParentModule(TestCase):
    """test for silk.tools._get_parent_module"""

    def test_singular(self):
        parent = _get_parent_module(silk)
        self.assertIsInstance(parent, dict)

    def test_dot(self):
        import silk.utils

        parent = _get_parent_module(silk.utils)
        self.assertEqual(parent, silk)


class MyClass:
    def foo(self):
        pass


class MySubclass(MyClass):
    pass


def foo():
    pass


def source_file_name():
    file_name = __file__
    if file_name[-1] == 'c':
        file_name = file_name[:-1]
    return file_name


class TestProfileFunction(TestCase):
    def test_method_as_str(self):
        # noinspection PyShadowingNames
        def foo(_):
            pass

        # noinspection PyUnresolvedReferences
        with patch.object(MyClass, 'foo', foo):
            profile_function_or_method('tests.test_dynamic_profiling', 'MyClass.foo', 'test')
            dc = mock_data_collector()
            with patch('silk.profiling.profiler.DataCollector', return_value=dc) as mock_DataCollector:
                MyClass().foo()
                self.assertEqual(mock_DataCollector.return_value.register_profile.call_count, 1)
                call_args = mock_DataCollector.return_value.register_profile.call_args[0][0]
                self.assertTrue(dict_contains({
                    'func_name': foo.__name__,
                    'dynamic': True,
                    'file_path': source_file_name(),
                    'name': 'test',
                    'line_num': foo.__code__.co_firstlineno
                }, call_args))

    def test_func_as_str(self):
        name = foo.__name__
        line_num = foo.__code__.co_firstlineno
        profile_function_or_method('tests.test_dynamic_profiling', 'foo', 'test')
        dc = mock_data_collector()
        with patch('silk.profiling.profiler.DataCollector', return_value=dc) as mock_DataCollector:
            foo()
            self.assertEqual(mock_DataCollector.return_value.register_profile.call_count, 1)
            call_args = mock_DataCollector.return_value.register_profile.call_args[0][0]
            self.assertTrue(dict_contains({
                'func_name': name,
                'dynamic': True,
                'file_path': source_file_name(),
                'name': 'test',
                'line_num': line_num
            }, call_args))

    def _profile_names(self, func):
        dc = mock_data_collector()
        with patch('silk.profiling.profiler.DataCollector', return_value=dc):
            func()
        return [call.args[0]['name'] for call in dc.register_profile.call_args_list]

    def test_repeated_method_is_wrapped_once(self):
        with patch.object(MyClass, 'foo', MyClass.foo):
            for _ in range(3):
                profile_function_or_method('tests.test_dynamic_profiling', 'MyClass.foo', 'test')
                # Resolves to the wrapper already installed on the parent class
                profile_function_or_method('tests.test_dynamic_profiling', 'MySubclass.foo', 'test')
            self.assertEqual(self._profile_names(MyClass().foo), ['test'])
            self.assertEqual(self._profile_names(MySubclass().foo), ['test'])

    def test_silk_profile_decorated_function_is_wrapped_once(self):
        @silk_profile(name='static')
        def decorated():
            pass

        with patch(f'{__name__}.foo', decorated):
            for _ in range(3):
                profile_function_or_method('tests.test_dynamic_profiling', 'foo', 'dynamic')
            self.assertEqual(self._profile_names(foo), ['static', 'dynamic'])

    def test_decorated_wrapper_is_wrapped_once(self):
        def bar():
            pass

        with patch(f'{__name__}.foo', bar):
            profile_function_or_method('tests.test_dynamic_profiling', 'foo', 'inner')
            wrapper = foo

            # functools.wraps also copies the attributes of the wrapper
            @wraps(wrapper)
            def decorated():
                wrapper()

            with patch(f'{__name__}.foo', decorated):
                for _ in range(3):
                    profile_function_or_method('tests.test_dynamic_profiling', 'foo', 'outer')
                self.assertEqual(self._profile_names(foo), ['inner', 'outer'])
