from functools import wraps
from unittest.mock import patch

from django.test import TestCase

import silk
from silk.profiling.dynamic import (
    _get_module,
    _get_parent_module,
    inject_context_manager_func,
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


def lines(calls):
    calls.append('a')
    calls.append('b')
    calls.append('c')
    calls.append('d')


def refuse(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        raise PermissionError
    return wrapper


@refuse
def decorated_in_source():
    pass


def decorated_later():
    pass
    pass


decorated_later = refuse(decorated_later)


def refuse_without_wraps(func):
    def wrapper(*args, **kwargs):
        func()
        raise PermissionError
    return wrapper


decorated_without_wraps = refuse_without_wraps(foo)


def is_allowed():
    return True


def check_with_defaults(foo, is_allowed):
    def wrapper(foo=foo, *, is_allowed=is_allowed):
        if not is_allowed():
            raise PermissionError
        return foo()
    return wrapper


decorated_with_defaults = check_with_defaults(lambda: 'secret', lambda: False)


def mark(func):
    func.required_role = 'user'
    func.cache = cache = []
    func.get_cache = lambda: cache
    return func


@mark
def marked():
    pass


marked.required_role = 'admin'


def multi_line_strings():
    name = 'x'
    plain = """a
b
    c"""
    formatted = f"""{name}
b"""
    joined = 'a\
b'
    return [
        plain,
        formatted, joined,
    ]


counter = 0


def count():
    global counter
    counter += 1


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


class TestInjectContextManager(TestCase):
    def _run(self, *blocks, repeat=3):
        """Apply the blocks on several requests, then record the order of lines and profiles."""
        calls = []

        class Profile:
            def __init__(self, name, _dynamic):
                self.name = name

            def __enter__(self):
                calls.append(f'<{self.name}')

            def __exit__(self, *_):
                calls.append(f'{self.name}>')

        with patch(f'{__name__}.lines', lines):
            for _ in range(repeat):
                for start_line, end_line, name in blocks:
                    inject_context_manager_func(__name__, 'lines', start_line, end_line, name)
            with patch('silk.profiling.profiler.silk_profile', Profile):
                lines(calls)
        return ' '.join(calls)

    def test_repeated_block_is_injected_once(self):
        self.assertEqual(self._run((1, 3, 'x')), 'a <x b c x> d')

    def test_separate_blocks(self):
        self.assertEqual(self._run((1, 2, 'x'), (2, 4, 'y')), 'a <x b x> <y c d y>')
        self.assertEqual(self._run((2, 4, 'y'), (1, 2, 'x')), 'a <x b x> <y c d y>')

    def test_nested_blocks(self):
        self.assertEqual(self._run((1, 4, 'x'), (1, 2, 'y')), 'a <x <y b y> c d x>')
        self.assertEqual(self._run((2, 3, 'y'), (1, 4, 'x')), 'a <x b <y c y> d x>')

    def test_partly_overlapping_blocks(self):
        for blocks in ([(1, 3, 'x'), (2, 4, 'y')], [(2, 4, 'y'), (1, 3, 'x')]):
            with self.subTest(blocks=blocks), self.assertRaisesMessage(ValueError, 'partly overlap'):
                self._run(*blocks)

    def test_decorator_in_source_is_kept(self):
        with patch(f'{__name__}.decorated_in_source', decorated_in_source):
            for _ in range(3):
                inject_context_manager_func(__name__, 'decorated_in_source', 1, 2, 'block')
                profile_function_or_method(__name__, 'decorated_in_source', 'whole')
            with self.assertRaises(PermissionError):
                decorated_in_source()

    def test_decorator_applied_later_is_not_removed(self):
        for name in ('decorated_later', 'decorated_without_wraps'):
            func = globals()[name]
            with self.subTest(name=name), patch(f'{__name__}.{name}', func):
                for _ in range(2):
                    with self.assertRaisesMessage(ValueError, 'would lose a decorator'):
                        inject_context_manager_func(__name__, name, 1, 2, 'block')
                    self.assertIs(globals()[name], func)

    def test_default_arguments_are_kept(self):
        original = decorated_with_defaults
        with patch(f'{__name__}.decorated_with_defaults', original):
            inject_context_manager_func(__name__, 'decorated_with_defaults', 1, 2, 'block')
            self.assertIsNot(decorated_with_defaults, original)
            self.assertEqual(decorated_with_defaults.__defaults__, original.__defaults__)
            with self.assertRaises(PermissionError):
                decorated_with_defaults()

    def test_attributes_set_later_are_kept(self):
        with patch(f'{__name__}.lines', lines), patch.dict(vars(lines), {'required_role': 'admin'}):
            profiled = []
            for _ in range(2):
                for start_line, end_line in ((1, 2), (2, 3)):
                    inject_context_manager_func(__name__, 'lines', start_line, end_line, 'block')
                    profile_function_or_method(__name__, 'lines', 'whole')
                    self.assertEqual(lines.required_role, 'admin')
                profiled.append(lines)
            self.assertIs(profiled[0], profiled[1])

    def test_attributes_changed_later_are_kept(self):
        original_cache = marked.cache
        with patch(f'{__name__}.marked', marked):
            inject_context_manager_func(__name__, 'marked', 1, 2, 'block')
            self.assertEqual(marked.required_role, 'admin')
            self.assertIsNot(marked.cache, original_cache)
            self.assertIs(marked.cache, marked.get_cache())

    def test_multi_line_strings_are_unchanged(self):
        expected = multi_line_strings()
        for blocks in ([(1, 12)], [(1, 4), (1, 8)], [(4, 6), (6, 8)]):
            with self.subTest(blocks=blocks), patch(f'{__name__}.multi_line_strings', multi_line_strings):
                for start_line, end_line in blocks:
                    inject_context_manager_func(__name__, 'multi_line_strings', start_line, end_line, 'block')
                self.assertEqual(multi_line_strings(), expected)

    def test_block_starting_inside_a_string(self):
        with self.assertRaisesMessage(ValueError, 'Line 2 (block) of function multi_line_strings is not the start'):
            inject_context_manager_func(__name__, 'multi_line_strings', 2, 4, 'block')

    def test_function_can_change_a_global(self):
        with patch(f'{__name__}.count', count), patch(f'{__name__}.counter', 0):
            inject_context_manager_func(__name__, 'count', 1, 2, 'x')
            count()
            self.assertEqual(counter, 1)

    def test_block_and_whole_function(self):
        with patch(f'{__name__}.lines', lines):
            for _ in range(3):
                inject_context_manager_func(__name__, 'lines', 1, 2, 'block')
                profile_function_or_method(__name__, 'lines', 'whole')
            dc = mock_data_collector()
            with patch('silk.profiling.profiler.DataCollector', return_value=dc):
                lines([])
        names = [call.args[0]['name'] for call in dc.register_profile.call_args_list]
        self.assertCountEqual(names, ['block', 'whole'])
