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

from contracts.notifications import check_queue  # noqa: E402  (needs the loaded apps)
from roadstar_project.warmup import warm_up  # noqa: E402

warm_up()
# A new web process first looks for messages that an earlier one left unsent.
check_queue()
