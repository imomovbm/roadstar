"""
What the start page looks for by itself: failures of the site, and work that somebody should look at.
Every check is a function that gives (how many, the rows to show, where the rest is) or None when all is well.
"""
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy

from contracts import activity, checks as settings_checks
from contracts.models import ActivityLog, Agreement, ContractNew, DidoxDocument, Notification
from roadstar_project.language import translate_stored
from users.models import DidoxAccount, DidoxSettings
from users.templatetags.ui import money
from .base import address_of, list_address, moment, night_hours
from .models import FailedSignIn, SiteError
from .site import site

logger = logging.getLogger(__name__)

ROWS = 10             # shown of each finding
DAYS = 30             # how far back work is looked through
TOO_LONG = timedelta(hours=1)  # a message is normally sent within seconds
GUESSES = 5           # refused passwords of one login within a week
MUCH_LOWER = .8       # of the sum before
FORGOTTEN = timedelta(days=90)
FIRST_PRODUCT = 1     # not a real product, left out of every document, see README.md

BAD, WARN, INFO = 'bad', 'warn', 'info'
_checks = []


@dataclass
class Check:
    key: str
    group: str    # 'bugs' or 'misuse'
    level: str
    title: str
    hint: str     # what it means, and what to do
    find: Callable


def check(group, level, title, hint):
    def add(find):
        _checks.append(Check(find.__name__, group, level, title, hint, find))
        return find
    return add


def _since(days=DAYS):
    return timezone.now() - timedelta(days=days)


def _row(title, note='', address=None, look=True):
    return {'title': title, 'note': note, 'address': address, 'look': look}


def _of(obj, note=''):
    return _row(site.get_model_admin(obj._meta.model).title_of(obj), note, address_of(obj))


def _contracts(**conditions):
    return ContractNew.objects.filter(deleted=False, **conditions).select_related(
        'client_company', 'client_person', 'partner', 'goods_agreement').defer('sections', 'columns', 'parties').order_by('-pk')


def _list(rows, note, address=None):
    """The answer of a check for a query: `note` makes the small text of a row."""
    count = rows.count()
    return count and (count, [_of(row, note(row)) for row in rows[:ROWS]], address)


# --------------------------------------------------------------------------
# Failures
# --------------------------------------------------------------------------

@check('bugs', BAD, gettext_lazy("Sayt xatolari"),
       gettext_lazy("Sahifa ochilmagan yoki kodda xato bo'lgan. Xatoni ochib, matnini nusxalang va dasturchiga yuboring."))
def errors():
    return _list(SiteError.objects.filter(solved_at=None).order_by('-last_at'),
                 lambda row: f'{row.count} × {moment(row.last_at)}', list_address(SiteError, state='open'))


@check('bugs', BAD, gettext_lazy("Server sozlamalari"),
       gettext_lazy("Serverdagi .env faylini to'g'rilang va saytni qayta ishga tushiring. Tartibi DEPLOY.md da."))
def server_settings():
    rows = []
    if settings.DEBUG:
        rows.append(_row('DEBUG=True', _("Xato sahifalari kod va sozlamalarni begonalarga ko'rsatadi")))
    if not settings.NOTIFICATIONS_BACKGROUND:
        rows.append(_row('NOTIFICATIONS_BACKGROUND=False', _("Email va SMS o'zi yuborilmaydi")))
    rows += [_row(name, _("Kiritilmagan")) for name in settings_checks.EFFECTS if not getattr(settings, name)]
    return rows and (len(rows), rows, None)


@check('bugs', BAD, gettext_lazy("Mijozga yetib bormagan xabarlar"),
       gettext_lazy("Sayt barcha urinishlarni tugatgan. Sababini ko'ring, shartnoma sahifasidan qayta yuboring yoki o'qilgan deb belgilang."))
def failed_messages():
    rows = Notification.objects.filter(Notification.UNREAD).select_related(
        'contract__client_company', 'contract__client_person').order_by('-pk')
    return _list(rows, lambda row: translate_stored(row.last_error) or moment(row.created_at), list_address(Notification, read='no'))


@check('bugs', BAD, gettext_lazy("Navbatda qolib ketgan xabarlar"),
       gettext_lazy("Bir soatdan beri yuborilmagan. Odatda bu fon jarayoni to'xtaganini bildiradi: saytni qayta ishga tushiring."))
def stuck_messages():
    long_ago = timezone.now() - TOO_LONG
    rows = Notification.objects.filter(
        Q(status=Notification.PENDING, next_attempt_at__lt=long_ago) | Q(status=Notification.SENDING, locked_at__lt=long_ago),
        contract__deleted=False).order_by('-pk')
    return _list(rows, lambda row: moment(row.created_at), list_address(Notification, status__exact=Notification.PENDING))


@check('bugs', BAD, gettext_lazy("Bir xil raqamli shartnomalar"),
       gettext_lazy("Bitta tashkilotda, bitta yilda bir raqam ikki marta ishlatilgan. Birining raqamini shu yerda o'zgartiring."))
