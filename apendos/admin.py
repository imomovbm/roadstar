"""The lists of the panel. How they work is in base.py, the menu is at the end."""
from django import forms
from django.contrib import admin, messages
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.text import capfirst
from django.utils.translation import gettext as _, gettext_lazy, pgettext_lazy

from contracts import activity
from contracts.didox_documents import document_of, is_locked
from contracts.models import (
    ActivityLog, Agreement, ContractNew, ContractTemplate, DidoxDocument, Notification, SavedClause,
)
from products import kinds
from products.models import Mahsulot
from roadstar_project.language import translate_stored
from users.decorators import is_superadmin
from users.models import Client_company, Client_Person, Department, DidoxAccount, DidoxSettings
from users.templatetags.ui import client_kind, money
from users.views import site_email
from .base import Records, link, list_address, moment, one_of, table, when
from .models import FailedSignIn, SiteError
from .site import site

ROWS = 20  # of a table beside a record


def state(look, text):
    """A coloured label. The looks are in static/roadstar/css/app.css."""
    return format_html('<span class="state {}">{}</span>', look, text)


def pre(text):
    return format_html('<pre class="long-text">{}</pre>', text) if text else None


# --------------------------------------------------------------------------
# Contracts
# --------------------------------------------------------------------------

def number_taken(contract):
    """Another contract that has this number in the same organisation and year."""
    return contract.partner_id and contract.code and ContractNew.objects.filter(
        partner=contract.partner_id, code=contract.code, created_date__year=contract.created_date.year, deleted=False,
    ).exclude(pk=contract.pk).exists()


DELETED = pgettext_lazy("shartnoma", "O'chirilgan")  # without the context it is a switch that is off
NUMBER_TAKEN = gettext_lazy("Bu tashkilotda shu yil bunday raqamli shartnoma bor.")


class ContractForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        contract = self.instance
        contract.code, contract.partner = data.get('code'), data.get('partner')
        if not data.get('deleted') and number_taken(contract):
            self.add_error('code', NUMBER_TAKEN)
        if data.get('client_company') and data.get('client_person'):
            self.add_error('client_person', _("Mijoz bitta bo'lsin: tashkilot yoki jismoniy shaxs."))
        return data


