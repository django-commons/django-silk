import json
import shlex
from urllib.parse import urlencode

from django.template import Context, Template

curl_template = """\
curl {% if method %}-X {{ method }}{% endif %}
{% if content_type %}-H {{ content_type }}{% endif %}
{% if body %}{{ modifier }} {{ body }}{% endif %}
{{ url }}
{% if extra %}{{ extra }}{% endif %}
"""


def _curl_process_params(body, content_type, query_params):
    # The body comes from whoever sent the request. -d and -F would read a local
    # file for a value starting with "@"; --data-raw and --form-string don't.
    extra = None
    if query_params:
        try:
            query_params = urlencode(
                [(k, str(v).encode('utf8')) for k, v in query_params.items()]
            )
        except TypeError:
            pass
        query_params = '?' + str(query_params)
    if 'json' in content_type or 'javascript' in content_type:
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        modifier = '--data-raw'
    # See https://curl.se/docs/manpage.html#--form-string
    # for multipart vs x-www-form-urlencoded
    # x-www-form-urlencoded is same way as browser,
    # multipart is RFC 2388 which allows file uploads.
    elif 'multipart' in content_type or 'x-www-form-urlencoded' in content_type:
        try:
            body = ' '.join([f'{k}={v}' for k, v in body.items()])
        except AttributeError:
            modifier = '--data-raw'
        else:
            content_type = None
            modifier = '--form-string'
    elif body:
        body = str(body)
        modifier = '--data-raw'
    else:
        modifier = None
        content_type = None
    # TODO: Clean up.
    return modifier, body, query_params, content_type, extra


def curl_cmd(url, method=None, query_params=None, body=None, content_type=None):
    if not content_type:
        content_type = 'text/plain'
    modifier, body, query_params, content_type, extra = _curl_process_params(
        body,
        content_type,
        query_params,
    )
    # Join the template's lines before rendering, so that newlines in the body are kept.
    t = Template(curl_template.replace('\n', ' '))
    # Quote everything taken from the request, so that the shell doesn't interpret it.
    context = {
        'url': shlex.quote(url + (query_params or '')),
        'method': shlex.quote(method) if method else None,
        'body': shlex.quote(str(body)) if body else None,
        'modifier': modifier,
        'content_type': shlex.quote(f'content-type: {content_type}') if content_type else None,
        'extra': extra,
    }
    return t.render(Context(context, autoescape=False))