def same_numbers():
    twice = list(ContractNew.objects.filter(deleted=False).exclude(code=None).exclude(code='').values(
        'partner', 'partner__department_name', 'code', 'created_date__year').annotate(
        times=Count('pk'), last=Max('pk')).filter(times__gt=1).order_by('-last'))
    return twice and (len(twice), [_row(
        f"№ {row['code']}, {row['partner__department_name'] or '—'}", _("%(year)s-yil, %(count)s marta") % {
            'year': row['created_date__year'], 'count': row['times']},
        list_address(ContractNew, code__exact=row['code'], **({'partner__id__exact': row['partner']} if row['partner'] else {})), look=False)
        for row in twice[:ROWS]], None)


@check('bugs', WARN, gettext_lazy("Mijozi yoki tashkiloti yo'q shartnomalar"),
       gettext_lazy("Mijoz yoki tashkilot keyinchalik o'chirilgan. Shartnomani ochib, kerakligini tanlang."))
def nobody():
    rows = _contracts().filter(Q(client_company=None, client_person=None) | Q(partner=None))
    return _list(rows, lambda row: moment(row.created_date))


def _with_goods_sum(rows, items):
    """`goods`: the sum of the product rows, `real_goods`: the same without the product that is left out of documents."""
    total = Sum(F(f'{items}__cost') * F(f'{items}__amount'), filter=Q(**{f'{items}__deleted': False}))
    kept = Sum(F(f'{items}__cost') * F(f'{items}__amount'), filter=Q(**{f'{items}__deleted': False}) & ~Q(**{f'{items}__item': FIRST_PRODUCT}))
    return rows.annotate(goods=Coalesce(total, 0), real_goods=Coalesce(kept, 0), sum=Coalesce('summ', 0))


@check('bugs', WARN, gettext_lazy("Mahsuloti yo'q shartnomalar"),
       gettext_lazy("Hujjatdagi jadval bo'sh chiqadi. Shartnomani saytda ochib, mahsulotini kiriting."))
def no_goods():
    rows = _contracts().annotate(rows=Count('contract_items', filter=Q(contract_items__deleted=False))).filter(rows=0)
    return _list(rows, lambda row: moment(row.created_date))


@check('bugs', WARN, gettext_lazy("Summasi mahsulotlariga to'g'ri kelmaydi"),
       gettext_lazy("Shartnoma summasi jadvaldagi narx va sonlardan chiqadigan summadan farq qiladi."))
def wrong_sums():
    found = []
    for rows, items in ((_contracts(), 'contract_items'),
                        (Agreement.objects.filter(deleted=False, contract__deleted=False, summ__isnull=False).select_related(
                            'contract__client_company', 'contract__client_person').order_by('-pk'), 'items')):
        rows = _with_goods_sum(rows, items).exclude(sum=F('goods')).exclude(sum=F('real_goods')).exclude(goods=0)
        found += [_of(row, _("%(sum)s o'rniga %(goods)s") % {'sum': money(row.sum), 'goods': money(row.real_goods)}) for row in rows]
    return found and (len(found), found[:ROWS], None)


@check('bugs', WARN, gettext_lazy("Didox xatolari"),
       gettext_lazy("Didox shartnomani yoki kirish ma'lumotlarini qabul qilmagan."))
def didox_errors():
    documents = DidoxDocument.objects.exclude(last_error='').filter(contract__deleted=False).select_related(
        'contract__client_company', 'contract__client_person').order_by('-pk')
    logins = [row for model in (DidoxSettings, DidoxAccount) for row in model.objects.filter(enabled=True).exclude(last_error='')]
    count = documents.count() + len(logins)
    return count and (count, [_of(row, translate_stored(row.last_error)) for row in [*logins, *documents[:ROWS]]][:ROWS],
                      list_address(DidoxDocument, error='yes'))


# --------------------------------------------------------------------------
# Work that somebody should look at
# --------------------------------------------------------------------------

def _log(**conditions):
    return ActivityLog.objects.filter(created_at__gte=_since(), **conditions).select_related('author', 'content_type').order_by('-pk')


def _entries(entries, note=None, address=None):
    """The answer of a check for entries of the log that are already loaded."""
    return entries and (len(entries), [
        _row(f'{row.kind}: {row.label or "—"}', note(row) if note else f'{row.who}, {moment(row.created_at)}', address_of(row))
        for row in activity.describe(entries[:ROWS])], address)


@check('misuse', BAD, gettext_lazy("Parolni topishga urinishlar"),
       gettext_lazy("Bir hafta ichida bitta loginga ko'p marta noto'g'ri parol kiritilgan. Xodimdan so'rang, kerak bo'lsa parolini almashtiring."))
