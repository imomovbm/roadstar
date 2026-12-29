"""What every list of the panel has in common: names, values, filters, and which rows may be changed or deleted."""
from datetime import date, datetime, timedelta
from functools import partial
from urllib.parse import urlencode

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.filters import FieldListFilter
from django.contrib.admin.views.main import ORDER_VAR, PAGE_VAR
from django.contrib.contenttypes.models import ContentType
from django.db.models import DateTimeField, Q
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.text import capfirst
from django.utils.translation import gettext as _, gettext_lazy

from contracts import activity
from contracts.models import ActivityLog
from roadstar_project.language import translate_stored
from users.listing import within_days
from .site import site

HISTORY = 12  # entries of the log beside a record
LOGGED = {model for model, _name in activity.KINDS.values()}
NIGHT = (22, 6)  # from this hour to this one nobody is expected to work

# The names of fields that activity.TRACKED does not have.
LABELS = {
    'created_at': gettext_lazy("Yaratilgan"), 'updated_at': gettext_lazy("O'zgartirilgan"), 'created_date': gettext_lazy("Sana"),
    'author': gettext_lazy("Muallif"), 'department': gettext_lazy("Tashkilot"), 'event': gettext_lazy("Harakat"),
    'contract': gettext_lazy("Shartnoma"), 'channel': gettext_lazy("Turi"), 'recipient': gettext_lazy("Kimga"),
    'subject': gettext_lazy("Mavzu"), 'body': gettext_lazy("Matn"), 'status': gettext_lazy("Holati"), 'attempts': gettext_lazy("Urinishlar"),
    'last_error': gettext_lazy("Xato"), 'sent_at': gettext_lazy("Yuborilgan"), 'next_attempt_at': gettext_lazy("Keyingi urinish"),
    'read_at': gettext_lazy("O'qilgan"), 'read_by': gettext_lazy("Kim o'qigan"), 'sent_by': gettext_lazy("Kim yuborgan"),
    'checked_at': gettext_lazy("Didox oxirgi javob bergan"), 'comment': gettext_lazy("Mijoz izohi"),
    'doc_id': gettext_lazy("Didoxdagi raqami"), 'code': gettext_lazy("Raqami"), 'text': gettext_lazy("Matn"),
    'title': gettext_lazy("Xato"), 'place': gettext_lazy("Koddagi joyi"), 'address': gettext_lazy("Sahifa"),
    'person': gettext_lazy("Foydalanuvchi"), 'details': gettext_lazy("Tafsilotlar"), 'count': gettext_lazy("Necha marta"),
    'first_at': gettext_lazy("Birinchi marta"), 'last_at': gettext_lazy("Oxirgi marta"), 'solved_at': gettext_lazy("Hal qilingan"),
    'login': gettext_lazy("Login"), 'ip': gettext_lazy("IP manzil"), 'browser': gettext_lazy("Brauzer"),
    'date_joined': gettext_lazy("Qo'shilgan"), 'last_login': gettext_lazy("Oxirgi kirish"), 'enabled': gettext_lazy("Yoqilgan"),
    'content_type': gettext_lazy("Nima"),
}


def label(model, name):
    return activity.TRACKED.get(model, {}).get(name) or LABELS.get(name) or model._meta.get_field(name).verbose_name


def moment(value):
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime('%d.%m.%Y %H:%M')
    return value.strftime('%d.%m.%Y')


def yes_no(value):
    return format_html('<i class="bi bi-{}" aria-hidden="true"></i><span class="visually-hidden">{}</span>',
                       'check-circle-fill is-yes' if value else 'dash is-no', _("Ha") if value else _("Yo'q"))


def list_address(model, **filters):
    """The list of a model, with filters: list_address(ContractNew, partner__id__exact=3)."""
    address = reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_changelist')
    return f'{address}?{urlencode(filters)}' if filters else address


def address_of(obj):
    """The page of a record in the panel, or None when the panel has no list of its kind."""
    if obj._meta.model not in site._registry:
        return None
    return reverse(f'admin:{obj._meta.app_label}_{obj._meta.model_name}_change', args=[obj.pk])


def link(obj):
    model_admin = site._registry.get(obj._meta.model)
    return format_html('<a href="{}" data-look>{}</a>', address_of(obj), model_admin.title_of(obj)) if model_admin else str(obj)


def shown(obj, name, link_others=True):
    """The value of a field as people read it."""
    field, value = obj._meta.get_field(name), getattr(obj, name)
    if value in (None, ''):
        return None
    if field.is_relation:
        return link(value) if link_others else site._registry[value._meta.model].title_of(value)
    if isinstance(value, bool):
        return yes_no(value)
    if isinstance(value, date):  # also a date with a time
        return moment(value)
    if field.choices:
        return capfirst(getattr(obj, f'get_{name}_display')())
    if name == 'last_error':
        return translate_stored(value)
    return activity.shown_value(name, value)


def table(title, headers, rows, address=None):
    """A read-only table beside a record. `rows` can also be a queryset turned into lists of values."""
    return {'title': title, 'headers': headers, 'rows': list(rows), 'address': address}


