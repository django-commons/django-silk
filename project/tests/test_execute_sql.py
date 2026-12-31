from unittest.mock import Mock, NonCallableMagicMock, NonCallableMock, patch

from django.db import DatabaseError, IntegrityError, InternalError, connection
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.utils.encoding import force_str
from example_app.models import Blind

from silk.collector import DataCollector
from silk.config import SilkyConfig
from silk.middleware import SilkyMiddleware
from silk.models import Request, SQLQuery
from silk.sql import _explain_query, _sql_state, execute_sql, execute_wrapper

from .util import delete_all_models

_simple_mock_query_sql = 'SELECT * FROM table_name WHERE column1 = %s'
_simple_mock_query_params = ('asdf',)
_non_unicode_binary_mock_query_params = (b'\x0a\x00\x00\xff',)
_unicode_binary_mock_query_params = ('🫠'.encode(),)


def mock_sql(mock_query_params):
    mock_sql_query = Mock(spec_set=['_execute_sql', 'query', 'as_sql', 'connection'])
    mock_sql_query._execute_sql = Mock()
    mock_sql_query.query = NonCallableMock(spec_set=['model'])
    mock_sql_query.query.model = Mock()
    mock_sql_query.as_sql = Mock(return_value=(_simple_mock_query_sql, mock_query_params))

    mock_sql_query.connection = NonCallableMock(
        spec_set=['cursor', 'features', 'ops'],
        cursor=Mock(
            spec_set=['__call__'],
            return_value=NonCallableMagicMock(spec_set=['__enter__', '__exit__', 'execute'])
        ),
        features=NonCallableMock(
            spec_set=['supports_explaining_query_execution'],
            supports_explaining_query_execution=True
        ),
        ops=NonCallableMock(spec_set=['explain_query_prefix'],
                            explain_query_prefix=Mock(return_value='')),
    )

    return mock_sql_query, mock_query_params


class BaseTestCase(TestCase):
    def tearDown(self):
        DataCollector().stop_python_profiler()

    def call_execute_sql(self, request, mock_query_params):
        DataCollector().configure(request=request)
        delete_all_models(SQLQuery)
        self.query_string = _simple_mock_query_sql
        self.mock_sql, self.query_params = mock_sql(mock_query_params)
        self.kwargs = {
            'one': 1,
            'two': 2
        }
        self.args = [1, 2]
        execute_sql(self.mock_sql, *self.args, **self.kwargs)


