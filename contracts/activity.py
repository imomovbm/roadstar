"""
The log of who created, changed or deleted what, and when. Only a SuperAdmin sees it (users/activity).

Views do not have to write it. This file listens to every save and delete of the models in TRACKED,
compares the fields with what the database had, and takes the person from the request. Everything
done to one object in one request becomes one entry.

.update(), bulk_create() and many-to-many fields send no such signals. Where the site uses them
for something worth knowing (the goods and the text of a contract, the text of a template), it calls
record() itself.
"""
import logging
from collections import Counter
from contextvars import ContextVar
from difflib import SequenceMatcher

from django.contrib.auth.models import User
from django.contrib.auth.signals import user_logged_in
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.urls import reverse
from django.utils.translation import gettext, gettext_lazy as _

from products.kinds import KINDS as PICTURES
from products.models import Mahsulot
from users.models import Client_company, Client_Person, Department, DidoxAccount, DidoxSettings, UserProfile
from .clauses import plain_text
from .goods import standard_columns
from .models import ActivityLog, Agreement, ContractNew, ContractTemplate, DidoxDocument, SavedClause
from .parties import standard_parties
from .sections import numbered_sections, plain_sections

logger = logging.getLogger(__name__)

CLIENT = {
    'client_name': _("Nomi"), 'address': _("Manzil"), 'tin_number': _("INN"), 'phone_number': _("Telefon"),
    'email': "Email", 'head_of_company': _("Direktor"), 'verified': _("Tekshirilgan"),
}
BANK = {'account_number': _("Hisob raqami"), 'bank_address': _("Bank"), 'mfo': _("MFO")}

# What is logged: the fields of each model, with their names on the log page.
TRACKED = {
    ContractNew: {
        'code': _("Raqami"), 'summ': _("Summa"), 'partner': _("Tashkilot"), 'manager': _("Menejer"),
        'client_company': _("Mijoz"), 'client_person': _("Mijoz"), 'is_public': _("QR kod"),
        'done_deal': _("Yopilgan"), 'canceled': _("Bekor qilingan"), 'deleted': _("O'chirilgan"),
    },
    Agreement: {'summ': _("Summa"), 'is_public': _("QR kod"), 'deleted': _("O'chirilgan")},
    Client_company: {
        **CLIENT, **BANK, 'pinfl_number_if_yatt': _("JSHSHIR"), 'passport_series_number_if_yatt': _("Pasport")},
    Client_Person: {**CLIENT, 'pinfl': _("JSHSHIR"), 'passport_number': _("Pasport")},
    Mahsulot: {
        'item_name': _("Nomi"), 'code': _("MXIK kodi"), 'cypher_code': _("Shifr kodi"), 'category': _("Turi"),
        'measurement': _("O'lchov birligi"), 'default_cost': _("Narxi"), 'picture': _("Mahsulot rasmi"),
        'deleted': _("Arxiv"),
    },
    Department: {
        'department_name': _("Nomi"), 'address': _("Manzil"), 'tin_number': _("INN"), 'phone_number': _("Telefon"),
        'head_of_company': _("Direktor"), 'category': _("Turi"), **BANK,
        'email': "Email", 'app_password': _("Gmail ilova paroli"), 'next_number': _("Keyingi shartnoma raqami"),
    },
    User: {
        'username': _("Login"), 'first_name': _("Ism"), 'last_name': _("Familiya"), 'email': "Email", 'password': _("Parol"),
        'is_active': _("Faol"), 'is_superuser': _("Superuser"),
    },
    UserProfile: {'role': _("Roli"), 'department': _("Tashkilot"), 'phone': _("Telefon")},  # part of its user
    SavedClause: {'text': _("Matn")},
    DidoxSettings: {
        'enabled': _("Yoqilgan"), 'login': _("Login"), 'partner_token': _("Hamkor tokeni"), 'password': _("Parol"),
        'eimzo_key': _("E-IMZO sayt kaliti")},
    DidoxAccount: {'enabled': _("Yoqilgan"), 'login': _("Login"), 'password': _("Parol")},
}
EVERYWHERE = 'all'  # the "departments" of a user who is not limited to some of them
SECRET = {'password', 'app_password', 'partner_token', 'eimzo_key'}  # logged as changed, without the value

