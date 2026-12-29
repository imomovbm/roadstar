"""Smaller pages, and requests that a normal visit can lead to and that must not end on an error page."""
from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpResponseBadRequest
from django.middleware.gzip import GZipMiddleware

from users.saving import page_before


class CompressPagesMiddleware(GZipMiddleware):
    """Pages and scripts travel about five times smaller. PDF, Word and Excel files are compressed already."""

    def process_response(self, request, response):
        if response.get('Content-Type', '').startswith(('text/', 'application/json')):
            return super().process_response(request, response)
        return response


class OddRequestsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Signed out while a form was open: after the login the page of the form opens again, because
        # the address of its button answers only to the button.
        if request.method == 'POST' and response.get('Location', '').startswith(settings.LOGIN_URL + '?'):
            response['Location'] = f"{settings.LOGIN_URL}?{urlencode({'next': page_before(request, '/')})}"
        return response

    def process_view(self, request, *view):
        # Only robots send the NUL character. PostgreSQL refuses it, MariaDB would save it and spoil the Word files.
        if any('\0' in value for data in (request.GET, request.POST) for _name, values in data.lists() for value in values):
            return HttpResponseBadRequest('Bad request')

    def process_exception(self, request, exception):
        # The same inside JSON, where PostgreSQL finds it. It is not worth an error in the log.
        if isinstance(exception, ValueError) and 'NUL (0x00)' in str(exception):
            return HttpResponseBadRequest('Bad request')
