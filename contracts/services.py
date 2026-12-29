"""Contract creation and editing, shared by the company, YATT and person forms."""
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy

from users.models import Client_company, Client_Person, Department
from users.saving import for_update
from . import activity
from .models import ContractItem, ContractNew
from .notifications import notify_contract_created
from .sections import template_of

COMPANY_FIELDS = [
    'client_name', 'address', 'account_number', 'bank_address',
    'mfo', 'phone_number', 'email', 'head_of_company',
]
PERSON_FIELDS = ['client_name', 'address', 'passport_number', 'phone_number', 'head_of_company', 'email']
NOTE_LENGTH = ContractItem._meta.get_field('note').max_length


BAD_ITEM = gettext_lazy("Har bir mahsulotning soni kamida 1 bo'lsin, narxi esa manfiy bo'lmasin.")


class GoodsError(ValueError):
    """The products of the form cannot be saved. The message is for the user."""


def _text(post, name):
    return (post.get(name) or '').strip()


def _by_pk(model, pk):
    return model.objects.filter(pk=pk).first() if pk and pk.isdecimal() else None


def parse_decimal(value):
    """'1 000 000' and '1,000,000' are both a million. Unreadable input is 0."""
    value = re.sub(r'\s', '', value or '')
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', value):
        value = value.replace(',', '')
    try:
        return Decimal(value) if re.fullmatch(r'[+-]?[\d.]+', value) else Decimal(0)  # no '1e999999999'
    except InvalidOperation:
        return Decimal(0)


def parse_items(post):
    """Return ([{item_id, cost, amount, note}], total) from the submitted rows."""
    rows, total = [], 0
    products = post.getlist('product[]')
    notes = post.getlist('note[]') or [''] * len(products)  # a form opened before the update has no notes
    for pid, cost_text, amount_text, note in zip(products, post.getlist('cost[]'), post.getlist('amount[]'), notes):
        if not pid.isdecimal():
            continue
        cost = int(parse_decimal(cost_text).to_integral_value(ROUND_HALF_UP))  # whole so'm, like the documents
        try:
            amount = int(re.sub(r'\s', '', amount_text))
        except ValueError:
            amount = 0
        rows.append({'item_id': int(pid), 'cost': cost, 'amount': amount, 'note': ' '.join(note.split())[:NOTE_LENGTH]})
        total += cost * amount
    return rows, total


def _parse_goods(post):
    rows, total = parse_items(post)
    if not rows:
        raise GoodsError(_("Shartnomaga kamida bitta mahsulot qo'shing."))
    if any(row['amount'] < 1 or row['cost'] < 0 for row in rows):
        raise GoodsError(BAD_ITEM)
    return rows, total


def _goods(contract):
    return contract.contract_items.select_related('item').order_by('pk')


def _save_items(contract, rows):
    ContractItem.objects.bulk_create([ContractItem(contract=contract, **row) for row in rows])


def upcoming_number(department, year):
    """The number that the department's next contract of this year gets."""
    if department.next_number and department.next_number_year == year:
        return department.next_number
    last_code = (
        ContractNew.objects.filter(partner=department, created_date__year=year)
        .order_by('-pk').values_list('code', flat=True).first()
    )
    return leading_number(last_code) + 1


def leading_number(code):
    """12 for '12' and '12-A', 0 without a number."""
    digits = re.match(r'\d+', code or '')
    return int(digits.group()) if digits else 0


def next_contract_code(department, year):
    """
    The number after the department's latest contract of this year. A new year
    has no contracts yet, so every department starts from 1 again by itself.
    A number set in the admin panel comes first, once.
    Call it inside a transaction: the department row is locked until commit, so
    two people creating a contract at the same moment cannot get the same number.
    """
    department = for_update(Department.objects).get(pk=department.pk)
    number = upcoming_number(department, year)
    if department.next_number:
        Department.objects.filter(pk=department.pk).update(next_number=None, next_number_year=None)
    return str(number)


def last_used_number(department, year):
    """The highest number of this year's contracts, without the deleted ones. 0 when there are none."""
    codes = ContractNew.objects.filter(partner=department, created_date__year=year, deleted=False)
    return max((leading_number(code) for code in codes.values_list('code', flat=True)), default=0)