@admin.register(ContractNew, site=site)
class ContractAdmin(Records):
    form = ContractForm
    names = {'client_company': gettext_lazy("Mijoz: yuridik shaxs yoki YATT"), 'client_person': gettext_lazy("Mijoz: jismoniy shaxs"),
             'deleted': DELETED}
    list_display = ['number', 'client', 'partner', 'created_date', 'state', 'sum', 'author']
    list_filter = [
        one_of('state', gettext_lazy("Holati"), [
            *((key, ContractNew.STATUS_LABELS[key], Q(deleted=False) & condition) for key, condition in ContractNew.STATUS_FILTERS.items()),
            ('deleted', DELETED, Q(deleted=True)),
        ]),
        'partner', 'author', when('created_date'),
    ]
    search_fields = ['code', 'client_company__client_name', 'client_company__tin_number', 'client_person__client_name',
                     'client_person__pinfl', 'manager']
    ordering = ['-pk']
    fields = ['code', 'partner', 'client_company', 'client_person', 'manager', 'done_deal', 'canceled', 'is_public', 'deleted']
    facts = ['state', 'sum', 'signed_sum', 'author', 'created_date', 'updated_at']
    autocomplete_fields = ['client_company', 'client_person']
    actions = ['restore']

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'client_company', 'client_person', 'partner', 'author', 'goods_agreement').defer('sections', 'columns', 'parties')

    def note_of(self, obj):
        return str(DELETED) if obj.deleted else str(obj.status_label)

    def why_locked(self, request, obj):
        return _("Bu matn Didox orqali mijozga yuborilgan. Bu yerda o'zgartirilsa, bir raqamli ikki xil shartnoma bo'lib qoladi.") if is_locked(obj) else ''

    def may_delete(self, obj):
        document = document_of(obj)
        return obj.deleted and not (document and document.status in DidoxDocument.WITH_CLIENT)  # first the usual way, on the site

    def actions_for(self, obj):
        return ['restore'] if obj.deleted else []

    @admin.display(description=gettext_lazy("Raqami"), ordering='pk')
    def number(self, obj):
        return format_html('<span class="plate"><i>№</i><b>{}</b></span>', obj.code or '—')

    @admin.display(description=gettext_lazy("Mijoz"))
    def client(self, obj):
        client = obj.get_client()
        return format_html('<span class="with-icon">{}{}</span>', client_kind(client), client.client_name or '—') if client else None

    @admin.display(description=gettext_lazy("Holati"))
    def state(self, obj):
        return state('state-off', DELETED) if obj.deleted else state(f'state-{obj.status}', obj.status_label)

    @admin.display(description=gettext_lazy("Summa, so'm"), ordering=ContractNew.CURRENT_SUMM)
    def sum(self, obj):
        return money(obj.current_summ)

    @admin.display(description=gettext_lazy("Kelishuvlardan oldingi summa"))
    def signed_sum(self, obj):
        return money(obj.summ) if obj.goods_agreement else None

    def related(self, obj):
        goods = [[row.item.item_name, row.amount, money(row.cost), money((row.cost or 0) * (row.amount or 0))]
                 for row in obj.contract_items.filter(deleted=False).select_related('item').order_by('pk')]
        agreements = [[link(row), moment(row.created_date), money(row.summ) if row.changes_goods else None,
                       str(DELETED) if row.deleted else None] for row in obj.agreement.select_related('contract').order_by('pk')]
        sent = [[link(row), moment(row.created_at), row.get_status_display(), translate_stored(row.last_error)]
                for row in obj.notifications.order_by('-pk')[:ROWS]]
        return [
            table(_("Mahsulotlar"), [_("Nomi"), _("Soni"), _("Narxi"), _("Summa")], goods),
            table(_("Qo'shimcha kelishuvlar"), [_("Raqami"), _("Sana"), _("Yangi summa"), ''], agreements),
            table(_("Xabarlar"), [_("Kimga"), _("Vaqti"), _("Holati"), _("Xato")], sent),
        ]

    @admin.action(description=gettext_lazy("O'chirilganini qaytarish"))
    def restore(self, request, queryset):
        done = 0
        for contract in queryset.filter(deleted=True):
            if number_taken(contract):
                messages.warning(request, f'{self.title_of(contract)}: {NUMBER_TAKEN}')
                continue
            contract.deleted = False
            contract.save(update_fields=['deleted'])
            done += 1
        messages.success(request, _("Qaytarilgan shartnomalar: %(count)s.") % {'count': done})


class PartOfContract(Records):
    """Changed on the site only, where the contract follows. Goes away for good together with its contract."""

    def may_delete(self, obj):
        return obj.contract.deleted


@admin.register(Agreement, site=site)
class AgreementAdmin(PartOfContract):
    names = {'deleted': DELETED}
    list_display = ['number', 'contract', 'created_date', 'new_sum', 'is_public', 'deleted']
    list_filter = ['deleted', when('created_date')]
    list_select_related = ['contract__client_company', 'contract__client_person']
    search_fields = ['contract__code', 'contract__client_company__client_name', 'contract__client_person__client_name']
    ordering = ['-pk']
    facts = ['contract', 'created_date', 'new_sum', 'is_public', 'deleted']

    @admin.display(description=gettext_lazy("Raqami"), ordering='pk')
    def number(self, obj):
        return f'№ {obj.contract.code} / {obj.code}'

    @admin.display(description=gettext_lazy("Yangi summa"), ordering='summ')
    def new_sum(self, obj):
        return money(obj.summ) if obj.changes_goods else None

    def related(self, obj):
        goods = [[row.item.item_name, row.amount, money(row.cost)] for row in obj.items.filter(deleted=False).select_related('item')]
        points = [[row.paragraph_number, activity.plain_text(row.paragraph_text)] for row in obj.agreement_contexts.filter(deleted=False)]
        return [table(_("Mahsulotlar"), [_("Nomi"), _("Soni"), _("Narxi")], goods), table(_("Bandlar"), [_("Raqami"), _("Matn")], points)]


