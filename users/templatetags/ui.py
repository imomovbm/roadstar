"""Small helpers shared by every page template."""
import hashlib
from functools import lru_cache
from pathlib import Path

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.urls import reverse
from django.utils import translation
from django.utils.formats import get_format
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext, gettext_lazy

from products.kinds import kind_of
from roadstar_project.language import js_texts_for, translate_stored

register = template.Library()
register.filter('translate_stored', translate_stored)

NBSP = '\u00a0'


def _content_hash(path):
    # Browsers keep a file for a year under its address, so the number must be the one of the file that Apache
    # really sends: the collected copy, even if somebody forgot `collectstatic` after an update.
    collected = Path(settings.STATIC_ROOT, path)
    found = collected if collected.is_file() and not settings.DEBUG else finders.find(path)
    if not found:
        return ''
    with open(found, 'rb') as file:
        return hashlib.md5(file.read(), usedforsecurity=False).hexdigest()[:10]


_cached_hash = lru_cache(maxsize=None)(_content_hash)


@register.simple_tag
def asset(path):
    """Static URL that changes when the file changes, so browsers never show an old one."""
    version = _content_hash(path) if settings.DEBUG else _cached_hash(path)
    return f"{static(path)}?v={version}" if version else static(path)


@register.simple_tag
def js_texts():
    """URL of the script with gettext() for the current language. It must come before our own scripts."""
    language = translation.get_language()
    return f"{reverse('js_texts', args=[language])}?v={js_texts_for(language)[1]}"


@register.simple_tag
def languages():
    """(code, name) of every language, each in its own words. Django's own tag translates the names."""
    return settings.LANGUAGES


CLIENT_KINDS = {
    'company': ('building', gettext_lazy('Yuridik shaxs')),
    'yatt': ('shop', gettext_lazy('YATT')),
    'person': ('person', gettext_lazy('Jismoniy shaxs')),
}


@register.simple_tag
def client_kind(client):
    """The icon that tells a company, a sole trader (YATT) and a natural person apart."""
    if not client:
        return ''
    icon, name = CLIENT_KINDS[client.kind]
    return format_html(
        '<span class="kind kind-{}" title="{}"><i class="bi bi-{}" aria-hidden="true"></i>'
        '<span class="visually-hidden">{}: </span></span>', client.kind, name, icon, name)


def _read_picture(name):
    found = finders.find(f'roadstar/img/things/{name}.svg')
    if not found:
        return ''
    with open(found, encoding='utf-8') as file:
        return file.read().strip()


_cached_picture = lru_cache(maxsize=None)(_read_picture)


@register.simple_tag
def thing(name):
    """A small picture inside the page, so that things.css can move its wheels and doors."""
    return mark_safe(_read_picture(name) if settings.DEBUG else _cached_picture(name))


@register.simple_tag
def product_kind(product):
    """The picture for a product: a tipper, a tanker, a tyre... See products/kinds.py."""
    kind = kind_of(product)
    return format_html(
        '<span class="pic" title="{}">{}<span class="visually-hidden">{}: </span></span>',
        kind.name, thing(kind.slug), kind.name)


@register.simple_tag
def department_kind(department):
    """The building of one of our organisations: a showroom with a gate or a shop for parts."""
    return format_html('<span class="pic pic-shop">{}</span>', thing(shop_of(department)))


@register.filter
def shop_of(department):
    return 'parts-shop' if department and department.category == '2' else 'salon'


@register.filter
def money(value):
    """1234567 -> '1 234 567' (non-breaking spaces)."""
    try:
        return f"{int(value or 0):,}".replace(',', NBSP)
    except (TypeError, ValueError):
        return value


@register.filter
def short_money(value):
    """1234567890 -> '1,2 mlrd'. The exact amount belongs in the title attribute."""
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return value
    for size, name in ((10 ** 12, gettext('trln')), (10 ** 9, gettext('mlrd')), (10 ** 6, gettext('mln'))):
        if abs(number) >= size:
            text = f"{number / size:.1f}".removesuffix('.0').replace('.', get_format('DECIMAL_SEPARATOR'))
            return f"{text}{NBSP}{name}"
    return money(number)


@register.filter
def initials(user):
    """Two letters for the avatar: 'Bekzod Imomov' -> 'BI', 'operator' -> 'OP'."""
    first, last = getattr(user, 'first_name', ''), getattr(user, 'last_name', '')
    if first and last:
        return (first[0] + last[0]).upper()
    return (first or getattr(user, 'username', '') or '?')[:2].upper()


@register.filter
def in_list(value, names):
    """page|in_list:"departments,edit_department" -> True on either page."""
    return value in names.split(',')
