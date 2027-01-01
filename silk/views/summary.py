from collections import defaultdict

from django.db.models import Count, Sum
from django.shortcuts import render
from django.template.context_processors import csrf
from django.utils.decorators import method_decorator
from django.views.generic import View

from silk import models
from silk.auth import login_possibly_required, permissions_possibly_required
from silk.request_filters import BaseFilter, FiltersManager, filters_from_request

TOP_VIEWS = 5


class RequestFigure:
    """
    One figure of the requests: its average, and the request where it is highest in each view.
    Requests without a value, such as the query time of a request without queries, do not count.
    """

    def __init__(self, field):
        self.field = field
        self.count = 0
        self.total = 0
        self.total_by_view = defaultdict(int)
        self.highest_by_view = {}

    def add(self, row):
        value = row[self.field]
        if value is None:
            return
        view_name = row['view_name']
        self.count += 1
        self.total += value
        self.total_by_view[view_name] += value
        if view_name not in self.highest_by_view or value > self.highest_by_view[view_name][self.field]:
            self.highest_by_view[view_name] = row

    @property
    def average(self):
        return self.total / self.count if self.count else None

    def _sorted(self, rows):
        return sorted(rows, key=lambda row: row[self.field], reverse=True)

    def highest_of_slowest_views(self):
        """The highest request of the views whose single highest request is the highest"""
        return self._sorted(self.highest_by_view.values())[:TOP_VIEWS]

    def highest_of_busiest_views(self):
        """The highest request of the views that have the highest total"""
        totals = [(total, view_name) for view_name, total in self.total_by_view.items() if total >= 0]
        totals.sort(key=lambda item: item[0], reverse=True)
        return self._sorted(self.highest_by_view[view_name] for _, view_name in totals[:TOP_VIEWS])


class SummaryView(View):
    filters_key = 'summary_filters'
    filters_manager = FiltersManager(filters_key)

    def _request_figures(self, filters):
        """
        Work out the time, number of queries and query time of the requests in one query.

        It reads one short row per request. Selecting whole requests would make some
        databases carry the recorded bodies through the join with the queries.
        """
        figures = [RequestFigure('time_taken'), RequestFigure('num_queries'), RequestFigure('db_time')]
        rows = models.Request.objects.filter(*filters).values('pk', 'view_name', 'time_taken').annotate(
            num_queries=Count('queries'),
            db_time=Sum('queries__time_taken'),
        )
        for row in rows.iterator():
            for figure in figures:
                figure.add(row)
        return figures

    def _load_requests(self, *row_lists):
        """Replace the rows in each list by their requests, loaded together"""
        db_times = {row['pk']: row['db_time'] for rows in row_lists for row in rows}
        requests = models.Request.objects.prefetch_related('response').in_bulk(list(db_times))
        for pk, silk_request in requests.items():
            silk_request.sql_time_taken = db_times[pk]
        # A request may have been garbage collected since its row was read
        return [[requests[row['pk']] for row in rows if row['pk'] in requests] for rows in row_lists]

    def _create_context(self, request):
        raw_filters = self.filters_manager.get(request)
        filters = [BaseFilter.from_dict(filter_d) for _, filter_d in raw_filters.items()]
        time_taken, num_queries, db_time = self._request_figures(filters)
        longest_queries_by_view, most_time_spent_in_db, most_queries = self._load_requests(
            time_taken.highest_of_slowest_views(),
            db_time.highest_of_busiest_views(),
            num_queries.highest_of_busiest_views(),
        )
        c = {
            'request': request,
            'num_requests': num_queries.count,
            'num_profiles': models.Profile.objects.filter(*filters).count(),
            'avg_num_queries': num_queries.average,
            'avg_time_spent_on_queries': db_time.average,
            'avg_overall_time': time_taken.average,
            'longest_queries_by_view': longest_queries_by_view,
            'most_time_spent_in_db': most_time_spent_in_db,
            'most_queries': most_queries,
            'filters': raw_filters
        }
        c.update(csrf(request))
        return c

    @method_decorator(login_possibly_required)
    @method_decorator(permissions_possibly_required)
    def get(self, request):
        c = self._create_context(request)
        return render(request, 'silk/summary.html', c)

    @method_decorator(login_possibly_required)
    @method_decorator(permissions_possibly_required)
    def post(self, request):
        filters = {ident: f.as_dict() for ident, f in filters_from_request(request).items()}
        self.filters_manager.save(request, filters)
        return render(request, 'silk/summary.html', self._create_context(request))