# --------------------------------------------------------------------------
# Filters
# --------------------------------------------------------------------------

def _titled(title, field, *args, **kwargs):
    spec = FieldListFilter.create(field, *args, **kwargs)
    spec.title = title
    return spec


def night_hours(name, days):
    """The nights of the last `days` days. As ranges, because MariaDB may not know the time zones."""
    today, nights = timezone.localdate(), Q()
    for back in range(-1, days):  # the coming night has begun after 22:00
        day = datetime.combine(today - timedelta(days=back), datetime.min.time())
        start = timezone.make_aware(day - timedelta(hours=24 - NIGHT[0]))
        nights |= Q(**{f'{name}__gte': start, f'{name}__lt': timezone.make_aware(day + timedelta(hours=NIGHT[1]))})
    return nights


def when(name, night=False):
    """A filter by time: ready-made periods, or one day or hour from a link: ?created_at=2026-12-24T22."""
    class When(admin.SimpleListFilter):
        title, parameter_name = gettext_lazy("Vaqt"), name

        def lookups(self, request, model_admin):
            periods = [('today', _("Bugun")), ('yesterday', _("Kecha")), ('7', _("7 kun")), ('30', _("30 kun")), ('365', _("1 yil"))]
            return periods + ([('night', _("Tunda, 30 kun"))] if night else [])

        def _period(self):
            """(first moment, moment after the last one, name) of a day or an hour in the address."""
            text = self.value() or ''
            for form, length, named in (('%Y-%m-%d', timedelta(days=1), '%d.%m.%Y'), ('%Y-%m-%dT%H', timedelta(hours=1), '%d.%m.%Y %H:00')):
                try:
                    start = datetime.strptime(text, form)
                    return timezone.make_aware(start), timezone.make_aware(start + length), start.strftime(named)
                except (ValueError, OverflowError):
                    continue

        def choices(self, changelist):
            yield from super().choices(changelist)
            if period := self._period():
                yield {'selected': True, 'query_string': '', 'display': period[2]}

        def queryset(self, request, queryset):
            value, today = self.value(), timezone.localdate()
            if value == 'night' and night:
                return queryset.filter(night_hours(name, 30))
            if period := self._period():
                return queryset.filter(**{f'{name}__gte': period[0], f'{name}__lt': period[1]})
            days = {'today': (today, None), 'yesterday': (today - timedelta(days=1), today - timedelta(days=1))}.get(value)
            if value in ('7', '30', '365'):
                days = (today - timedelta(days=int(value) - 1), None)
            if days is None:
                return queryset
            if isinstance(queryset.model._meta.get_field(name), DateTimeField):
                return queryset.filter(within_days(name, *days))
            return queryset.filter(**{f'{name}__gte': days[0]}, **({f'{name}__lte': days[1]} if days[1] else {}))

    return When


def one_of(name, heading, options):
    """A filter with our own conditions: options = [(value, title, Q)]."""
    class OneOf(admin.SimpleListFilter):
        title, parameter_name = heading, name

        def lookups(self, request, model_admin):
            return [(value, text) for value, text, _condition in options]

        def queryset(self, request, queryset):
            for value, _text, condition in options:
                if value == self.value():
                    return queryset.filter(condition)
            return queryset

    return OneOf


# --------------------------------------------------------------------------
# A list and its pages
# --------------------------------------------------------------------------

