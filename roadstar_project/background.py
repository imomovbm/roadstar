"""
Work that must not keep a visitor waiting runs in a process of its own: a command of manage.py.

A thread of the web process is not enough. LiteSpeed, the web server of the live site, stops all threads between two
requests, and it copies the web process while they run, which can leave the copies waiting forever.
"""
import logging
import os
import subprocess
import sys
from pathlib import Path

import django
from django.conf import settings

logger = logging.getLogger(__name__)

FOLDER = settings.BASE_DIR / 'tmp'
LOG = FOLDER / 'background.log'  # what the commands write, mostly errors
LOG_SIZE = 1_000_000


def python():
    """The Python that has the site's packages. LiteSpeed's own program stands in sys.executable."""
    packages = Path(django.__file__).parents[1]
    if os.name == 'nt':
        candidate = packages.parents[1] / 'Scripts' / 'python.exe'
    else:
        candidate = packages.parents[2] / 'bin' / 'python'
    return str(candidate if candidate.exists() else sys.executable)


def start(*command):
    """Start `manage.py command` and return at once. It goes on when the web process ends."""
    try:
        FOLDER.mkdir(exist_ok=True)
        full = LOG.exists() and LOG.stat().st_size > LOG_SIZE
        with open(LOG, 'w' if full else 'a', encoding='utf-8') as log:
            subprocess.Popen(
                [python(), str(settings.BASE_DIR / 'manage.py'), *command], cwd=settings.BASE_DIR,
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
            )
    except OSError:  # for example, the hosting allows no more processes: a later visit tries again
        logger.exception("Could not start %s", command[0])