@admin.register(Notification, site=site)
class MessageAdmin(PartOfContract):
    list_display = ['created_at', 'channel', 'recipient', 'contract', 'state', 'why', 'attempts']
    list_filter = ['status', 'channel', one_of('read', gettext_lazy("O'qilgan"), [
        ('no', gettext_lazy("Yetib bormagan va o'qilmagan"), Notification.UNREAD)]), when('created_at')]
    list_select_related = ['contract__client_company', 'contract__client_person']
    search_fields = ['recipient', 'body', 'contract__code', 'contract__client_company__client_name', 'contract__client_person__client_name']
    ordering = ['-pk']
    facts = ['state', 'why', 'channel', 'recipient', 'contract', 'attempts', 'created_at', 'sent_at', 'next_attempt_at', 'read_at',
             'read_by', 'subject', 'message']
    long = ['message']
    actions = ['mark_read']

    def title_of(self, obj):
        return f'{obj.get_channel_display()} {obj.recipient}'

    def note_of(self, obj):
        return capfirst(obj.get_status_display())

    def actions_for(self, obj):
        return ['mark_read'] if obj.status == Notification.FAILED and not obj.read_at else []

    @admin.display(description=gettext_lazy("Holati"), ordering='status')
    def state(self, obj):
        return state(f'state-{obj.status}', self.note_of(obj))

    @admin.display(description=gettext_lazy("Xato"))
    def why(self, obj):
        return translate_stored(obj.last_error)

    @admin.display(description=gettext_lazy("Matn"))
    def message(self, obj):
        return pre(obj.body)

    @admin.action(description=gettext_lazy("O'qilgan deb belgilash"))
    def mark_read(self, request, queryset):
        done = queryset.filter(Notification.UNREAD).values_list('pk', flat=True)
        count = Notification.objects.filter(pk__in=list(done)).update(read_at=timezone.now(), read_by=request.user)
        messages.success(request, _("O'qilgan deb belgilandi: %(count)s.") % {'count': count})


@admin.register(DidoxDocument, site=site)
class DidoxDocumentAdmin(PartOfContract):
    list_display = ['contract', 'state', 'sent_at', 'sent_by', 'checked_at', 'last_error']
    list_filter = ['status', one_of('error', gettext_lazy("Xato"), [('yes', gettext_lazy("Xatosi bor"), ~Q(last_error=''))]), when('sent_at')]
    list_select_related = ['contract__client_company', 'contract__client_person', 'sent_by']
    search_fields = ['doc_id', 'contract__code', 'contract__client_company__client_name', 'contract__client_person__client_name']
    ordering = ['-pk']
    facts = ['contract', 'state', 'last_error', 'comment', 'doc_id', 'sent_by', 'sent_at', 'checked_at']

    def title_of(self, obj):
        return f'Didox: {activity.label_of(obj.contract)}'

    @admin.display(description=gettext_lazy("Holati"), ordering='status')
    def state(self, obj):
        return capfirst(obj.get_status_display()) if obj.status else _("Yuborilmagan")


@admin.register(ContractTemplate, site=site)
class TemplateAdmin(Records):
    list_display = ['department', 'points', 'updated_at']
    list_select_related = ['department']
    facts = ['department', 'points', 'updated_at', 'text']
    long = ['text']

    @admin.display(description=gettext_lazy("Bandlar soni"))
    def points(self, obj):
        return sum(len(section['clauses']) for section in obj.sections)

    @admin.display(description=gettext_lazy("Matn"))
    def text(self, obj):
        return pre('\n\n'.join('\n'.join([section['header'] or '', *(activity.plain_text(clause['text']) for clause in section['clauses'])])
                               for section in obj.sections))


@admin.register(SavedClause, site=site)
class ClauseAdmin(Records):
    list_display = ['name', 'author', 'created_at']
    list_select_related = ['author']
    search_fields = ['text']
    ordering = ['-pk']
    facts = ['author', 'created_at', 'whole']
    long = ['whole']

    def title_of(self, obj):
        return activity.label_of(obj)[:80]

    def may_delete(self, obj):
        return True

    @admin.display(description=gettext_lazy("Matn"))
    def name(self, obj):
        return self.title_of(obj)

    @admin.display(description=gettext_lazy("Matn"))
    def whole(self, obj):
        return pre(activity.label_of(obj))


