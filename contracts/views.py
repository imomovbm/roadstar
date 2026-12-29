from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.db import DataError, IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy, pgettext_lazy
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from products.models import Mahsulot
from roadstar_project.language import translate_stored
from users.decorators import department_required, departments_of, is_superadmin, may_open
from users.didox import DidoxError, account_for
from users.listing import paginate, period_presets, requested_period, xlsx_response
from users.models import Client_company, Client_Person, Department
from users.saving import page_before
from . import activity, didox_documents
from .agreements import PLACEHOLDER, may_change
from .clauses import clean_clause, plain_text, simplify_html
from .columns import SAMPLE, columns_for_editor, read_columns
from .goods import contract_columns, contract_lines, goods_table
from .models import (
    ContractNew, ContractTemplate, DidoxDocument, Notification, SavedClause,
)
from .notifications import notify_contract_status, resend
from .parties import parties, parties_for_editor, parties_heading, read_parties
from .sections import (
    Draft, SectionsError, check_version, contract_sections, draft_of, last_number, numbered_sections, read_posted,
    standard_for_editor, standard_sections, template_of, version, with_keys,
)
from .services import GoodsError, create_contract, update_contract
from .utils import (
    PLACE, SUBJECT_CLAUSES, contract_qr_url, generate_contract_canceled_pdf, generate_contract_docx, generate_contract_pdf, intro_text, qr_base64, subject_text, total_text,
)


CONTRACT_SEARCH = [
    'code', 'manager',
    'client_company__client_name', 'client_company__tin_number', 'client_company__phone_number',
    'client_person__client_name', 'client_person__pinfl', 'client_person__tin_number', 'client_person__phone_number',
]


def _contract(request, pk, lock=False, **conditions):
    """
    The contract, or "not found" when it belongs to an organisation that this person may not open.
    `lock`: inside a transaction, nobody else changes it before the end. A second click waits and sees the new state.
    """
    contracts = ContractNew.objects.select_for_update(no_key=True) if lock else ContractNew
    contract = get_object_or_404(contracts, pk=pk, **conditions)
    if not may_open(request.user, contract.partner_id):
        raise Http404
    return contract


def _export_rows(contracts, with_didox):
    """The rows of the Excel file. Without model objects, which a list of thousands makes slow."""
    didox = {status: str(label) for status, label in DidoxDocument.STATUS_CHOICES}
    labels = {status: str(label) for status, label in ContractNew.STATUS_LABELS.items()}
    fields = ['client_name', 'tin_number', 'phone_number']
    rows = contracts.values_list(
        'code', 'created_date', 'done_deal', 'canceled', ContractNew.CURRENT_SUMM, 'manager', 'author__username', 'partner__department_name',
        'didox__status', 'client_company', *[f'client_company__{field}' for field in fields + ['pinfl_number_if_yatt']],
        *[f'client_person__{field}' for field in fields + ['pinfl']])
    for (code, day, done_deal, canceled, summ, manager, author, seller, document, company, *client) in rows.iterator():
        name, tin, phone, pinfl = client[:4] if company else client[4:]
        summ = summ or 0
        yield (code, day, labels[ContractNew.status_of(done_deal, canceled)], name, tin or pinfl, phone,
               summ, round(summ / 112 * 12), manager, author, seller, *([didox.get(document)] if with_didox else []))


