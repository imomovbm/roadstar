"""Requests that a normal visit can lead to, and that must not end on an error page."""
from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpResponseBadRequest

from users.saving import page_before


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

    def process_exception(self, request, exception):
        # PostgreSQL has no NUL character, and only robots send it. It is not worth an error in the log.
        if isinstance(exception, ValueError) and 'NUL (0x00)' in str(exception):
            return HttpResponseBadRequest('Bad request')