# A flag that is switched on or off is an event of its own.
FLAGS = {
    (ContractNew, 'deleted'): ('delete', 'restore'),
    (ContractNew, 'canceled'): ('cancel', 'edit'),
    (ContractNew, 'done_deal'): ('close', 'edit'),
    (Agreement, 'deleted'): ('delete', 'restore'),
    (Mahsulot, 'deleted'): ('archive', 'restore'),
}

# The kinds of things on the log page: name in the address -> (model, name)
KINDS = {
    'contract': (ContractNew, _("Shartnoma")),
    'agreement': (Agreement, _("Qo'shimcha kelishuv")),
    'company': (Client_company, _("Yuridik shaxs yoki YATT")),
    'person': (Client_Person, _("Jismoniy shaxs")),
    'product': (Mahsulot, _("Mahsulot")),
    'department': (Department, _("Tashkilot")),
    'user': (User, _("Foydalanuvchi")),
    'template': (ContractTemplate, _("Shartnoma shabloni")),
    'clause': (SavedClause, _("Tayyor band")),
    'didox': (DidoxSettings, _("Didox sozlamalari")),
    'didox-account': (DidoxAccount, _("Tashkilotning Didox hisobi")),
}


# --------------------------------------------------------------------------
# Who is doing it
# --------------------------------------------------------------------------

class _Visit:
    """One request: the person, and the entries written so far."""

    def __init__(self, request):
        self.request = request
        self.entries = {}

    @property
    def user(self):
        user = getattr(self.request, 'user', None)
        return user if user is not None and user.is_authenticated else None

    @property
    def department_id(self):
        if not hasattr(self, '_department_id'):
            self._department_id = UserProfile.objects.filter(
                user=self.user).values_list('department_id', flat=True).first() if self.user else None
        return self._department_id


_visit = ContextVar('activity_visit', default=None)


def activity_middleware(get_response):
    def middleware(request):
        token = _visit.set(_Visit(request))
        try:
            return get_response(request)
        finally:
            _visit.reset(token)

    return middleware


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

def label_of(obj):
    if isinstance(obj, (ContractNew, Agreement)):
        contract = obj if isinstance(obj, ContractNew) else obj.contract
        number = f"№ {contract.code}" if obj is contract else f"№ {contract.code} / {obj.code}"
        return ', '.join(filter(None, [number, contract.get_client_name()]))
    if isinstance(obj, (ContractTemplate, DidoxAccount)):
        return str(obj.department)
    if isinstance(obj, SavedClause):
        return plain_text(obj.text)
    if isinstance(obj, User):
        return obj.username
    if isinstance(obj, DidoxSettings):
        return ''
    return str(getattr(obj, 'client_name', None) or getattr(obj, 'item_name', None) or getattr(obj, 'department_name', None) or '')


def _department_id(obj, event, visit):
    """The organisation it belongs to. Clients and products are shared, so there it is where the person works."""
    if isinstance(obj, ContractNew):
        return obj.partner_id
    if isinstance(obj, Agreement):
        return obj.contract.partner_id
    if isinstance(obj, (ContractTemplate, DidoxAccount)):
        return obj.department_id
    if isinstance(obj, (Department, User)):
        if event == 'delete':  # the row, or the organisation of the user, may be gone in a moment
            return None
        return obj.pk if isinstance(obj, Department) else UserProfile.objects.filter(
            user=obj).values_list('department_id', flat=True).first()
    return visit.department_id if visit else None


