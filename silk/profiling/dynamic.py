import ast
import inspect
import logging
import re
import sys
import textwrap

from silk.profiling.profiler import silk_profile

Logger = logging.getLogger('silk.profiling.dynamic')


def _get_module(module_name):
    """
    Given a module name in form 'path.to.module' return module object for 'module'.
    """
    if '.' in module_name:
        splt = module_name.split('.')
        imp = '.'.join(splt[:-1])
        frm = splt[-1]
        module = __import__(imp, globals(), locals(), [frm], 0)
        module = getattr(module, frm)
    else:
        module = __import__(module_name, globals(), locals(), [], 0)
    return module


def _get_func(module, func_name):
    """
    Given a module and a function name, return the function.

    func_name can be of the forms:
        - 'foo': return a function
        - 'Class.foo': return a method
    """
    cls_name = None
    cls = None
    if '.' in func_name:
        cls_name, func_name = func_name.split('.')
    if cls_name:
        cls = getattr(module, cls_name)
        func = getattr(cls, func_name)
    else:
        func = getattr(module, func_name)
    return cls, func


def profile_function_or_method(module, func, name=None):
    """
    Programmatically apply a decorator to a function in a given module [+ class]

    The middleware calls this on every request, so a function that already resolves to a decorator
    applied here is left alone rather than being wrapped again.

    @param module: module object or module name in form 'path.to.module'
    @param func: function object or function name in form 'foo' or 'Class.method'
    """
    if isinstance(module, str):
        module = _get_module(module)
    decorator = silk_profile(name, _dynamic=True)
    func_name = func
    cls, func = _get_func(module, func_name)
    # The marker refers to the wrapper itself because functools.wraps copies attributes, so another
    # decorator applied on top of the wrapper would otherwise look like it had been profiled too.
    if getattr(func, '_silk_dynamic_profiled', None) is func:
        return
    wrapped_target = decorator(func)
    if wrapped_target is not func:  # silk_profile returns func unchanged if silk is not installed
        wrapped_target._silk_dynamic_profiled = wrapped_target
    if cls:
        setattr(cls, func_name.split('.')[-1], wrapped_target)
    else:
        setattr(module, func_name, wrapped_target)


def _get_parent_module(module):
    parent = sys.modules
    splt = module.__name__.split('.')
    if len(splt) > 1:
        for module_name in splt[:-1]:
            try:
                parent = getattr(parent, module_name)
            except AttributeError:
                parent = parent[module_name]
    return parent


def _get_context_manager_source(end_line, file_path, name, start_line):
    inject_code = "with silk_profile('%s', _dynamic=True):\n" % name
    code = 'from silk.profiling.profiler import silk_profile\n'
    with open(file_path) as f:
        ws = ''
        for i, line in enumerate(f):
            if i == start_line:
                # Use the same amount of whitespace as the line currently occupying
                x = re.search(r"^(\s+).*$", line)
                try:
                    ws = x.groups()[0]
                except IndexError:
                    ws = ''
                code += ws + inject_code
                code += ws + '    ' + line
            elif start_line < i <= end_line:
                code += ws + '    ' + line
            else:
                code += line
    return code


def _get_ws(txt):
    """
    Return whitespace at the beginning of a string
    """
    m = re.search(r"^(\s+).*$", txt)
    try:
        fws = m.groups()[0]
    except AttributeError:
        fws = ''
    return fws


def _get_source_lines(func):
    source = inspect.getsourcelines(func)[0]
    fws = _get_ws(source[0])
    for i in range(0, len(source)):
        source[i] = source[i].replace(fws, '', 1)
    return source


def _get_continuation_lines(source):
    """
    Return the indexes of the lines that start inside an expression, such as a multi-line string
    """
    lines = set()
    for node in ast.walk(ast.parse(''.join(source))):
        if isinstance(node, ast.expr):
            lines.update(range(node.lineno, node.end_lineno))
    return lines


def _new_func_from_source(source, func):
    """
    Create new function defined in source that shares its globals with func

    @param func: The function whose globals we will use
    @param source: Python source code containing def statement
    """
    src_str = ''.join(source)
    context = {}
    Logger.debug('New src_str:\n %s' % src_str)
    # Use the module's own globals rather than a copy, so that the new function can still update them.
    exec(src_str, func.__globals__, context)
    return context[func.__name__]


def _innermost(func):
    """
    Return the plain function behind any decorators and method binding
    """
    func = inspect.unwrap(func)
    return getattr(func, '__func__', func)