@department_required
def index(request):
    contracts = ContractNew.objects.filter(deleted=False, partner=request.profile.department)

    start, end, period_error = requested_period(request)
    if period_error:
        messages.warning(request, _("Sana noto'g'ri. Kun, oy va yilni tekshiring."))
    if start:
        contracts = contracts.filter(created_date__gte=start)
    if end:
        contracts = contracts.filter(created_date__lte=end)

    query = request.GET.get('q', '').strip()
    for word in query.split():
        contracts = contracts.filter(Q(*[(f'{field}__icontains', word) for field in CONTRACT_SEARCH], _connector=Q.OR))

    with_didox = account_for(request.profile.department) is not None
    didox = request.GET.get('didox') if with_didox else None
    if didox in DIDOX_FILTERS:
        contracts = contracts.filter(DIDOX_FILTERS[didox][0])
    else:
        didox = ''

    filters = ContractNew.STATUS_FILTERS
    totals = contracts.aggregate(  # the numbers on the tabs and their sums at once
        all_count=Count('id'), all_summ=Sum(ContractNew.CURRENT_SUMM),
        **{f'{key}_count': Count('id', filter=q) for key, q in filters.items()},
        **{f'{key}_summ': Sum(ContractNew.CURRENT_SUMM, filter=q) for key, q in filters.items()})
    status = request.GET.get('contract_status')
    if status in filters:
        contracts = contracts.filter(filters[status])
    else:
        status = 'all'
    contracts = contracts.order_by('-id')

    if request.GET.get('export') == 'xlsx':
        return xlsx_response(
            '%s-%s.xlsx' % (_('shartnomalar'), timezone.localdate()),
            [_('Raqami'), _('Sana'), _('Holati'), _('Mijoz'), _('INN / JSHSHIR'), _('Telefon'), _("Summa (so'm)"), _("shundan QQS 12% (so'm)"),
             _('Menejer'), _('Muallif'), _('Sotuvchi'), *(['Didox'] if with_didox else [])],
            _export_rows(contracts, with_didox),
            [10, 12, 15, 40, 17, 18, 18, 20, 20, 16, 30, *([28] if with_didox else [])],
        )

    return render(request, "contracts/index.html", {
        "profile": request.profile,
        "page": paginate(request, contracts.select_related(
            'author', 'client_company', 'client_person', 'goods_agreement', 'didox').defer('sections', 'columns', 'parties'), count=totals[f'{status}_count']),
        "summ": totals[f'{status}_summ'],
        "query": query,
        "status": status,
        "tabs": [('all', _('Barchasi'), totals['all_count'], 'files')] + [
            (key, label, totals[f'{key}_count'], icon) for key, (label, icon) in STATUS_TABS.items()],
        "start": start,
        "end": end,
        "presets": period_presets(),
        "with_didox": with_didox,
        "didox": didox,
        "didox_filters": [(key, title) for key, (_filter, title) in DIDOX_FILTERS.items()],
        "is_filtered": bool(query or start or end or didox or status != 'all'),
    })


# What the list can be filtered by when the organisation sends its contracts to Didox.
DIDOX_FILTERS = {
    'none': (Q(didox=None) | Q(didox__status__in=['', DidoxDocument.GONE]), gettext_lazy("yuborilmagan")),
    'ours': (Q(didox__status__in=[DidoxDocument.DRAFT, DidoxDocument.OURS]), gettext_lazy("biz imzolashimiz kerak")),
    'waiting': (Q(didox__status=DidoxDocument.WAITING), gettext_lazy("mijoz imzosi kutilmoqda")),
    'signed': (Q(didox__status=DidoxDocument.SIGNED), gettext_lazy("ikki tomon imzoladi")),
    'ended': (Q(didox__status__in=[DidoxDocument.REJECTED, DidoxDocument.CANCELED]), gettext_lazy("rad etilgan yoki bekor qilingan")),
}
# The tabs above the list, in this order.
STATUS_TABS = {
    ContractNew.OPEN: (pgettext_lazy("ko'plik", 'Ochiq'), 'clock'),
    ContractNew.CLOSED: (pgettext_lazy("ko'plik", 'Yopilgan'), 'check-circle'),
    ContractNew.CANCELED: (pgettext_lazy("ko'plik", 'Bekor qilingan'), 'x-circle'),
}
CREATE_TEMPLATES = {
    'company': 'contracts/create_contract_company.html',
    'yatt': 'contracts/create_contract_yatt.html',
    'person': 'contracts/create_contract_person.html',
}
SAVE_ERROR = gettext_lazy(
    "Ma'lumotlarni saqlab bo'lmadi: INN yoki JSHSHIR boshqa mijozga tegishli "
    "yoki maydonlardan biri noto'g'ri to'ldirilgan."
)

OTHER_DEPARTMENT = gettext_lazy(
    "Shartnoma hali tuzilmadi: bu forma ochilgandan keyin boshqa tashkilot tanlangan. "
    "Endi shartnoma %(name)s nomidan tuziladi. To'g'ri bo'lsa, “Shartnoma tuzish” tugmasini yana bosing."
)


def _create_contract_view(request, kind):
    profile = request.profile
    if request.method == 'POST':
        # The department can be changed in another tab while the form is open. Never create for one the form did not show.
        if request.POST.get('department', str(profile.department_id)) != str(profile.department_id):
            messages.error(request, OTHER_DEPARTMENT % {'name': profile.department.department_name})
            return redirect(request.path)
        try:
            contract = create_contract(request.user, profile.department, request.POST, kind)
        except GoodsError as error:
            messages.error(request, str(error))
            return redirect(request.path)
        except (IntegrityError, DataError):
            messages.error(request, SAVE_ERROR)
            return redirect(request.path)
        return redirect('contracts:detail', pk=contract.pk)

    return render(request, CREATE_TEMPLATES[kind], {
        "profile": profile, "kind": kind, **_new_contract_context(request, profile, kind),
    })