# --------------------------------------------------------------------------
# Clients, products, organisations, people
# --------------------------------------------------------------------------

class ClientAdmin(Records):
    ordering = ['-pk']
    may_add = True
    facts = ['created_at', 'updated_at']
    contracts = ''  # the name of its contracts

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(contract_count=Count(self.contracts))

    def note_of(self, obj):
        return obj.phone_number or ''

    def may_delete(self, obj):
        return not getattr(obj, self.contracts).exists()  # its contracts would lose their client

    @admin.display(description=gettext_lazy("Shartnomalar"), ordering='contract_count')
    def contract_total(self, obj):
        return obj.contract_count

    def related(self, obj):
        rows = getattr(obj, self.contracts).select_related('partner', 'goods_agreement', 'client_company', 'client_person').defer('sections')
        field = getattr(obj, self.contracts).field.name
        return [table(
            _("Shartnomalar"), [_("Raqami"), _("Sana"), _("Tashkilot"), _("Summa")],
            [[link(row), moment(row.created_date), str(row.partner or '—'), money(row.current_summ)] for row in rows.order_by('-pk')[:ROWS]],
            list_address(ContractNew, **{f'{field}__id__exact': obj.pk}))]


@admin.register(Client_company, site=site)
class CompanyAdmin(ClientAdmin):
    contracts = 'contracts_as_company'
    list_display = ['name', 'tin_number', 'pinfl_number_if_yatt', 'phone_number', 'contract_total', 'verified', 'created_at']
    list_filter = [one_of('kind', gettext_lazy("Turi"), [
        ('company', gettext_lazy("Yuridik shaxs"), Q(pinfl_number_if_yatt=None) | Q(pinfl_number_if_yatt='')),
        ('yatt', gettext_lazy("YATT"), Q(pinfl_number_if_yatt__gt='')),
    ]), 'verified', when('created_at')]
    search_fields = ['client_name', 'tin_number', 'pinfl_number_if_yatt', 'phone_number', 'email', 'head_of_company']
    fields = ['client_name', 'tin_number', 'pinfl_number_if_yatt', 'passport_series_number_if_yatt', 'address', 'head_of_company',
              'phone_number', 'email', 'account_number', 'mfo', 'bank_address', 'verified']

    @admin.display(description=gettext_lazy("Nomi"), ordering='client_name')
    def name(self, obj):
        return format_html('<span class="with-icon">{}{}</span>', client_kind(obj), obj.client_name or '—')


@admin.register(Client_Person, site=site)
class PersonAdmin(ClientAdmin):
    contracts = 'contracts_as_person'
    list_display = ['client_name', 'pinfl', 'passport_number', 'phone_number', 'contract_total', 'verified', 'created_at']
    list_filter = ['verified', when('created_at')]
    search_fields = ['client_name', 'pinfl', 'passport_number', 'tin_number', 'phone_number', 'email']
    fields = ['client_name', 'pinfl', 'passport_number', 'tin_number', 'address', 'phone_number', 'email', 'verified']


@admin.register(Mahsulot, site=site)
class ProductAdmin(Records):
    list_display = ['item_name', 'code', 'category', 'default_cost', 'measurement', 'deleted', 'updated_at']
    list_filter = [one_of('category', gettext_lazy("Turi"), [(key, name, Q(category=key)) for key, name in Department.DEPARTMENT_CATEGORY]),
                   'deleted']
    search_fields = ['item_name', 'code', 'cypher_code']
    ordering = ['-pk']
    fields = ['item_name', 'code', 'cypher_code', 'category', 'measurement', 'default_cost', 'picture', 'deleted']
    facts = ['created_at', 'updated_at']
    choices = {'category': Department.DEPARTMENT_CATEGORY, 'measurement': list(activity.CHOICES['measurement'].items()),
               'picture': [(kind.slug, kind.name) for kind in kinds.KINDS]}
    may_add = True

    def note_of(self, obj):
        return _("Arxiv") if obj.deleted else ''

    def may_delete(self, obj):
        # Its rows would disappear from the contracts. The first product is left out of every document, see README.md.
        return obj.pk != 1 and not obj.contractitem_set.exists() and not obj.agreementitem_set.exists()

    def related(self, obj):
        rows = (obj.contractitem_set.filter(deleted=False).order_by('-pk')
                .select_related('contract__client_company', 'contract__client_person').defer('contract__sections')[:ROWS])
        return [table(_("Shartnomalar"), [_("Raqami"), _("Sana"), _("Soni"), _("Narxi")],
                      [[link(row.contract), moment(row.contract.created_date), row.amount, money(row.cost)] for row in rows])]