class Records(admin.ModelAdmin):
    """
    One kind of record: its list, its page, and the quick look beside the list (the same page with ?_look=1).

    `fields` can be changed, `facts` are only shown. Both, and `list_display`, name fields of the model or methods here.
    Every change goes through .save(), so the activity log has it like any other (contracts/activity.py).
    """
    fields = facts = ()
    choices = {}  # field without choices in the model: its [(value, name)]
    long = ()     # facts that need the whole width
    names = {}    # field: its name, when it is another one here than in the log
    list_per_page = 50
    list_max_show_all = 200
    show_full_result_count = False
    show_facets = admin.ShowFacets.ALWAYS  # how many rows each choice of a filter has
    may_add = False

    # What a record is called

    def title_of(self, obj):
        return activity.label_of(obj) if obj._meta.model in LOGGED else str(obj)

    def note_of(self, obj):
        """The small text beside it in the search."""
        return ''

    def address_of(self, obj):
        return address_of(obj)

    def view_on_site(self, obj):
        return activity.page_of(obj)

    def related(self, obj):
        """Tables below the facts, see table()."""
        return []

    def actions_for(self, obj):
        """The names of the actions that make sense for this record now: buttons on its page."""
        return []

    # Permissions. The panel is for superusers, so this is only about what would spoil the data.

    def has_add_permission(self, request):
        return self.may_add

    def has_change_permission(self, request, obj=None):
        return bool(self.fields) and '_look' not in request.GET and not (obj and self.why_locked(request, obj))

    def has_delete_permission(self, request, obj=None):
        return '_look' not in request.GET and (obj is None and type(self).may_delete is not Records.may_delete
                                               or obj is not None and self.may_delete(obj))

    def why_locked(self, request, obj):
        """Why this record cannot be changed here, or ''."""
        return ''

    def may_delete(self, obj):
        """Django would delete everything that belongs to it too, and leave holes in contracts."""
        return False

    # Columns and fields

    def __init__(self, *args):
        super().__init__(*args)
        self._columns = {}  # Django compares them, so each has to stay the same function

    def _name(self, field):
        return self.names.get(field) or label(self.model, field)

    def _column(self, name, in_list=False):
        if hasattr(self, name):
            return getattr(self, name)
        if (name, in_list) not in self._columns:
            show = partial(shown, name=name, link_others=not in_list)
            show.__name__ = name
            show.short_description = self._name(name)
            show.admin_order_field = name
            self._columns[name, in_list] = show
        return self._columns[name, in_list]

    def get_list_display(self, request):
        return [self._column(name, in_list=True) for name in self.list_display]

    def get_list_filter(self, request):
        return [(item, partial(_titled, self._name(item))) if isinstance(item, str) else item for item in self.list_filter]

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change, labels={name: self._name(name) for name in self.fields}, **kwargs)
        for name in self.choices:
            now = getattr(obj, name, None)
            if name in form.base_fields and now and now not in dict(self.choices[name]):
                # A value from before the list: saving something else must not change it.
                form.base_fields[name].widget.choices = [*form.base_fields[name].widget.choices, (now, now)]
        return form

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name in self.choices:
            kwargs['widget'] = forms.Select(choices=[('', '—'), *self.choices[db_field.name]])
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if field is None:
            return field
        if db_field.is_relation:
            field.widget = field.widget.widget  # without the buttons that open small windows
        kind = {forms.CheckboxInput: 'form-check-input', forms.Select: 'form-select'}.get(type(field.widget), 'form-control')
        classes = '' if db_field.name in self.autocomplete_fields else kind
        field.widget.attrs['class'] = f"{field.widget.attrs.get('class', '')} {classes}".strip()
        return field

    @property
    def media(self):
        return forms.Media()  # Django's scripts for lists and forms; static/roadstar/js/apendos.js does their work

    # Pages

    def changelist_view(self, request, extra_context=None):
        return super().changelist_view(request, {
            'title': capfirst(self.opts.verbose_name_plural), 'filtered': bool(request.GET.keys() - {PAGE_VAR, ORDER_VAR}), **(extra_context or {})})

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        look = '_look' in request.GET and obj is not None
        form = context['adminform'].form
        names = (*(() if form.fields else self.fields), *self.facts) if obj else ()
        context.update(
            title=self.title_of(obj) if obj else _("Yangi yozuv"), form=form,
            facts=[{'name': column.short_description, 'value': column(obj), 'long': name in self.long}
                   for name in names for column in [self._column(name)]],
        )
        if obj:
            kind, pk = self.logged_as(obj)
            log = ActivityLog.objects.filter(content_type=kind, object_id=pk)
            entries = activity.describe(log.select_related('author', 'content_type', 'department').order_by('-pk')[:HISTORY + 1])
            context.update(
                related=self.related(obj), log=entries[:HISTORY], more_log=len(entries) > HISTORY,
                locked=self.why_locked(request, obj), address=address_of(obj),
                buttons=[(name, self.get_action(name)[2]) for name in self.actions_for(obj)], list_address=list_address(self.model),
                log_address=self.log_address(obj), logged=self.model in LOGGED or bool(entries),
            )
        response = super().render_change_form(request, context, add, change, form_url, obj)
        if look:
            return TemplateResponse(request, 'apendos/look.html', response.context_data)
        return response

    def logged_as(self, obj):
        """(kind, id) of its entries in the activity log"""
        return ContentType.objects.get_for_model(self.model), obj.pk

    def log_address(self, obj):
        kind, pk = self.logged_as(obj)
        return list_address(ActivityLog, content_type__id__exact=kind.pk, object_id=pk)

    def history_view(self, request, object_id, extra_context=None):
        obj = self.get_object(request, object_id)
        return redirect(self.log_address(obj) if obj else list_address(self.model))

    # The activity log already has every change, also those made here. Django would keep a second one.

    def log_addition(self, *args):
        pass

    log_change = log_deletions = log_addition

    # What is said after an action

    def response_add(self, request, obj, post_url_continue=None):
        messages.success(request, _("%(name)s: yaratildi.") % {'name': self.title_of(obj)})
        return self.response_post_save_add(request, obj)

    def response_change(self, request, obj):
        messages.success(request, _("%(name)s: o'zgarishlar saqlandi.") % {'name': self.title_of(obj)})
        return redirect(request.get_full_path()) if '_continue' in request.POST else self.response_post_save_change(request, obj)

    def response_delete(self, request, obj_display, obj_id):
        messages.success(request, _("%(name)s: butunlay o'chirildi.") % {'name': obj_display})
        return redirect(list_address(self.model))

    def get_actions(self, request):
        actions = super().get_actions(request)
        if 'delete_selected' in actions:
            function, name, _text = actions['delete_selected']
            actions['delete_selected'] = (function, name, _("Butunlay o'chirish"))
        return actions
