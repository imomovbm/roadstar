"""The interface language: Uzbek, Russian or English. See "Languages" in README.md."""
import hashlib
import re
from functools import lru_cache

from django.conf import settings
from django.http import Http404, HttpResponse
from django.utils import translation
from django.views.i18n import JavaScriptCatalog


def language_middleware(get_response):
    """
    The language chosen with the switch, kept in a cookie. Django's LocaleMiddleware
    would follow the browser's language, but here everyone starts in Uzbek.
    """
    names = dict(settings.LANGUAGES)

    def middleware(request):
        chosen = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        request.LANGUAGE_CODE = chosen if chosen in names else settings.LANGUAGE_CODE
        with translation.override(request.LANGUAGE_CODE):
            response = get_response(request)
        response.headers.setdefault('Content-Language', request.LANGUAGE_CODE)
        return response

    return middleware


def translate_stored(text):
    """
    A message that was saved in the database in Uzbek, in the current language. In the code
    such texts are marked with gettext_noop(). A number in one is written as "(kod %(status)s)".
    """
    code = re.search(r'\(kod (\d+)\)', text or '')
    if code:
        return translation.gettext(text.replace(code[0], '(kod %(status)s)')).replace('%(status)s', code[1])
    return translation.gettext(text) if text else ''


def _build_js_texts(language):
    with translation.override(language):
        # 'users' only keeps out the texts of Django's admin panel; ours are in locale/.
        script = JavaScriptCatalog(packages=['users']).get(None).content
    return script, hashlib.md5(script, usedforsecurity=False).hexdigest()[:10]


_cached_js_texts = lru_cache(maxsize=None)(_build_js_texts)


def js_texts_for(language):
    """(script, version) with gettext() and the texts of static/roadstar/js in one language."""
    return _build_js_texts(language) if settings.DEBUG else _cached_js_texts(language)


def js_texts(request, language):
    if language not in dict(settings.LANGUAGES):
        raise Http404
    script, _ = js_texts_for(language)
    return HttpResponse(script, content_type='text/javascript; charset=utf-8', headers={
        'Cache-Control': 'public, max-age=31536000, immutable',  # the URL carries a version
    })
