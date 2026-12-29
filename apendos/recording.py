"""
Writes down errors of the site and refused sign-ins, so that /apendos/ can show them.
Nothing here may disturb the page that is being made: if it fails, the error is still in the log of the server.
"""
import hashlib
import logging
import traceback
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

KEEP = timedelta(days=180)
SAME_TRY = timedelta(hours=1)
LONGEST = 20_000  # characters of a message or of a traceback, whose end says what happened


class SaveErrors(logging.Handler):
    """The handler of settings.LOGGING that keeps errors as SiteError rows."""

    def createLock(self):
        # Writing waits for the database. With the usual lock, two requests that both fail could wait for each other.
        self.lock = None

    def emit(self, record):
        if record.name.startswith('django.security'):  # robots with a wrong address, not a failure of the site
            return
        try:
            with transaction.atomic():
                _save_error(record)
        except Exception:
            pass  # the database may be what failed


def _own_place(error):
    """'contracts/views.py:120 detail', the last line of our own code on the way to the error."""
    frames = traceback.extract_tb(error.__traceback__)
    for frame in reversed(frames):
        path = Path(frame.filename)
        if path.is_relative_to(settings.BASE_DIR) and 'site-packages' not in path.parts:
            return f'{path.relative_to(settings.BASE_DIR).as_posix()}:{frame.lineno} {frame.name}'
    return f'{Path(frames[-1].filename).name}:{frames[-1].lineno} {frames[-1].name}' if frames else ''


def _save_error(record):
    from .models import SiteError
    error = record.exc_info[1] if record.exc_info else None
    if error:
        title, place = f'{type(error).__name__}: {error}'.rstrip(': '), _own_place(error)
        details = f'{record.getMessage()}\n\n' + ''.join(traceback.format_exception(error))[-LONGEST:]
        key = f'{type(error).__name__} {place}'
    else:
        title = details = record.getMessage()[:LONGEST]
        place = f'{record.name}: {record.funcName}'
        key = f'{place} {record.msg}'
    request = getattr(record, 'request', None)
    user = getattr(request, 'user', None)
    seen = {
        'title': title.split('\n')[0][:255], 'place': place[:255], 'details': details,
        'address': f'{request.method} {request.path}'[:255] if request else '',
        'person_id': user.pk if user is not None and user.is_authenticated else None,
    }
    now = timezone.now()
    key = hashlib.md5(key.encode(), usedforsecurity=False).hexdigest()
    if not SiteError.objects.filter(key=key).update(**seen, count=F('count') + 1, last_at=now, solved_at=None):
        SiteError.objects.create(key=key, **seen)
        SiteError.objects.filter(last_at__lt=now - KEEP).delete()


def _sign_in_failed(sender, credentials, request=None, **kwargs):
    from django.contrib.auth.models import User
    from .models import FailedSignIn
    try:
        with transaction.atomic():
            login = str(credentials.get('username') or '').replace('\0', '').strip()
            person = User.objects.filter(username__iexact=login).first()
            meta = request.META if request else {}
            now = timezone.now()
            who = {
                # People type a password here by mistake. Only the login of a real account is kept whole.
                'login': person.username if person else f'{login[:2]}…',
                'person': person, 'ip': meta.get('REMOTE_ADDR') or None,
            }
            same = FailedSignIn.objects.filter(**who, last_at__gte=now - SAME_TRY).order_by('-pk').first()
            if same:
                FailedSignIn.objects.filter(pk=same.pk).update(count=F('count') + 1, last_at=now)
            else:
                FailedSignIn.objects.create(**who, browser=meta.get('HTTP_USER_AGENT', '')[:255])
                FailedSignIn.objects.filter(last_at__lt=now - KEEP).delete()
    except Exception:
        logging.getLogger(__name__).exception("Could not write down a refused sign-in")


def connect():
    from django.contrib.auth.signals import user_login_failed
    user_login_failed.connect(_sign_in_failed, dispatch_uid='apendos')