@admin.register(Department, site=site)
class DepartmentAdmin(Records):
    list_display = ['department_name', 'tin_number', 'category', 'phone_number', 'contract_total', 'mail']
    search_fields = ['department_name', 'tin_number']
    ordering = ['department_name']
    fields = ['department_name', 'tin_number', 'category', 'address', 'head_of_company', 'phone_number', 'account_number', 'mfo', 'bank_address']
    facts = ['mail', 'contract_total', 'created_at', 'updated_at']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(contract_count=Count('contractnew', filter=Q(contractnew__deleted=False)))

    @admin.display(description=gettext_lazy("Shartnomalar"), ordering='contract_count')
    def contract_total(self, obj):
        return format_html('<a href="{}">{}</a>', list_address(ContractNew, partner__id__exact=obj.pk), obj.contract_count)

    @admin.display(description=gettext_lazy("Email yuborish"))
    def mail(self, obj):
        if obj.has_gmail:
            return obj.email
        return _("Sayt pochtasi") if site_email() else state('state-pending', _("Sozlanmagan"))


@admin.register(User, site=site)
class UserAdmin(Records):
    """Logins, passwords, roles and organisations are changed in the site's own panel, with its rules."""
    list_display = ['username', 'name', 'role', 'last_login', 'is_active', 'is_superuser']
    list_filter = ['is_active', 'is_superuser', when('last_login')]
    list_select_related = ['userprofile']
    search_fields = ['username', 'first_name', 'last_name', 'email', 'userprofile__phone']
    ordering = ['username']
    fields = ['is_active', 'is_superuser']
    facts = ['name', 'role', 'organisations', 'phone', 'email', 'last_login', 'date_joined']

    def view_on_site(self, obj):
        return reverse('panel:edit_user', args=[obj.pk])

    def why_locked(self, request, obj):
        return _("Bu sizning hisobingiz. O'zingizni bloklab qo'ymasligingiz uchun uni boshqa superuser o'zgartiradi.") if obj == request.user else ''

    @admin.display(description=gettext_lazy("Ism"), ordering='first_name')
    def name(self, obj):
        return obj.get_full_name()

    @admin.display(description=gettext_lazy("Roli"), ordering='userprofile__role')
    def role(self, obj):
        profile = getattr(obj, 'userprofile', None)
        return _("Superuser") if obj.is_superuser else profile and str(profile.get_role_display())

    @admin.display(description=gettext_lazy("Tashkilotlari"))
    def organisations(self, obj):
        profile = getattr(obj, 'userprofile', None)
        if profile is None:
            return _("Barchasi") if is_superadmin(obj) else None
        limit = profile.department_ids()
        return _("Barchasi") if limit is None else ', '.join(map(str, profile.departments.all()))

    @admin.display(description=gettext_lazy("Telefon"))
    def phone(self, obj):
        profile = getattr(obj, 'userprofile', None)
        return profile and profile.phone

    def related(self, obj):
        did = activity.describe(ActivityLog.objects.filter(author=obj).select_related('author', 'content_type').order_by('-pk')[:ROWS])
        return [table(_("Oxirgi harakatlari"), [_("Vaqti"), _("Harakat"), _("Nima")],
                      [[moment(row.created_at), capfirst(row.get_event_display()), f'{row.kind} {row.label}'] for row in did],
                      list_address(ActivityLog, author__id__exact=obj.pk))]


class DidoxLoginAdmin(Records):
    """Passwords and tokens are not shown here, and are changed on the page of the site."""

    def view_on_site(self, obj):
        return activity.page_of(obj)


@admin.register(DidoxAccount, site=site)
class DidoxAccountAdmin(DidoxLoginAdmin):
    list_display = ['department', 'enabled', 'login', 'last_error']
    list_select_related = ['department']
    facts = ['department', 'enabled', 'login', 'last_error']