def product_options(products, used=()):
    """The products to choose from. The placeholder is never printed, so it is offered only where it was chosen before."""
    if PLACEHOLDER not in used:
        products = products.exclude(pk=PLACEHOLDER)
    return [{'id': p.pk, 'name': p.item_name or '', 'code': p.code or p.cypher_code or '', 'cost': p.default_cost}
            for p in products.order_by('item_name')]


def item_rows(rows):
    """The product rows of a contract or an agreement for the form."""
    return [{'id': row.item_id, 'name': row.item.item_name, 'cost': row.cost, 'amount': row.amount, 'note': row.note} for row in rows]


def _contract_rows(contract):
    return item_rows(contract.contract_items.select_related('item').order_by('pk'))


def _new_contract_context(request, profile, kind):
    """
    An empty form, or one filled from ?copy=<contract> (client and items) or
    ?client=<id> (client only).
    """
    context = {'rows': [{'amount': 1}]}
    model, name = (Client_Person, 'person') if kind == 'person' else (Client_company, 'client')
    source = request.GET.get('copy', '')
    client_id = request.GET.get('client', '')
    if source.isdecimal():
        contract = ContractNew.objects.filter(pk=source, deleted=False).first()
        if contract and not may_open(request.user, contract.partner_id):
            contract = None
        client = contract and (contract.client_person if kind == 'person' else contract.client_company)
        if client:
            context.update({name: client, 'rows': _contract_rows(contract) or context['rows'], 'copied_from': contract})
    elif client_id.isdecimal():
        context[name] = model.objects.filter(pk=client_id).first()

    used = [row['id'] for row in context['rows'] if row.get('id')]
    context['products'] = product_options(Mahsulot.objects.filter(
        Q(deleted=False, category=profile.department.category) | Q(pk__in=used)), used)
    return context


def _in_didox(request, contract):
    messages.warning(request, _("%(code)s-shartnoma Didox orqali mijozga yuborilgan, uni o'zgartirib yoki o'chirib bo'lmaydi. "
                                "Kerak bo'lsa, avval uni didox.uz da bekor qiling.") % {'code': contract.code})
    return redirect('contracts:detail', pk=contract.pk)


