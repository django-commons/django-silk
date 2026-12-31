Troubleshooting
===============

The below details common problems when using Silk, most of which have been derived from the solutions to github issues.

Unicode
-------

Silk saves down the request and response bodies of each HTTP request by default. These bodies are often UTF encoded and hence it is important that Silk's database tables are also UTF encoded. Django has no facility for enforcing this and instead assumes that the configured database defaults to UTF.

If you see errors like:


	Incorrect string value: '\xCE\xBB, \xCF\x86...' for column 'raw_body' at row...


Then it's likely your database is not configured correctly for UTF encoding.

See this `github issue <https://github.com/django-commons/django-silk/issues/21>`_ for more details and workarounds.

Context Processor
-----------------

Silk requires the template context to include a ``request`` object in order to save and analyze it.

If you see errors like:

.. code-block:: text

    File "/service/venv/lib/python3.12/site-packages/silk/templatetags/silk_nav.py", line 9, in navactive
      path = request.path
             ^^^^^^^^^^^^
    AttributeError: 'str' object has no attribute 'path'

Include ``django.template.context_processors.request`` in your Django settings' ``TEMPLATES`` context processors as `recommended <https://github.com/django-commons/django-silk/issues/805>`_.

Middleware
----------

The order of middleware is sensitive. If any middleware placed before ``silk.middleware.SilkyMiddleware`` returns a response without invoking its ``get_response``, the ``SilkyMiddleware`` won’t run. To avoid this, ensure that middleware preceding ``SilkyMiddleware`` does not bypass or return a response without calling its ``get_response``. For further details, check out the `Django documentation <https://docs.djangoproject.com/en/dev/topics/http/middleware/#middleware-order-and-layering>`.

How do the request timings fit together?
----------------------------------------

On a request summary, **overall** is the elapsed time between the start and
end timestamps that Silk records for the request. **On queries** is the sum
of the durations of the SQL queries that Silk recorded for that request.
Both values are displayed in milliseconds.

For example, if a request takes 1,500 ms and runs two queries lasting 80 ms
and 120 ms, the summary shows 1,500 ms overall and 200 ms on queries. The
request timer keeps running while those queries execute.

If Python profiling is enabled, the ``cProfile`` report gives the time for
function calls in seconds. A call can include time spent waiting for the
database, so adding the query time to the profiler total can count the same
time twice.

Garbage Collection
------------------

When several workers delete old requests at the same time, each one skips the requests that another has locked, so they normally don't deadlock. `Deadlocks <https://github.com/django-commons/django-silk/issues/294>`_ are still possible in two cases:

- **The database doesn't support** ``SELECT ... FOR UPDATE SKIP LOCKED`` (e.g. MariaDB before 10.6). Run garbage collection outside of your webserver's requests, as shown below.
- **On MySQL and MariaDB,** ``SILKY_MAX_RECORDED_REQUESTS`` **is so low that requests are deleted before they finish.** Raise the limit.

To run garbage collection separately, which also keeps the deletion out of your requests, set ``SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT=0`` and trigger it manually, e.g. in a cron job:

.. code-block:: bash

    python manage.py silk_request_garbage_collect
