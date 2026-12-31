from contextlib import contextmanager
import logging
import threading
import traceback

from django.core.exceptions import EmptyResultSet
from django.utils import timezone
from django.utils.encoding import force_str

from silk.collector import DataCollector
from silk.config import SilkyConfig

Logger = logging.getLogger('silk.sql')

_sql_state = threading.local()
_EXPLAINABLE_PREFIXES = ('SELECT',)


@contextmanager
def _skip_execute_wrapper():
    _sql_state.depth = getattr(_sql_state, 'depth', 0) + 1
    try:
        yield
    finally:
        _sql_state.depth -= 1


def _format_sql_query(sql, params, many):
    try:
        sql_text = force_str(sql)
    except UnicodeDecodeError:
        return None
    if many or not params:
        return sql_text
    try:
        if isinstance(params, dict):
            formatted_params = {k: force_str(v) for k, v in params.items()}
            return sql_text % formatted_params
        formatted_params = tuple(force_str(param) for param in params)
        return sql_text % formatted_params
    except UnicodeDecodeError:
        return None
    except (TypeError, ValueError, KeyError):
        return sql_text


def _can_explain_raw_query(sql_query):
    stripped = sql_query.lstrip()
    if not stripped:
        return False
    first_word = stripped.split(None, 1)[0].upper()
    return first_word in _EXPLAINABLE_PREFIXES


def _should_wrap(sql_query):
    if not DataCollector().request:
        return False

    for ignore_str in SilkyConfig().SILKY_IGNORE_QUERIES:
        if ignore_str in sql_query:
            return False
    return True


def _unpack_explanation(result):
    for row in result:
        if not isinstance(row, str):
            yield ' '.join(str(c) for c in row)
        else:
            yield row


def _explain_query(connection, q, params):
    if not SilkyConfig().SILKY_EXPLAIN_QUERIES:
        return None
    if connection.features.supports_explaining_query_execution:
        if SilkyConfig().SILKY_ANALYZE_QUERIES:
            # Work around some DB engines not supporting analyze option
            try:
                prefix = connection.ops.explain_query_prefix(
                    analyze=True, **(SilkyConfig().SILKY_EXPLAIN_FLAGS or {})
                )
            except ValueError as error:
                error_str = str(error)
                if error_str.startswith("Unknown options:"):
                    Logger.warning(
                        "Database does not support analyzing queries with provided params. %s."
                        "SILKY_ANALYZE_QUERIES option will be ignored",
                        error_str
                    )
                    prefix = connection.ops.explain_query_prefix()
                else:
                    raise error
        else:
            prefix = connection.ops.explain_query_prefix()

        # currently we cannot use explain() method
        # for queries other than `select`
        if q.upper().startswith((prefix.upper(), 'EXPLAIN', 'ANALYZE')):
            # to avoid "EXPLAIN EXPLAIN", do not add prefix. The options given to
            # QuerySet.explain() can differ from ours, and MariaDB uses "ANALYZE".
            prefixed_query = q
        else:
            prefixed_query = f"{prefix} {q}"
        with _skip_execute_wrapper(), connection.cursor() as cur:
            cur.execute(prefixed_query, params)
            result = _unpack_explanation(cur.fetchall())
            return '\n'.join(result)
    return None


def execute_wrapper(execute, sql, params, many, context):
    """Django execute_wrapper callback for recording manual/raw SQL queries."""
    if getattr(_sql_state, 'depth', 0) > 0:
        return execute(sql, params, many, context)

    sql_query = _format_sql_query(sql, params, many)
    if sql_query is None or not _should_wrap(sql_query):
        return execute(sql, params, many, context)

    tb = ''.join(reversed(traceback.format_stack()))
    query_dict = {
        'query': sql_query,
        'start_time': timezone.now(),
        'traceback': tb,
    }
    query_succeeded = False
    try:
        result = execute(sql, params, many, context)
        query_succeeded = True
        return result
    finally:
        query_dict['end_time'] = timezone.now()
        request = DataCollector().request
        if request:
            query_dict['request'] = request
        connection = context.get('connection') if isinstance(context, dict) else None
        if query_succeeded and not many and connection is not None and _can_explain_raw_query(sql_query):
            with _skip_execute_wrapper():
                query_dict['analysis'] = _explain_query(connection, sql, params)
        DataCollector().register_query(query_dict)


def execute_sql(self, *args, **kwargs):
    """wrapper around real execute_sql in order to extract information"""

    try:
        q, params = self.as_sql()
        if not q:
            raise EmptyResultSet
    except EmptyResultSet:
        try:
            result_type = args[0]
        except IndexError:
            result_type = kwargs.get('result_type', 'multi')
        if result_type == 'multi':
            return iter([])
        else:
            return
    try:
        sql_query = q % tuple(force_str(param) for param in params)
    except UnicodeError:
        # Sometimes `force_str` can still raise a UnicodeError, either a
        # UnicodeDecodeError or a UnicodeEncodeError (e.g. a psycopg2 JSON adapter
        # whose __str__ cannot encode non-latin characters).
        # Reference: https://github.com/django-commons/django-silk/issues?q=encoding
        # This could log a warning but given this is run in the hot path, logging could be too expensive.
        with _skip_execute_wrapper():
            return self._execute_sql(*args, **kwargs)
    if _should_wrap(sql_query):
        tb = ''.join(reversed(traceback.format_stack()))
        query_dict = {
            'query': sql_query,
            'start_time': timezone.now(),
            'traceback': tb
        }
        query_succeeded = False
        try:
            with _skip_execute_wrapper():
                result = self._execute_sql(*args, **kwargs)
            query_succeeded = True
            return result
        finally:
            query_dict['end_time'] = timezone.now()
            request = DataCollector().request
            if request:
                query_dict['request'] = request
            if getattr(self.query.model, '__module__', '') != 'silk.models':
                # Only EXPLAIN queries that succeeded. After a failed query, PostgreSQL
                # rejects further queries in the transaction, so EXPLAIN would hide the
                # original error (#672). Failed queries are still recorded, without analysis.
                if query_succeeded:
                    query_dict['analysis'] = _explain_query(self.connection, q, params)
                DataCollector().register_query(query_dict)
            else:
                DataCollector().register_silk_query(query_dict)
    with _skip_execute_wrapper():
        return self._execute_sql(*args, **kwargs)