def save_company_client(post, is_yatt=False):
    """Find the company or YATT the form describes and update it, or create it."""
    tin = _text(post, 'tin_number') or None
    pinfl = _text(post, 'pinfl_number') if is_yatt else ''

    client = _by_pk(Client_company, post.get('client_id'))
    if client:
        # The hidden id can be left over from an earlier lookup. If the number
        # on the form belongs to someone else, never overwrite this client.
        if is_yatt and pinfl and client.pinfl_number_if_yatt:
            same = pinfl == client.pinfl_number_if_yatt
        else:
            same = not tin or not client.tin_number or tin == client.tin_number
        if not same:
            client = None
    if client is None and pinfl:
        client = Client_company.objects.filter(pinfl_number_if_yatt=pinfl).first()
    if client is None and tin:
        client = Client_company.objects.filter(tin_number=tin).first()
    if client is None:
        client = Client_company()

    for field in COMPANY_FIELDS:
        setattr(client, field, _text(post, field))
    client.tin_number = tin
    client.verified = post.get('verified', 'false').lower() == 'true'
    if is_yatt:
        client.pinfl_number_if_yatt = pinfl or client.pinfl_number_if_yatt
        client.passport_series_number_if_yatt = (
            _text(post, 'passport_series') or client.passport_series_number_if_yatt
        )
    client.save()
    return client


def get_or_create_person_client(post):
    pinfl = _text(post, 'pinfl_number')
    tin = _text(post, 'tin_number') or None

    person = _by_pk(Client_Person, post.get('person_id'))
    if person and pinfl and person.pinfl != pinfl:
        person = None  # id left over from an earlier lookup
    if person is None and pinfl:
        person = Client_Person.objects.filter(pinfl=pinfl).first()
    if person is None and tin:
        person = Client_Person.objects.filter(tin_number=tin).first()
    if person is None:
        return Client_Person.objects.create(
            tin_number=tin, pinfl=pinfl, verified=post.get('verified', 'false').lower() == 'true',
            **{field: _text(post, field) for field in PERSON_FIELDS})

    # The message goes to the phone and the e-mail typed now. An empty field keeps what is known.
    typed = {field: _text(post, field) for field in PERSON_FIELDS} | {'tin_number': tin}
    changed = {field: value for field, value in typed.items() if value and value != getattr(person, field)}
    if changed:
        for field, value in changed.items():
            setattr(person, field, value)
        person.save(update_fields=[*changed, 'updated_at'])
    return person


def create_contract(user, department, post, kind):
    """
    Save the client, contract and items in one transaction and queue the e-mail
    and SMS. No network call happens here.
    """
    rows, total = _parse_goods(post)
    today = timezone.localdate()
    with transaction.atomic():
        # First, because it locks the department. Whatever is saved here points to the department, and in MariaDB two
        # people who have both saved something would then wait for each other.
        code = next_contract_code(department, today.year)
        if kind == 'person':
            client = {'client_person': get_or_create_person_client(post)}
        else:
            client = {'client_company': save_company_client(post, is_yatt=kind == 'yatt')}
        template = template_of(department)
        contract = ContractNew.objects.create(
            author=user,
            partner=department,
            manager=_text(post, 'manager'),
            is_public=post.get('is_public') == 'true',
            created_date=today,
            code=code,
            summ=total,
            sections=template.sections,
            columns=template.columns,
            parties=template.parties,
            **client,
        )
        _save_items(contract, rows)
        activity.record(contract, changes=activity.goods_changes([], activity.goods(_goods(contract))))
        notify_contract_created(contract)
    return contract


def update_contract(department, contract, post, kind):
    """Save the client and the items. The contract keeps its department and number, whichever department is chosen."""
    rows, total = _parse_goods(post)
    with transaction.atomic():
        if kind == 'person':
            contract.client_person = _by_pk(Client_Person, post.get('person_id')) or contract.client_person
        else:
            contract.client_company = _by_pk(Client_company, post.get('client_id')) or contract.client_company
        contract.manager = _text(post, 'manager')
        if contract.partner is None:  # its department was deleted
            contract.partner = department
        contract.summ = total
        contract.save()
        before = activity.goods(_goods(contract))
        contract.contract_items.all().delete()
        _save_items(contract, rows)
        changes = activity.goods_changes(before, activity.goods(_goods(contract)))
        if changes:
            activity.record(contract, changes=changes)
    return contract