def password_guesses():
    logins = list(FailedSignIn.objects.filter(last_at__gte=_since(7)).values('login').annotate(
        times=Sum('count'), last=Max('last_at')).filter(times__gte=GUESSES).order_by('-times'))
    return logins and (len(logins), [_row(row['login'] or '—', _("%(count)s marta, oxirgisi %(time)s") % {
        'count': row['times'], 'time': moment(row['last'])}, list_address(FailedSignIn, login__exact=row['login']), look=False)
        for row in logins[:ROWS]], list_address(FailedSignIn, last_at='7'))


@check('misuse', BAD, gettext_lazy("Parol va huquqlar o'zgargan"),
       gettext_lazy("30 kun ichida kimdir foydalanuvchi qo'shgan, o'chirgan yoki uning paroli, roli, tashkilotlarini o'zgartirgan."))
def rights_changed():
    important = {'password', 'role', 'departments', 'is_active', 'is_superuser'}
    users = ContentType.objects.get_for_model(User)
    entries = [row for row in _log(content_type=users).exclude(event='login')
               if row.event in ('create', 'delete') or important & {change[0] for change in row.changes}]
    return _entries(entries, address=list_address(ActivityLog, kind='user', created_at='30'))


@check('misuse', WARN, gettext_lazy("Summasi keskin kamaytirilgan shartnomalar"),
       gettext_lazy("30 kun ichida shartnoma summasi 20% yoki undan ko'proqqa tushirilgan."))
def lowered_sums():
    entries, sums = [], {}
    for row in _log(content_type=ContentType.objects.get_for_model(ContractNew), event='edit'):
        old, new = next((change[1:] for change in row.changes if change[0] == 'summ'), (None, None))
        new = new or 0
        if isinstance(old, int) and isinstance(new, int) and new <= old * MUCH_LOWER:
            entries.append(row)
            sums[row.pk] = old, new
    return _entries(entries, lambda row: f'{money(sums[row.pk][0])} → {money(sums[row.pk][1])}, {row.who}',
                    list_address(ActivityLog, kind='contract', event__exact='edit', created_at='30'))


@check('misuse', WARN, gettext_lazy("O'chirilgan shartnomalar"),
       gettext_lazy("30 kun ichida o'chirilgan. Shartnomalar ro'yxatida «O'chirilgan» holatini tanlab, qaytarish mumkin."))
def deleted_contracts():
    return _entries(list(_log(content_type=ContentType.objects.get_for_model(ContractNew), event='delete')),
                    address=list_address(ContractNew, state='deleted'))


@check('misuse', WARN, gettext_lazy("Yopilgandan keyin bekor qilingan"),
       gettext_lazy("Savdo tugagan deb belgilangan shartnoma 30 kun ichida bekor qilingan."))
def canceled_after_closing():
    return _list(_contracts(done_deal=True, canceled=True, updated_at__gte=_since()),
                 lambda row: f'{money(row.current_summ)}, {moment(row.updated_at)}')


@check('misuse', INFO, gettext_lazy("Tundagi ish"),
       gettext_lazy("30 kun ichida soat 22:00 dan 06:00 gacha qilingan ishlar, xodimlar bo'yicha."))
def night_work():
    people = list(ActivityLog.objects.filter(night_hours('created_at', DAYS), author__isnull=False).values('author').annotate(
        times=Count('pk'), last=Max('created_at')).order_by('-times'))
    names = User.objects.in_bulk([row['author'] for row in people[:ROWS]])
    return people and (sum(row['times'] for row in people), [_row(
        names[row['author']].get_full_name() or names[row['author']].username,
        _("%(count)s ta harakat, oxirgisi %(time)s") % {'count': row['times'], 'time': moment(row['last'])},
        list_address(ActivityLog, created_at='night', author__id__exact=row['author']), look=False) for row in people[:ROWS]],
        list_address(ActivityLog, created_at='night'))


@check('misuse', INFO, gettext_lazy("Ishlatilmayotgan hisoblar"),
       gettext_lazy("90 kundan beri hech kim kirmagan, lekin hisob ochiq. Xodim ishdan ketgan bo'lsa, uni bloklang."))
def forgotten_accounts():
    long_ago = timezone.now() - FORGOTTEN
    rows = User.objects.filter(is_active=True, date_joined__lt=long_ago).filter(
        Q(last_login__lt=long_ago) | Q(last_login=None)).order_by('last_login', 'pk')
    return _list(rows, lambda row: moment(row.last_login) if row.last_login else _("hech qachon kirmagan"))


# --------------------------------------------------------------------------

def look():
    """(findings, checks that found nothing)"""
    found, fine = [], []
    for one in _checks:
        try:
            result = one.find()
        except Exception:  # the others still count, and this one is a finding too: see recording.py
            logger.exception("The check %s failed", one.key)
            continue
        if not result:
            fine.append(one)
            continue
        count, rows, address = result
        found.append({
            'key': one.key, 'group': one.group, 'level': one.level, 'title': one.title, 'hint': one.hint,
            'count': count, 'rows': rows, 'more': count > len(rows), 'address': address,
            # Changes with every new case: "seen" in the browser is about this one only.
            'mark': f"{count}-{rows[0]['title']}-{rows[0]['note']}",
        })
    return found, fine
