Quick Start
===========

Silk is installed like any other Django app.

First install via pip:

.. code-block:: bash

	pip install django-silk

Add the following to your ``settings.py``:

.. code-block:: python

	MIDDLEWARE = [
	    ...
	    'silk.middleware.SilkyMiddleware',
	    ...
	]

	TEMPLATES = [{
	    ...
	    'OPTIONS': {
	        'context_processors': [
	            ...
	            'django.template.context_processors.request',
	        ],
	    },
	}]


	INSTALLED_APPS = [
	    ...
	    'silk.apps.SilkAppConfig'
	]

Add the following to your ``urls.py``:

.. code-block:: python

	urlpatterns += [path('silk', include('silk.urls', namespace='silk'))]

.. warning::

    By default anybody can access the user interface. Before deploying Silk anywhere that other people can reach, turn on
    authentication and authorisation as described in :doc:`configuration`. ``python manage.py check --deploy`` warns if
    both are off.

If you plan to use a separate database, `configure a router
<Storing Silk data in a separate database_>`_ before migrating.
For the default database, create Silk's tables with:

.. code-block:: bash

    python manage.py migrate

And voila! Silk will begin intercepting requests and queries which you can inspect by visiting ``/silk/``

Storing Silk data in a separate database
----------------------------------------

To keep profiling data separate from your application data, configure a
Django database router **before running migrations**. For example, add a
second database to the existing ``DATABASES`` setting in ``settings.py``:

.. code-block:: python

    DATABASES["silk"] = {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "silk.sqlite3",
    }
    DATABASE_ROUTERS = ["myproject.routers.SilkRouter"]

Create ``myproject/routers.py``, replacing ``myproject`` with your project
package name. If you already use routers, put ``SilkRouter`` before any
router that handles all apps.

.. code-block:: python

    class SilkRouter:
        def db_for_read(self, model, **hints):
            if model._meta.app_label == "silk":
                return "silk"
            return None

        db_for_write = db_for_read

        def allow_migrate(self, db, app_label, **hints):
            if app_label == "silk":
                return db == "silk"
            if db == "silk":
                return False
            return None

Run migrations for each database:

.. code-block:: bash

    python manage.py migrate
    python manage.py migrate silk --database=silk

The router keeps Silk's tables on the ``silk`` database and leaves other
apps on their usual databases. It does not move existing profiling data.

Django's ``TestCase`` only allows queries to the ``default`` database. In tests
that make requests through Silk, allow the ``silk`` database too:

.. code-block:: python

    from django.test import TestCase

    class MyViewTests(TestCase):
        databases = {"default", "silk"}

Python Snippet Formatting
-------------------------

Silk supports generating Python snippets to reproduce requests.
To enable autopep8 formatting of these snippets, install Silk with the `formatting` extras:

.. code-block:: bash

    pip install django-silk[formatting]

Other Installation Options
--------------------------

You can download a release from `github <https://github.com/django-commons/django-silk/releases>`_ and then install using pip:

.. code-block:: bash

	pip install django-silk-<version>.tar.gz

You can also install directly from the github repo but please note that this version is not guaranteed to be working:

.. code-block:: bash

	pip install -e git+https://github.com/django-commons/django-silk.git#egg=django_silk