def _merge(entry, event, changes):
    """One more change of the same object in the same request."""
    if event != 'edit':
        entry.event = event
    for field, old, new in changes:
        earlier = next((row for row in entry.changes if row[0] == field), None) if field in _names(entry) else None
        if earlier:
            earlier[2] = new
        else:
            entry.changes.append([field, old, new])


def record(obj, event='edit', changes=()):
    """
    Write an entry. `changes` is a list of [field, old, new], where the field is one of TRACKED or
    of _name(). A failure here never blocks the work itself.
    """
    visit = _visit.get()
    user = visit.user if visit else None
    model = obj._meta.model  # request.user is a lazy object, whose type() is not User
    key = (model, obj.pk)
    entry = visit.entries.get(key) if visit and event not in ('login', 'resend') else None
    try:
        with transaction.atomic():
            if entry is None:
                entry = ActivityLog(
                    author=user, author_name=(user.get_full_name() or user.username) if user else '',
                    content_type=ContentType.objects.get_for_model(model), object_id=obj.pk,
                    event=event, changes=[list(row) for row in changes])
            else:
                _merge(entry, event, changes)
            if event == 'delete' and user is not None and isinstance(obj, User) and obj.pk == user.pk:
                entry.author = None  # this account is being deleted
            entry.department_id = _department_id(obj, event, visit)
            entry.label = label_of(obj)[:255]
            entry.save()
    except Exception:
        logger.exception("Could not write the activity log for %s %s", model.__name__, obj.pk)
        return
    if visit and event not in ('login', 'resend'):
        visit.entries[key] = entry


def _values(obj):
    """The tracked fields as they would come from the database: a form gives '1000' for 1000."""
    values = {}
    for name in TRACKED[obj._meta.model]:
        field = obj._meta.get_field(name)
        value = getattr(obj, field.attname)
        values[name] = value if field.is_relation else field.to_python(value)
    return values


def _shown(model, name, value):
    """What is kept in the log: a name instead of the id of another object, nothing of a secret."""
    if name in SECRET or value in (None, ''):
        return None
    field = model._meta.get_field(name)
    if field.is_relation:
        other = field.related_model._base_manager.filter(pk=value).first()
        return str(other) if other else str(value)
    return plain_text(value) if model is SavedClause else value


def _compare(model, before, after):
    """(event, changes) between two results of _values(). '' and None are both "empty"."""
    event, changes = 'edit', []
    for name in TRACKED[model]:
        old, new = before.get(name), after.get(name)
        if (old or None) == (new or None):
            continue
        flag = FLAGS.get((model, name))
        if flag and flag[not new] != 'edit':
            event = flag[not new]
        else:
            changes.append([name, _shown(model, name, old), _shown(model, name, new)])
    return event, changes


def _remember(sender, instance, raw=False, **kwargs):
    if not raw and instance.pk is not None:
        names = list(TRACKED[sender])
        fields = kwargs.get('update_fields')
        if fields is None or set(fields) & set(names):
            instance._logged_before = sender._base_manager.filter(pk=instance.pk).values(*names).first()


def _saved(sender, instance, created, raw=False, update_fields=None, **kwargs):
    before = instance.__dict__.pop('_logged_before', None)
    if raw or (before is None and not created):
        return
    after = _values(instance)
    if update_fields is not None and not created:
        after = {name: value if name in update_fields else before[name] for name, value in after.items()}
    if created:
        # An empty field or a switched off flag says nothing about a new object.
        changes = [[name, None, _shown(sender, name, value)] for name, value in after.items()
                   if value and name not in SECRET]
        event = 'create'
    else:
        event, changes = _compare(sender, before, after)

    visit = _visit.get()
    if sender is User and visit and visit.user is None:
        # Django itself saves a stronger hash of the same password during a login.
        changes = [row for row in changes if row[0] != 'password']
    if sender is UserProfile:
        if visit and visit.user and visit.user.pk == instance.user_id:
            # Everybody switches between organisations all day long.
            changes = [row for row in changes if row[0] != 'department']
        event, instance = 'edit', instance.user
    if changes or event != 'edit':
        record(instance, event, changes)