def _edit_contract_view(request, pk, kind):
    profile = request.profile
    try:
        with transaction.atomic():
            contract = _contract(request, pk, lock=request.method == 'POST', deleted=False)
            is_open = contract.status == ContractNew.OPEN
            if is_open and didox_documents.is_locked(contract):
                return _in_didox(request, contract)
            if is_open and request.method == 'POST':
                update_contract(profile.department, contract, request.POST, kind)
    except GoodsError as error:
        messages.error(request, str(error))
        return redirect(request.path)
    except (IntegrityError, DataError):
        messages.error(request, SAVE_ERROR)
        return redirect(request.path)
    if not is_open:
        messages.warning(request, _("%(code)s-shartnoma ochiq emas, uni o'zgartirib bo'lmaydi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)
    if request.method == 'POST':
        messages.success(request, _("%(code)s-shartnoma saqlandi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)

    rows = _contract_rows(contract)
    used = [row['id'] for row in rows]
    return render(request, CREATE_TEMPLATES[kind], {
        "profile": profile,
        "kind": kind,
        "contract": contract,
        "client": contract.client_company,
        "person": contract.client_person,
        "rows": rows or [{'amount': 1}],
        "products": product_options(Mahsulot.objects.filter(Q(deleted=False) | Q(pk__in=used)), used),
    })


@department_required
def create_contract_company(request):
    return _create_contract_view(request, 'company')


@department_required
def create_contract_yatt(request):
    return _create_contract_view(request, 'yatt')


@department_required
def create_contract_person(request):
    return _create_contract_view(request, 'person')


@department_required
def edit_contract_company(request, pk):
    return _edit_contract_view(request, pk, 'company')


@department_required
def edit_contract_person(request, pk):
    return _edit_contract_view(request, pk, 'person')


@require_POST
@transaction.atomic
def resend_notification(request, pk):
    # Locked: a double click sends the message once.
    notification = get_object_or_404(
        Notification.objects.select_related('contract').select_for_update(of=['self']), pk=pk, contract__deleted=False
    )
    if not may_open(request.user, notification.contract.partner_id):
        raise Http404
    if notification.status in (Notification.FAILED, Notification.PENDING):
        resend(notification)
        messages.success(request, _("Xabar navbatga qo'yildi va tez orada qayta yuboriladi."))
    elif notification.status == Notification.SENDING:
        messages.info(request, _("Bu xabar hozir yuborilmoqda."))
    else:
        messages.info(request, _("Bu xabar allaqachon yuborilgan."))
    return redirect(page_before(request, reverse('contracts:detail', args=[notification.contract_id])))


@login_required
def contract_detail(request, pk):
    contract = _contract(request, pk, deleted=False)
    notifications = list(contract.notifications.select_related('read_by').order_by('pk'))
    client_kind = 'person' if contract.client_person else 'company'
    if contract.client_company and contract.client_company.pinfl_number_if_yatt:
        client_kind = 'yatt'

    return render(request, "contracts/detail.html", {
        "notifications": notifications,
        "messages_sent": any(n.status == Notification.SENT for n in notifications),
        "messages_failed": any(n.status == Notification.FAILED for n in notifications),
        "messages_in_progress": any(n.in_progress for n in notifications),
        "messages_unread": any(n.status == Notification.FAILED and not n.read_at for n in notifications),
        "agreements": contract.agreement.filter(deleted=False).order_by('pk'),
        "may_agree": may_change(contract),
        "client_kind": client_kind,
        "sees_log": is_superadmin(request.user),
        "didox": didox_documents.card(contract),
        **_paper_context(contract, contract_sections(contract)),
        "qr": qr_base64(contract_qr_url(contract)),
    })


def _paper_context(contract, sections, lines=None):
    """What _paper.html needs. The texts and the table are the ones of the PDF and the Word file."""
    table = goods_table(contract_lines(contract) if lines is None else lines, contract_columns(contract))
    return {
        "contract": contract, "sections": sections, "last": last_number(sections),
        "place": PLACE, "intro": intro_text(contract), "subject": subject_text(contract), "subject_clauses": SUBJECT_CLAUSES,
        "table": table, "total": total_text(table),
        "parties_heading": parties_heading(contract), "sides": parties(contract),
    }


def _paper(request, contract, sections, lines=None):
    """The contract as the client gets it, with the given text."""
    return render(request, "contracts/_paper.html", _paper_context(contract, sections, lines))


def _points_editor(request, template, current, standard, sides_of, typed=None, **context):
    """
    The page of the points editor. `current` is the Draft that is stored, and `typed` one from a user that is not
    saved yet. `standard` is the template with what the user can go back to. The last section shows the two sides of the contract `sides_of`.
    """
    draft = typed._replace(sections=numbered_sections(typed.sections)) if typed else current
    return render(request, template, {
        "sections": draft.sections,
        "columns": columns_for_editor(draft.columns, standard.columns),
        "parties": parties_for_editor(draft.parties, standard.parties, sides_of),
        "version": version(*current),
        "last": last_number(draft.sections),
        "unsaved": bool(typed),
        "standard": standard_for_editor(standard.sections),
        "saved": [_saved_clause(clause) for clause in SavedClause.objects.order_by('-pk')[:200]],
        **context,
    })


def _posted(request, current, standard):
    """The Draft that the points editor sent, checked. Raises SectionsError."""
    # a page opened before these two could be edited does not send them
    return Draft(
        sections=read_posted(request.POST, current.sections, standard.sections),
        columns=read_columns(request.POST['columns']) if 'columns' in request.POST else current.columns,
        parties=read_parties(request.POST['parties']) if 'parties' in request.POST else current.parties,
    )


@login_required
def contract_context(request, pk):
    """The points editor: the whole text of a contract, the columns of its table and its last section on one page."""
    contract = _contract(request, pk, deleted=False)
    if contract.status != ContractNew.OPEN:
        messages.warning(request, _("%(code)s-shartnoma ochiq emas, matnini o'zgartirib bo'lmaydi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)
    if didox_documents.is_locked(contract):
        return _in_didox(request, contract)

    standard, typed = template_of(contract.partner), None
    if request.method == 'POST':
        try:
            with transaction.atomic():
                contract = ContractNew.objects.select_for_update().get(pk=contract.pk)
                current = draft_of(contract)
                typed = _posted(request, current, standard)
                check_version(request.POST, current)
                changes = activity.document_changes(current, typed)
                if changes:
                    contract.sections, contract.columns, contract.parties = typed
                    contract.save(update_fields=['sections', 'columns', 'parties', 'updated_at'])
                    activity.record(contract, changes=changes)
            messages.success(request, _("Shartnoma matni saqlandi."))
            return redirect('contracts:detail', pk=contract.pk)
        except SectionsError as error:
            messages.error(request, str(error))

    return _points_editor(
        request, "contracts/context.html", draft_of(contract), standard, contract, typed,
        contract=contract,
        agreements=contract.agreement.filter(deleted=False).count(),
        goods_url=reverse('contracts:edit_contract_person' if contract.client_person_id else 'contracts:edit_contract_company',
                          args=[contract.pk]),
        save_url=reverse('contracts:context', args=[contract.pk]),
        preview_url=reverse('contracts:preview_context', args=[contract.pk]),
        back_url=reverse('contracts:detail', args=[contract.pk]),
        put_back=_("Shablonga qaytarish"),
    )


@require_POST
@login_required
def preview_context(request, pk):
    """The contract with what is still in the editor. Nothing is saved."""
    contract = _contract(request, pk, deleted=False)
    try:
        draft = _posted(request, draft_of(contract), template_of(contract.partner))
    except SectionsError as error:
        return JsonResponse({'message': str(error)}, status=400)
    contract.columns, contract.parties = draft.columns, draft.parties
    return _paper(request, contract, numbered_sections(draft.sections))


def _sample_contract(department):
    """What the template of an organisation shows: a client that has everything, and nothing filled in."""
    blank = '_' * 12
    return ContractNew(code='___', partner=department, summ=SAMPLE.total, client_company=Client_company(
        client_name=blank, address=blank, tin_number=blank, pinfl_number_if_yatt=blank, passport_series_number_if_yatt=blank,
        account_number=blank, bank_address=blank, mfo=blank, phone_number=blank, email=blank, head_of_company=blank))


@login_required
def contract_template(request, pk):
    """The points editor for what new contracts of an organisation start with. Contracts made before keep theirs."""
    departments = departments_of(request.user)
    department = get_object_or_404(departments, pk=pk)
    standard, typed = ContractTemplate(sections=standard_sections()), None
    if request.method == 'POST':
        try:
            with transaction.atomic():
                Department.objects.select_for_update(no_key=True).get(pk=pk)  # two people may save at the same moment
                template = template_of(department)
                current = draft_of(template)
                typed = _posted(request, current, standard)
                check_version(request.POST, current)
                changes = activity.document_changes(current, typed)
                if changes:
                    template.sections, template.columns, template.parties = with_keys(typed.sections), typed.columns, typed.parties
                    template.save()
                    activity.record(template, changes=changes)
            messages.success(request, _("Shablon saqlandi. Endi yangi shartnomalar shu matn bilan tuziladi."))
            return redirect('users:edit_department', pk=pk)
        except SectionsError as error:
            messages.error(request, str(error))

    others = departments.filter(contract_template__isnull=False).exclude(pk=pk).order_by('department_name')
    source = request.GET.get('from', '')
    if request.method == 'GET' and source.isdecimal():
        source = template_of(get_object_or_404(others, pk=source))
        typed = Draft(source.sections, source.columns, source.parties)
        messages.info(request, _("Quyida %(name)s shabloni. Tekshirib, “Saqlash” tugmasini bosing.") % {
            'name': source.department.department_name})

    template = template_of(department)
    return _points_editor(
        request, "contracts/template.html", draft_of(template), standard, _sample_contract(department), typed,
        department=department,
        others=others,
        save_url=reverse('contracts:template', args=[pk]),
        preview_url=reverse('contracts:preview_template', args=[pk]),
        back_url=reverse('users:edit_department', args=[pk]),
        put_back=_("Boshlang'ich matnga qaytarish"),
    )


@require_POST
@login_required
def preview_template(request, pk):
    """A sample contract with what is still in the editor. Nothing is saved."""
    department = get_object_or_404(departments_of(request.user), pk=pk)
    try:
        draft = _posted(request, draft_of(template_of(department)), ContractTemplate(sections=standard_sections()))
    except SectionsError as error:
        return JsonResponse({'message': str(error)}, status=400)
    contract = _sample_contract(department)
    contract.columns, contract.parties = draft.columns, draft.parties
    return _paper(request, contract, numbered_sections(draft.sections), lines=[SAMPLE])


def _saved_clause(clause):
    return {'id': clause.pk, 'html': simplify_html(clause.text)}


@require_POST
@login_required
def save_clause(request):
    text = clean_clause(request.POST.get('text'))
    if not text:
        return JsonResponse({'message': _("Band bo'sh.")}, status=400)
    clause = SavedClause.objects.filter(text=text).first() or SavedClause.objects.create(text=text, author=request.user)
    return JsonResponse(_saved_clause(clause))


@require_POST
@login_required
def delete_clause(request, pk):
    SavedClause.objects.filter(pk=pk).delete()
    return JsonResponse({})


def _deleted(request, contract):
    messages.error(request, _("%(code)s-shartnoma o'chirilgan.") % {'code': contract.code})
    return redirect('contracts:index')


@require_POST
def delete_contract(request, pk):
    with transaction.atomic():
        contract = _contract(request, pk, lock=True)
        if contract.deleted:
            return _deleted(request, contract)
        if contract.done_deal:
            messages.warning(request, _("%(code)s-shartnoma yopilgan, uni o'chirib bo'lmaydi.") % {'code': contract.code})
            return redirect('contracts:detail', pk=contract.pk)
        if didox_documents.is_locked(contract):
            return _in_didox(request, contract)
        contract.deleted = True
        contract.save(update_fields=['deleted', 'updated_at'])
    messages.success(request, _("%(code)s-shartnoma o'chirildi.") % {'code': contract.code})
    document = didox_documents.document_of(contract)
    if document and document.status == DidoxDocument.DRAFT:
        try:
            didox_documents.delete_draft(contract)  # nobody should sign it by mistake
        except DidoxError as error:
            messages.warning(request, _("Uning qoralamasi Didoxda qoldi, uni didox.uz da o'chiring. Sababi: %(reason)s") % {
                'reason': translate_stored(str(error))})
    return redirect('contracts:index')


@require_POST
@transaction.atomic
def close_contract(request, pk):
    contract = _contract(request, pk, lock=True)
    if contract.deleted:
        return _deleted(request, contract)
    if contract.status == ContractNew.CANCELED:
        messages.error(request, _("%(code)s-shartnoma avval bekor qilingan.") % {'code': contract.code})
    elif contract.status == ContractNew.CLOSED:
        messages.warning(request, _("%(code)s-shartnoma avval yopilgan.") % {'code': contract.code})
    else:
        contract.done_deal = True
        contract.save(update_fields=['done_deal', 'updated_at'])
        messages.success(request, _("%(code)s-shartnoma yopildi.") % {'code': contract.code})
        notify_contract_status(contract, "muvaffaqiyatli tasdiqlandi")
    return redirect('contracts:detail', pk=contract.pk)


@require_POST
@transaction.atomic
def cancel_contract(request, pk):
    contract = _contract(request, pk, lock=True)
    if contract.deleted:
        return _deleted(request, contract)
    if contract.canceled:
        messages.error(request, _("%(code)s-shartnoma avval bekor qilingan.") % {'code': contract.code})
    else:
        contract.canceled = True
        contract.save(update_fields=['canceled', 'updated_at'])
        messages.success(request, _("%(code)s-shartnoma bekor qilindi.") % {'code': contract.code})
        notify_contract_status(contract, "bekor qilindi")
    return redirect('contracts:detail', pk=contract.pk)


@login_required
def make_public_contract(request, pk):
    contract = _contract(request, pk)
    contract.make_public()
    messages.info(request, _("%(code)s-shartnoma uchun QR kod yaratildi. PDF va Word tayyor.") % {'code': contract.code})
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.

@login_required
def contract_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    return generate_contract_pdf(contract.pk)

@login_required
def contract_docx_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    return generate_contract_docx(contract.pk)

def contract_canceled_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    # The QR code printed on this document leads the client here, so a canceled
    # contract opens without a login, like the contract itself.
    if not contract.canceled and not request.user.is_authenticated:
        return redirect_to_login(request.path)
    return generate_contract_canceled_pdf(contract.pk)

@csrf_exempt
def public_contract_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    if not contract.is_public:
        return HttpResponse(_("Ushbu shartnoma ommaviy ko‘rinishda emas."), status=403)
    return generate_contract_pdf(contract.pk)