@admin.register(DidoxSettings, site=site)
class DidoxSettingsAdmin(DidoxLoginAdmin):
    list_display = ['login', 'enabled', 'last_error']
    facts = ['enabled', 'login', 'token', 'last_error']

    def title_of(self, obj):
        return str(self.opts.verbose_name)

    @admin.display(description=gettext_lazy("Hamkor tokeni"))
    def token(self, obj):
        return _("Kiritilgan") if obj.partner_token else _("Kiritilmagan")


# --------------------------------------------------------------------------
# What happened on the site
# --------------------------------------------------------------------------

KIND_OF_THING = one_of('kind', gettext_lazy("Nima"), [
    (key, name, Q(content_type__app_label=model._meta.app_label, content_type__model=model._meta.model_name))
    for key, (model, name) in activity.KINDS.items()])


@admin.register(ActivityLog, site=site)
class ActivityAdmin(Records):
    list_display = ['created_at', 'who', 'action', 'what', 'changed', 'department']
    names = {'author': gettext_lazy("Kim")}
    list_filter = ['author', 'event', KIND_OF_THING, 'department', when('created_at', night=True)]
    list_select_related = ['author', 'content_type', 'department']
    search_fields = ['label', 'author_name', 'author__username']
    ordering = ['-pk']
    facts = ['created_at', 'who', 'action', 'what', 'department', 'all_changes']
    long = ['all_changes']

    def title_of(self, obj):
        return f'{self._described(obj).kind}: {obj.label or "—"}'

    def note_of(self, obj):
        return moment(obj.created_at)

    def view_on_site(self, obj):
        return self._described(obj).url

    def logged_as(self, obj):
        return obj.content_type, obj.object_id  # beside an entry: everything else that happened to the same thing

    def _described(self, obj):
        if not hasattr(obj, 'who'):
            activity.describe([obj])
        return obj

    def changelist_view(self, request, extra_context=None):
        try:  # the history of one thing, from the link beside it
            entry = ActivityLog.objects.filter(content_type=request.GET['content_type__id__exact'], object_id=request.GET['object_id']).latest('pk')
        except (KeyError, ValueError, ActivityLog.DoesNotExist):
            return super().changelist_view(request, extra_context)
        return super().changelist_view(request, {**(extra_context or {}), 'title': self.title_of(entry)})

    def get_changelist_instance(self, request):
        changelist = super().get_changelist_instance(request)
        changelist.result_list = activity.describe(changelist.result_list)  # all at once, not a query for each row
        return changelist

    @admin.display(description=gettext_lazy("Kim"), ordering='author')
    def who(self, obj):
        return self._described(obj).who

    @admin.display(description=gettext_lazy("Harakat"), ordering='event')
    def action(self, obj):
        return state(f'event-{obj.event}', capfirst(obj.get_event_display()))

    @admin.display(description=gettext_lazy("Nima"), ordering='label')
    def what(self, obj):
        return format_html('<small>{}</small> {}', self._described(obj).kind, obj.label or '—')

    def _changes(self, lines):
        return mark_safe('<ul class="changes">' + ''.join(render_to_string('users/_change.html', {'line': line}) for line in lines) + '</ul>')

    @admin.display(description=gettext_lazy("O'zgarishlar"))
    def changed(self, obj):
        lines, more = self._described(obj).lines, len(obj.more)
        if not lines:
            return None
        return format_html('{}<small>{}</small>', self._changes(lines), obj.more_title) if more else self._changes(lines)

    @admin.display(description=gettext_lazy("O'zgarishlar"))
    def all_changes(self, obj):
        self._described(obj)
        return self._changes([*obj.lines, *obj.more]) if obj.changes else None