class TestCallNoRequest(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.call_execute_sql(None, _simple_mock_query_params)

    def test_called(self):
        self.mock_sql._execute_sql.assert_called_once_with(*self.args, **self.kwargs)

    def test_count(self):
        self.assertEqual(0, len(DataCollector().queries))


class TestCallRequest(BaseTestCase):
    def test_query_simple(self):
        self.call_execute_sql(Request(), _simple_mock_query_params)
        self.mock_sql._execute_sql.assert_called_once_with(*self.args, **self.kwargs)
        self.assertEqual(1, len(DataCollector().queries))
        query = list(DataCollector().queries.values())[0]
        expected = self.query_string % tuple(force_str(param) for param in self.query_params)
        self.assertEqual(query['query'], expected)

    def test_query_unicode(self):
        self.call_execute_sql(Request(), _unicode_binary_mock_query_params)
        self.mock_sql._execute_sql.assert_called_once_with(*self.args, **self.kwargs)
        self.assertEqual(1, len(DataCollector().queries))
        query = list(DataCollector().queries.values())[0]
        expected = self.query_string % tuple(force_str(param) for param in self.query_params)
        self.assertEqual(query['query'], expected)

    def test_query_non_unicode(self):
        self.call_execute_sql(Request(), _non_unicode_binary_mock_query_params)
        self.mock_sql._execute_sql.assert_called_once_with(*self.args, **self.kwargs)
        self.assertEqual(0, len(DataCollector().queries))

    def test_query_param_encode_error(self):
        class UnencodableParam:
            def __str__(self):
                raise UnicodeEncodeError('latin-1', 'äöü', 0, 1, 'ordinal not in range(256)')

        self.call_execute_sql(Request(), (UnencodableParam(),))
        self.mock_sql._execute_sql.assert_called_once_with(*self.args, **self.kwargs)
        self.assertEqual(0, len(DataCollector().queries))


class TestCallSilky(BaseTestCase):
    def test_no_effect(self):
        DataCollector().configure()
        sql, _ = mock_sql(_simple_mock_query_params)
        sql.query.model = NonCallableMagicMock(spec_set=['__module__'])
        sql.query.model.__module__ = 'silk.models'
        # No SQLQuery models should be created for silk requests for obvious reasons
        with patch('silk.sql.DataCollector', return_value=Mock()) as mock_DataCollector:
            execute_sql(sql)
            self.assertFalse(mock_DataCollector().register_query.call_count)


class TestCollectorInteraction(BaseTestCase):
    def _query(self):
        try:
            query = list(DataCollector().queries.values())[0]
        except IndexError:
            self.fail('No queries created')
        return query

    def test_request(self):
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        sql, _ = mock_sql(_simple_mock_query_params)
        execute_sql(sql)
        query = self._query()
        self.assertEqual(query['request'], DataCollector().request)

    def test_registration(self):
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        sql, _ = mock_sql(_simple_mock_query_params)
        execute_sql(sql)
        query = self._query()
        self.assertIn(query, DataCollector().queries.values())

    def test_explain_simple(self):
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        sql, params = mock_sql(_simple_mock_query_params)
        prefix = "EXPLAIN"
        mock_cursor = sql.connection.cursor.return_value.__enter__.return_value
        sql.connection.ops.explain_query_prefix.return_value = prefix
        execute_sql(sql)
        self.assertNotIn(prefix, params)
        mock_cursor.execute.assert_called_once_with(f"{prefix} {_simple_mock_query_sql}", params)

    def test_explain_unicode(self):
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        sql, params = mock_sql(_unicode_binary_mock_query_params)
        prefix = "EXPLAIN"
        mock_cursor = sql.connection.cursor.return_value.__enter__.return_value
        sql.connection.ops.explain_query_prefix.return_value = prefix
        execute_sql(sql)
        self.assertNotIn(prefix, params)
        mock_cursor.execute.assert_called_once_with(f"{prefix} {_simple_mock_query_sql}", params)

    def test_explain_non_unicode(self):
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        sql, params = mock_sql(_non_unicode_binary_mock_query_params)
        prefix = "EXPLAIN"
        mock_cursor = sql.connection.cursor.return_value.__enter__.return_value
        sql.connection.ops.explain_query_prefix.return_value = prefix
        execute_sql(sql)
        self.assertNotIn(prefix, params)
        self.assertFalse(mock_cursor.execute.called)

    def test_explain_already_explained(self):
        """QuerySet.explain() queries must not get a second prefix, even if it differs from silk's (#650)"""
        for silk_prefix, query_prefix in (
            ('EXPLAIN', 'EXPLAIN'),
            ('EXPLAIN', 'EXPLAIN (ANALYZE true)'),
            ('EXPLAIN (ANALYZE true)', 'EXPLAIN'),
            ('EXPLAIN FORMAT=TREE', 'EXPLAIN FORMAT=JSON'),
            # MariaDB
            ('ANALYZE', 'EXPLAIN'),
            ('EXPLAIN', 'ANALYZE'),
        ):
            with self.subTest(silk_prefix=silk_prefix, query_prefix=query_prefix):
                DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
                sql, params = mock_sql(_simple_mock_query_params)
                explained_query = f"{query_prefix} {_simple_mock_query_sql}"
                sql.as_sql.return_value = (explained_query, params)
                sql.connection.ops.explain_query_prefix.return_value = silk_prefix
                mock_cursor = sql.connection.cursor.return_value.__enter__.return_value
                execute_sql(sql)
                mock_cursor.execute.assert_called_once_with(explained_query, params)


class TestExplainQueriesDisabled(BaseTestCase):
    def setUp(self):
        super().setUp()
        SilkyConfig().SILKY_EXPLAIN_QUERIES = False

    def tearDown(self):
        super().tearDown()
        SilkyConfig().SILKY_EXPLAIN_QUERIES = True

    def test_explain_not_executed(self):
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        sql, _ = mock_sql(_simple_mock_query_params)
        mock_cursor = sql.connection.cursor.return_value.__enter__.return_value
        execute_sql(sql)
        sql._execute_sql.assert_called_once_with()
        self.assertFalse(mock_cursor.execute.called)
        self.assertFalse(sql.connection.ops.explain_query_prefix.called)

    def test_query_recorded_without_analysis(self):
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        sql, _ = mock_sql(_simple_mock_query_params)
        execute_sql(sql)
        self.assertEqual(1, len(DataCollector().queries))
        query = list(DataCollector().queries.values())[0]
        self.assertIsNone(query['analysis'])


class TestFailedQuery(BaseTestCase):
    """A query that raises must not be EXPLAINed afterwards (#672)"""

    def setUp(self):
        super().setUp()
        DataCollector().configure(request=Request.objects.create(path='/path/to/somewhere'))
        self.sql, _ = mock_sql(_simple_mock_query_params)
        self.sql._execute_sql.side_effect = IntegrityError('duplicate key')
        # Like PostgreSQL: once a query fails, the next one in the transaction raises
        mock_cursor = self.sql.connection.cursor.return_value.__enter__.return_value
        mock_cursor.execute.side_effect = InternalError('current transaction is aborted')

    def test_original_error_raised(self):
        with self.assertRaisesMessage(IntegrityError, 'duplicate key'):
            execute_sql(self.sql)

    def test_not_explained(self):
        with self.assertRaises(DatabaseError):
            execute_sql(self.sql)
        self.assertFalse(self.sql.connection.cursor.called)

    def test_still_recorded(self):
        with self.assertRaises(DatabaseError):
            execute_sql(self.sql)
        self.assertEqual(1, len(DataCollector().queries))
        query = list(DataCollector().queries.values())[0]
        self.assertIsNone(query.get('analysis'))


class TestManualSqlExecution(BaseTestCase):
    """Manual cursor.execute and RawQuerySet queries are captured (#80)."""

    def test_cursor_execute_recorded_via_middleware(self):
        Blind.objects.create(name='manual_target')
        factory = RequestFactory()
        request = factory.get('/manual-sql/')

        def view(_req):
            with connection.cursor() as cursor:
                cursor.execute(
                    'SELECT name FROM example_app_blind WHERE name = %s',
                    ['manual_target'],
                )
                row = cursor.fetchone()
            return HttpResponse(row[0] if row else '')

        middleware = SilkyMiddleware(view)
        response = middleware(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'manual_target')

        recorded = list(SQLQuery.objects.filter(request__path='/manual-sql/'))
        self.assertEqual(len(recorded), 1)
        self.assertIn('manual_target', recorded[0].query)
        self.assertIsNotNone(recorded[0].analysis)

    def test_raw_queryset_recorded_via_middleware(self):
        Blind.objects.create(name='raw_qs_item')
        factory = RequestFactory()
        request = factory.get('/raw-queryset/')

        def view(_req):
            items = list(Blind.objects.raw('SELECT * FROM example_app_blind WHERE name = %s', ['raw_qs_item']))
            return HttpResponse(items[0].name if items else '')

        middleware = SilkyMiddleware(view)
        response = middleware(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'raw_qs_item')

        recorded = list(SQLQuery.objects.filter(request__path='/raw-queryset/'))
        self.assertEqual(len(recorded), 1)
        self.assertIn('raw_qs_item', recorded[0].query)

    def test_orm_query_not_double_recorded_with_execute_wrapper(self):
        Blind.objects.create(name='orm_only')
        factory = RequestFactory()
        request = factory.get('/orm-only/')

        def view(_req):
            _ = list(Blind.objects.filter(name='orm_only'))
            return HttpResponse('ok')

        middleware = SilkyMiddleware(view)
        middleware(request)

        recorded = list(SQLQuery.objects.filter(request__path='/orm-only/'))
        self.assertEqual(len(recorded), 1)

    def test_executemany_recorded_without_explain(self):
        factory = RequestFactory()
        request = factory.get('/executemany/')

        def view(_req):
            with connection.cursor() as cursor:
                cursor.executemany(
                    'INSERT INTO example_app_blind (photo, name, child_safe) VALUES (%s, %s, %s)',
                    [('', 'batch_1', False), ('', 'batch_2', True)],
                )
            return HttpResponse('ok')

        middleware = SilkyMiddleware(view)
        middleware(request)

        recorded = list(SQLQuery.objects.filter(request__path='/executemany/'))
        self.assertEqual(len(recorded), 1)
        self.assertIn('INSERT INTO example_app_blind', recorded[0].query)
        self.assertIsNone(recorded[0].analysis)

    def test_failed_manual_query_recorded_without_explain(self):
        DataCollector().configure(request=Request.objects.create(path='/failed-manual/'))
        mock_execute = Mock(side_effect=IntegrityError('constraint failed'))
        with connection.execute_wrapper(execute_wrapper):
            with self.assertRaises(IntegrityError):
                execute_wrapper(
                    mock_execute,
                    'INSERT INTO example_app_blind (id, photo, name, child_safe) VALUES (%s, %s, %s, %s)',
                    (1, '', 'x', False),
                    False,
                    {'connection': connection},
                )
        self.assertEqual(len(DataCollector().queries), 1)
        query = list(DataCollector().queries.values())[0]
        self.assertIsNone(query.get('analysis'))

    def test_non_dml_manual_query_skips_explain(self):
        DataCollector().configure(request=Request.objects.create(path='/pragma-manual/'))
        mock_execute = Mock(return_value=None)
        execute_wrapper(
            mock_execute,
            'SAVEPOINT sp1',
            (),
            False,
            {'connection': connection},
        )
        self.assertEqual(len(DataCollector().queries), 1)
        query = list(DataCollector().queries.values())[0]
        self.assertIsNone(query.get('analysis'))

    def test_non_select_manual_queries_skip_explain(self):
        factory = RequestFactory()
        request = factory.get('/dml-manual/')

        def view(_req):
            with connection.cursor() as cursor:
                cursor.execute(
                    'INSERT INTO example_app_blind (photo, name, child_safe) VALUES (%s, %s, %s)',
                    ['', 'manual_insert', False],
                )
                cursor.execute(
                    'UPDATE example_app_blind SET name = %s WHERE name = %s',
                    ['manual_updated', 'manual_insert'],
                )
                cursor.execute(
                    'DELETE FROM example_app_blind WHERE name = %s',
                    ['manual_updated'],
                )
            return HttpResponse('ok')

        middleware = SilkyMiddleware(view)
        response = middleware(request)
        self.assertEqual(response.status_code, 200)

        recorded = list(SQLQuery.objects.filter(request__path='/dml-manual/'))
        self.assertEqual(len(recorded), 3)
        for q in recorded:
            self.assertIsNone(q.analysis)

    def test_with_cte_manual_query_skips_explain(self):
        DataCollector().configure(request=Request.objects.create(path='/with-manual/'))
        mock_execute = Mock(return_value=None)
        execute_wrapper(
            mock_execute,
            'WITH cte AS (SELECT 1) SELECT * FROM cte',
            (),
            False,
            {'connection': connection},
        )
        self.assertEqual(len(DataCollector().queries), 1)
        query = list(DataCollector().queries.values())[0]
        self.assertIsNone(query.get('analysis'))

    def test_explain_query_under_skip_wrapper_no_recursion(self):
        DataCollector().configure(request=Request.objects.create(path='/explain-no-recursion/'))
        observed_depths = []

        def spy_explain(conn, q, params):
            observed_depths.append(getattr(_sql_state, 'depth', 0))
            return _explain_query(conn, q, params)

        with patch('silk.sql._explain_query', side_effect=spy_explain):
            with connection.execute_wrapper(execute_wrapper):
                with connection.cursor() as cursor:
                    cursor.execute('SELECT 1')

        self.assertEqual(observed_depths, [1])
        self.assertEqual(len(DataCollector().queries), 1)
        query = list(DataCollector().queries.values())[0]
        self.assertEqual(query['query'], 'SELECT 1')
        self.assertIsNotNone(query.get('analysis'))

    def test_oversized_query_handles_sqlparse_error(self):
        large_sql = 'SELECT ' + ', '.join(['1'] * 10005)
        DataCollector().configure(request=Request.objects.create(path='/large-sql/'))
        mock_execute = Mock(return_value=None)
        execute_wrapper(
            mock_execute,
            large_sql,
            (),
            False,
            {'connection': None},
        )
        self.assertEqual(len(DataCollector().queries), 1)

        sql_query = SQLQuery(query=large_sql)
        self.assertEqual(sql_query.formatted_query, large_sql)
        self.assertEqual(sql_query.num_joins, 0)
        self.assertEqual(sql_query.first_keywords, '')
