"""
What kind of product it is: chosen by hand on the product form, or guessed from the name. The kind
only chooses the picture on the products pages, so a wrong guess changes nothing else.

A picture is static/roadstar/img/things/<kind>.svg, its 3D model is in static/roadstar/js/models.js.
"""
import re
from collections import namedtuple

from django.utils.translation import gettext_lazy as _

LORRIES, PARTS = '1', '2'
LITRES = '2'

# `words` are beginnings of words, in Latin and Cyrillic letters. The first kind that fits wins.
Kind = namedtuple('Kind', 'slug name categories words')

KINDS = [
    Kind('service', _("Xizmat"), LORRIES + PARTS,
         "xizmat rasmiylash ijara o'rnatish ta'mir услуг оформлен аренд ремонт хизмат"),
    # lorries
    Kind('trailer', _("Tirkama"), LORRIES, "tirkama pritsep polupritsep yarimtirkama прицеп полуприцеп тиркама"),
    Kind('tractor', _("Tyagach"), LORRIES, "shatak tyagach tagach tygach тягач седел шатак"),
    Kind('mixer', _("Beton mikseri"), LORRIES, "mikser mixer beton avtobeton миксер бетон автобетон"),
    Kind('tanker', _("Sisterna"), LORRIES,
         "sisterna tsisterna benzovoz vodovoz yoqilg' gazovoz assenizator цистерн бензовоз водовоз топливо ассениз"),
    Kind('crane', _("Kranli mashina"), LORRIES, "kran avtokran manipul evakuator кран автокран манипул эвакуатор"),
    Kind('fridge', _("Sovutgichli furgon"), LORRIES, "refri refka sovut muzlat izoterm реф холодил изотерм"),
    Kind('tipper', _("Samosval"), LORRIES, "samosval ag'dar tipper dump самосвал агдар"),
    Kind('flatbed', _("Bortli mashina"), LORRIES, "bort evrobort борт евроборт"),
    Kind('van', _("Furgon"), LORRIES, "furgon van promtovar tent budka фургон промтовар тент будка"),
    Kind('bus', _("Avtobus"), LORRIES, "avtobus mikroavtobus автобус микроавтобус"),
    Kind('lorry', _("Yuk mashinasi"), LORRIES, ""),
    # parts
    Kind('filter', _("Filtr"), PARTS, "filtr filter фильтр"),
    Kind('brake', _("Tormoz qismi"), PARTS, "tormoz kolodk nakladk тормоз колодк накладк суппорт support"),
    Kind('battery', _("Akkumulyator"), PARTS, "akkum akumul akb batare аккум акб батаре"),
    Kind('light', _("Chiroq"), PARTS, "chiroq fara lampa povorotnik фара фары лампа лампоч поворотник фонар"),
    Kind('tyre', _("Shina va disk"), PARTS, "shina balon ballon disk pokrish g'ildirak шина шины балон баллон диск покрыш колес"),
    Kind('oil', _("Moy va suyuqlik"), PARTS, "moy moyi maslo antifriz tosol suyuql масло антифриз тосол жидкост"),
    Kind('part', _("Ehtiyot qism"), PARTS, ""),
]
BY_SLUG = {kind.slug: kind for kind in KINDS}

START = r"(?:^|[^a-zа-яё'])"  # also understood by JavaScript, see product-form.js


def plain(name):
    """Small letters and one sort of apostrophe: people type o', oʻ, o‘ and o`."""
    return re.sub("[ʻʼ‘’`´]", "'", (name or '').lower())


def pattern(kind):
    return f"{START}(?:{'|'.join(kind.words.split())})" if kind.words else ''


PATTERNS = {kind.slug: re.compile(pattern(kind)) for kind in KINDS if kind.words}


def fits(slug, category):
    """Whether a product of this category can have this picture."""
    return slug in BY_SLUG and category in BY_SLUG[slug].categories


def kind_of(product):
    """The Kind of a Mahsulot."""
    category = PARTS if product.category == PARTS else LORRIES
    if fits(product.picture, category):
        return BY_SLUG[product.picture]
    name = plain(product.item_name)
    for kind in KINDS:
        if category in kind.categories and kind.words and PATTERNS[kind.slug].search(name):
            return kind
    if category == PARTS:
        return BY_SLUG['oil' if product.measurement == LITRES else 'part']
    return BY_SLUG['lorry']


def for_script():
    """The same rules for the product form, where the picture follows the name while it is typed."""
    return [{'slug': kind.slug, 'name': str(kind.name), 'categories': kind.categories, 'pattern': pattern(kind)}
            for kind in KINDS]
