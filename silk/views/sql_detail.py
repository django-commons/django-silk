import os
import re
from urllib.parse import quote

from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.utils.decorators import method_decorator
from django.utils.html import escape, format_html
from django.views.generic import View

from silk.auth import login_possibly_required, permissions_possibly_required
from silk.models import Profile, Request, SQLQuery
from silk.views.code import _code


class SQLDetailView(View):
    def _urlify(self, str):
        """Return the lines of a traceback as HTML with links to the source files, and the paths of those files"""
        lines = []
        files = []
        r = re.compile(r'"(?P<src>.*\.py)", line (?P<num>[0-9]+).*')
        for line in str.split('\n'):
            m = r.search(line)
            if m:
                files.append(m['src'])
                lines.append(format_html(
                    '{before}<a name="c{pos}" href="?pos={pos}&amp;file_path={quoted_src}&amp;line_num={num}#c{pos}">{src}</a>{after}',
                    before=line[:m.start('src')],
                    pos=len(files),
                    quoted_src=quote(m['src']),
                    src=m['src'],
                    num=m['num'],
                    after=line[m.end('src'):],
                ))
            else:
                lines.append(escape(line))
        return lines, files

    @method_decorator(login_possibly_required)
    @method_decorator(permissions_possibly_required)
    def get(self, request, *_, **kwargs):
        sql_id = kwargs.get('sql_id', None)
        request_id = kwargs.get('request_id', None)
        profile_id = kwargs.get('profile_id', None)
        sql_query = SQLQuery.objects.get(pk=sql_id)
        pos = int(request.GET.get('pos', 0))
        file_path = request.GET.get('file_path', '')
        line_num = int(request.GET.get('line_num', 0))
        tb = sql_query.traceback_ln_only
        analysis = sql_query.analysis
        tb, files = self._urlify(tb)
        if file_path and file_path not in files:
            raise PermissionDenied
        context = {
            'sql_query': sql_query,
            'traceback': tb,
            'pos': pos,
            'line_num': line_num,
            'file_path': file_path,
            'analysis': analysis,
            'virtualenv_path': escape(os.environ.get('VIRTUAL_ENV') or ''),
        }
        if request_id:
            context['silk_request'] = Request.objects.get(pk=request_id)
        if profile_id:
            context['profile'] = Profile.objects.get(pk=int(profile_id))
        if pos and file_path and line_num:
            actual_line, code = _code(file_path, line_num)
            context['code'] = code
            context['actual_line'] = actual_line
        return render(request, 'silk/sql_detail.html', context)