@admin.register(SiteError, site=site)
class ErrorAdmin(Records):
    list_display = ['title', 'place', 'count', 'last_at', 'person', 'state']
    list_filter = [one_of('state', gettext_lazy("Holati"), [
        ('open', gettext_lazy("Hal qilinmagan"), Q(solved_at=None)), ('solved', gettext_lazy("Hal qilingan"), Q(solved_at__isnull=False))]),
        when('last_at')]
    list_select_related = ['person']
    search_fields = ['title', 'place', 'address', 'details']
    ordering = ['-last_at']
    facts = ['state', 'place', 'address', 'person', 'count', 'first_at', 'last_at', 'details_text']
    long = ['details_text']
    actions = ['solve', 'reopen']

    def actions_for(self, obj):
        return ['reopen' if obj.solved_at else 'solve']

    def note_of(self, obj):
        return moment(obj.last_at)

    def may_delete(self, obj):
        return True

    @admin.display(description=gettext_lazy("Holati"), ordering='solved_at')
    def state(self, obj):
        return state('state-closed', _("Hal qilingan")) if obj.solved_at else state('state-failed', _("Hal qilinmagan"))

    @admin.display(description=gettext_lazy("Tafsilotlar"))
    def details_text(self, obj):
        report = f'{obj.title}\n{obj.place}\n{obj.address}\n{obj.count} × {moment(obj.last_at)}\n\n{obj.details}'
        return format_html(
            '<button type="button" class="btn btn-quiet btn-sm" data-copy="{}" data-copied="{}"><i class="bi bi-clipboard" aria-hidden="true"></i>{}</button>{}',
            report, _("Xato matni nusxalandi. Uni dasturchiga yuboring."), _("Nusxalash"), pre(obj.details) or '')

    @admin.action(description=gettext_lazy("Hal qilindi"))
    def solve(self, request, queryset):
        count = queryset.filter(solved_at=None).update(solved_at=timezone.now())
        messages.success(request, _("Hal qilingan xatolar: %(count)s. Xato takrorlansa, yana ro'yxatga chiqadi.") % {'count': count})

    @admin.action(description=gettext_lazy("Qayta ochish"))
    def reopen(self, request, queryset):
        count = queryset.update(solved_at=None)
        messages.success(request, _("Qayta ochilgan xatolar: %(count)s.") % {'count': count})


@admin.register(FailedSignIn, site=site)
class FailedSignInAdmin(Records):
    list_display = ['last_at', 'login', 'account', 'count', 'ip', 'browser']
    list_filter = [one_of('account', gettext_lazy("Hisob"), [
        ('known', gettext_lazy("Saytda bor"), Q(person__isnull=False)), ('unknown', gettext_lazy("Bunday login yo'q"), Q(person=None))]),
        when('last_at')]
    list_select_related = ['person']
    search_fields = ['login', 'ip']
    ordering = ['-last_at']
    facts = ['login', 'account', 'count', 'ip', 'browser', 'first_at', 'last_at']

    def note_of(self, obj):
        return moment(obj.last_at)

    def may_delete(self, obj):
        return True

    @admin.display(description=gettext_lazy("Hisob"), ordering='person')
    def account(self, obj):
        if obj.person is None:
            return state('state-off', _("Bunday login yo'q"))
        return state('state-open', _("Saytda bor")) if obj.person.is_active else state('state-canceled', _("Bloklangan"))


# --------------------------------------------------------------------------
# The menu
# --------------------------------------------------------------------------

site.menu = [
    (gettext_lazy("Kuzatuv"), [
        (SiteError, 'bug', 'i-red'), (ActivityLog, 'clock-history', 'i-blue'), (FailedSignIn, 'shield-exclamation', 'i-yellow'),
        (Notification, 'envelope', 'i-green'),
    ]),
    (gettext_lazy("Shartnomalar"), [
        (ContractNew, 'menu-button-wide', 'i-red'), (Agreement, 'file-earmark-plus', 'i-blue'), (DidoxDocument, 'send-check', 'i-cyan'),
        (ContractTemplate, 'file-earmark-ruled', ''), (SavedClause, 'bookmark', ''),
    ]),
    (pgettext_lazy("menyu", "Ma'lumotlar"), [
        (Client_company, 'people', 'i-yellow'), (Client_Person, 'person', 'i-green'), (Mahsulot, 'bag-check', 'i-cyan'),
        (Department, 'building', ''), (User, 'person-gear', 'i-blue'), (DidoxAccount, 'bank', ''), (DidoxSettings, 'sliders', ''),
    ]),
]