def _deleted(sender, instance, **kwargs):
    changes = [[name, _shown(sender, name, value), None] for name, value in _values(instance).items()
               if value and name not in SECRET]
    if sender is UserProfile:
        record(instance.user, 'edit', changes)
    else:
        record(instance, 'delete', changes)


def _logged_in(sender, user, **kwargs):
    record(user, 'login')


def connect():
    for model in TRACKED:
        name = f'activity.{model.__name__}'
        pre_save.connect(_remember, sender=model, dispatch_uid=name)
        post_save.connect(_saved, sender=model, dispatch_uid=name)
        post_delete.connect(_deleted, sender=model, dispatch_uid=name)
    user_logged_in.connect(_logged_in, dispatch_uid='activity')


# --------------------------------------------------------------------------
# Contracts: the goods and the text, which a template has too
# --------------------------------------------------------------------------

def goods(rows):
    """Product rows of a contract or an agreement as text: 'Damas (oq): 2 × 1 000 000'."""
    return [f"{row.item.item_name or '—'}{f' ({row.note})' if row.note else ''}: {row.amount or 0} × "
            + f"{row.cost or 0:,}".replace(',', '\u00a0') for row in rows]


def goods_changes(before, after):
    gone, new = Counter(before) - Counter(after), Counter(after) - Counter(before)
    return [['goods', row, None] for row in gone.elements()] + [['goods', None, row] for row in new.elements()]


def text_changes(before, after):
    """What differs between two results of numbered_sections(): 'point 2' is a heading, 'point 2.1' a point."""
    def lines(sections):
        for section in sections:
            yield str(section['number']), section['header'] or ''
            for clause in section['clauses']:
                yield clause['number'], plain_text(clause['text'])

    old, new = list(lines(before)), list(lines(after))
    changes = []
    matcher = SequenceMatcher(None, [text for _number, text in old], [text for _number, text in new], autojunk=False)
    for tag, a, a_end, b, b_end in matcher.get_opcodes():
        if tag == 'equal':
            continue
        for index in range(max(a_end - a, b_end - b)):
            was = old[a + index] if a + index < a_end else None
            now = new[b + index] if b + index < b_end else None
            changes.append([f'point {(now or was)[0]}', was and was[1], now and now[1]])
    return changes or [['text', None, None]]  # only the formatting changed


def document_changes(before, after):
    """What differs between two Drafts of a contract or a template, see sections.py. Empty: nothing."""
    def titles(rows):
        return ', '.join(row['title'] for row in rows)

    old, new = plain_sections(before.sections), plain_sections(after.sections)
    changes = [] if old == new else text_changes(before.sections, numbered_sections(new))
    if before.columns != after.columns:
        changes.append(['columns', *(titles(draft.columns or standard_columns()) for draft in (before, after))])
    if before.parties != after.parties:
        both = [draft.parties or standard_parties() for draft in (before, after)]
        changes.append(['parties', *(f"{parties['heading']}: {titles(parties['lines'])}" for parties in both)])
    return changes


# --------------------------------------------------------------------------
# The log page
# --------------------------------------------------------------------------

def _names(entry):
    """The names of the fields of an entry. A profile is shown as a part of its user."""
    model = entry.content_type.model_class()
    return {**TRACKED[UserProfile], **TRACKED[User]} if model is User else TRACKED.get(model, {})


def _name(entry, field):
    kind, _space, number = field.partition(' ')
    if kind == 'point':
        return (gettext("%(number)s-band") if '.' in number else gettext("%(number)s-bo'lim")) % {'number': number}
    return _names(entry).get(field) or {
        'goods': _("Mahsulot"), 'text': _("Shartnoma matni"), 'departments': _("Tashkilotlari"),
        'columns': _("Jadval ustunlari"), 'parties': _("Tomonlar rekvizitlari"),
        'sms': 'SMS', 'email': 'Email', 'didox': 'Didox',
    }.get(field, field)


