"""
WSGI config for roadstar_project project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.1/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'roadstar_project.settings')

application = get_wsgi_application()

# A new web process first looks for messages that an earlier one left unsent.
from contracts.notifications import check_queue  # noqa: E402  (needs the loaded apps)

check_queue()