def _count_decorators(func):
    """
    Return the number of functools.wraps() decorators on func, without the ones added by dynamic profiling
    """
    count = 0
    while hasattr(func, '__wrapped__'):
        if getattr(func, '_silk_dynamic_profiled', None) is not func:
            count += 1
        func = func.__wrapped__
    return count


def _inject_context_manager_func(func, start_line, end_line, name):
    """
    injects a context manager into the given function

    e.g given:

        x = 5
        def foo():
            print x
            print '1'
            print '2'
            print '3'
        inject_context_manager_func(foo, 0, 2, 'cm')

    foo will now have the definition:

        def foo():
            with silk_profile('cm'):
                print x
                print '1'
                print '2'
            print '3'

    foo keeps using the globals of its module

    The middleware calls this on every request, so a block that was already injected is not injected
    again. The injected copy has no source file, so it remembers the original function and its blocks.

    @param func: object of type<function> or type<instancemethod>
    @param start_line: line at which to inject 'with' statement. line num. is relative to the func, not the module.
    @param end_line: line at which to exit the context
    @param name: name of the profiler
    """
    block = (start_line, end_line, name)
    original = _innermost(func)
    original, blocks = getattr(original, '_silk_dynamic_blocks', (original, []))
    if block in blocks:
        return func
    for other_start, other_end, other_name in blocks:
        if start_line < other_start < end_line < other_end or other_start < start_line < other_end < end_line:
            raise ValueError('Lines %d-%d (%s) and %d-%d (%s) of function %s partly overlap' % (
                other_start, other_end, other_name, start_line, end_line, name, original.__name__))
    blocks = blocks + [block]
    source = _get_source_lines(original)
    continuation_lines = _get_continuation_lines(source)
    # Each entry stays at its original line number, and the shortest block goes first so that longer
    # ones can wrap it.
    for start_line, end_line, name in sorted(blocks, key=lambda b: b[1] - b[0]):
        start_line += 1
        end_line += 1
        if start_line in continuation_lines:
            raise ValueError('Line %d (%s) of function %s is not the start of a statement' % (
                start_line - 1, name, original.__name__))
        ws = _get_ws(source[start_line].splitlines()[0])
        for i in range(start_line, end_line):
            if i in continuation_lines:  # Python doesn't need it, and it would change multi-line strings
                continue
            try:
                source[i] = textwrap.indent(source[i], '  ')
            except IndexError:
                raise IndexError('Function %s does not have line %d' % (func.__name__, i))
        source[start_line] = (
            ws + "from silk.profiling.profiler import silk_profile\n"
            + ws + "with silk_profile('%s', _dynamic=True):\n" % name
            + source[start_line]
        )
    new_func = _new_func_from_source(source, original)
    _innermost(new_func)._silk_dynamic_blocks = (original, blocks)
    return new_func


def is_str_typ(o):
    return isinstance(o, str)


def inject_context_manager_func(module, func, start_line, end_line, name):
    if is_str_typ(module):
        module = _get_module(module)
    cls = None
    if is_str_typ(func):
        func_name = func
        cls, func = _get_func(module, func_name)
    else:
        func_name = func.__name__
    new_func = _inject_context_manager_func(func, start_line, end_line, name)
    if cls:
        setattr(cls, func_name, new_func)
    else:
        # Only decorators in the function's source are applied again when it is rebuilt. Another one
        # could be an access check, such as view = login_required(view). A decorator that doesn't use
        # functools.wraps() is rebuilt instead of the function, without the variables it closes over.
        if (
            _count_decorators(new_func) < _count_decorators(func)
            or _innermost(new_func).__code__.co_freevars != _innermost(func).__code__.co_freevars
        ):
            raise ValueError(
                'Cannot profile lines %d-%d (%s) of function %s, because rebuilding it from its source would '
                'lose a decorator or the variables of an enclosing function'
                % (start_line, end_line, name, func_name))
        # Rebuilding evaluated the default arguments again, with the module's current globals
        _innermost(new_func).__defaults__ = _innermost(func).__defaults__
        _innermost(new_func).__kwdefaults__ = _innermost(func).__kwdefaults__
        # Attributes that were set later can matter too, such as a role that a middleware checks for.
        # Functions and objects that a decorator in the source sets, such as a cache, must stay the ones
        # that the rebuilt function uses, so only replace immutable values.
        skipped = {'__wrapped__', '_silk_dynamic_profiled', '_silk_dynamic_blocks'}
        immutable = (str, int, float, tuple, frozenset, type, type(None))
        for key, value in list(vars(func).items()):
            if key not in skipped and (key not in vars(new_func) or isinstance(value, immutable)):
                setattr(new_func, key, value)
        setattr(module, func_name, new_func)