CHOICES = {
    'role': dict(UserProfile.ROLE_CHOICES),
    'category': dict(Department.DEPARTMENT_CATEGORY),
    'measurement': {'1': _("Dona"), '2': _("Litr")},
    'departments': {EVERYWHERE: _("Barcha tashkilotlar")},
    'picture': {kind.slug: kind.name for kind in PICTURES},
    'didox': dict(DidoxDocument.STATUS_CHOICES),
}


def shown_value(field, value):
    if isinstance(value, bool):
        return gettext("Ha") if value else gettext("Yo'q")
    if isinstance(value, int):
        return f"{value:,}".replace(',', '\u00a0')
    return CHOICES.get(field, {}).get(value, value)


def page_of(obj):
    """The page of an object, or None if there is none to open."""
    if isinstance(obj, ContractNew):
        return None if obj.deleted else reverse('contracts:detail', args=[obj.pk])
    if isinstance(obj, Agreement):
        return None if obj.deleted or obj.contract.deleted else reverse('contracts:additional', args=[obj.contract_id, obj.pk])
    if isinstance(obj, ContractTemplate):
        return reverse('contracts:template', args=[obj.department_id])
    pages = {Client_company: 'users:edit_client_company', Client_Person: 'users:edit_client_person',
             Mahsulot: 'products:edit', Department: 'users:edit_department'}
    if isinstance(obj, User):
        # Only another superuser may open the page of a superuser.
        return None if obj.is_superuser else reverse('panel:edit_user', args=[obj.pk])
    if isinstance(obj, DidoxAccount):
        return reverse('users:didox_account', args=[obj.department_id])
    if type(obj) in pages:
        return reverse(pages[type(obj)], args=[obj.pk])
    return reverse('users:didox') if isinstance(obj, DidoxSettings) else None


SHORT = 160  # characters of a change that is shown at once
SHOWN = 3    # changes that are shown at once


def describe(entries):
    """Adds what the page shows: who, kind, url, and the changes with the names of the fields."""
    entries = list(entries)
    kinds = {model: name for model, name in KINDS.values()}
    wanted = {}
    for entry in entries:
        wanted.setdefault(entry.content_type.model_class(), set()).add(entry.object_id)
    found = {}
    for model, ids in wanted.items():
        if model is not None:
            rows = model._base_manager.filter(pk__in=ids)
            if model is Agreement:
                rows = rows.select_related('contract').defer('contract__sections')
            elif model in (ContractNew, ContractTemplate):
                rows = rows.defer('sections')  # long, and only the address of the page is needed
            found[model] = {row.pk: row for row in rows}

    for entry in entries:
        model = entry.content_type.model_class()
        entry.kind = kinds.get(model, entry.content_type.name)
        entry.who = (entry.author and (entry.author.get_full_name() or entry.author.username)) or entry.author_name or gettext("Sayt o'zi")
        entry.url = page_of(found.get(model, {}).get(entry.object_id))
        lines = [{'name': _name(entry, field), 'old': shown_value(field, old), 'new': shown_value(field, new)}
                 for field, old, new in entry.changes]
        short = [line for line in lines if len(str(line['old'] or '')) + len(str(line['new'] or '')) <= SHORT][:SHOWN]
        # A new or a deleted object lists all its fields: too much to show at once.
        entry.lines = short if entry.event not in ('create', 'delete') else []
        entry.more = [line for line in lines if not any(line is shown for shown in entry.lines)]
        if entry.lines:
            entry.more_title = gettext("Yana %(count)s ta") % {'count': len(entry.more)}
        elif entry.event == 'edit' and len(entry.more) <= SHOWN:
            entry.more_title = ', '.join(str(line['name']) for line in entry.more)
        else:
            entry.more_title = gettext("Tafsilotlar")
    return entries
