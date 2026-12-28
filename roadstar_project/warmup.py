"""What a new web process does before its first visitor, so that nobody waits for it."""
import gc
import logging

from django.conf import settings
from django.template.loader import get_template
from django.urls import get_resolver
from django.utils import translation

logger = logging.getLogger(__name__)

TEMPLATES = ['users/layout.html', 'users/index.html', 'contracts/index.html', 'contracts/detail.html', 'contracts/_form.html']


def warm_up():
    try:
        _load()
    except Exception:  # the site must start anyway, and the first visitor sees what is wrong
        logger.exception("Could not prepare the web process")
    # Everything loaded until now stays for good. Without this, Python's garbage collector goes through all of it
    # again and again while pages are made, which costs about a tenth of their time.
    gc.collect()
    gc.freeze()
    gc.set_threshold(50_000, 20, 20)


def _load():
    list(get_resolver().url_patterns)  # imports the views and what they need
    from contracts.clauses import use_pdf_font
    from users.templatetags.ui import js_texts_for
    for font in ('TimesNewRoman', 'TimesNewRomanBold'):
        use_pdf_font(font)
    for language, _name in settings.LANGUAGES:
        with translation.override(language):
            js_texts_for(language)
    for name in TEMPLATES:
        get_template(name)
