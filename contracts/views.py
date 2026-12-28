import re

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
from users.decorators import department_required, departments_of, is_superadmin, may_open
from users.listing import paginate, period_presets, requested_period, xlsx_response
from users.models import Client_company, Client_Person, Department, UserProfile
from . import activity
from .clauses import clean_clause, plain_text, simplify_html
from .columns import SAMPLE, columns_for_editor, extra_inputs, read_columns
from .goods import contract_columns, contract_lines, goods_table
from .message_views import page_before
from .models import (
    Agreement, AgreementContext, ContractNew, ContractTemplate, Notification, SavedClause,
)
from .notifications import notify_contract_status, resend
from .paper import parties
from .sections import (
    SectionsError, check_version, contract_sections, last_number, numbered_sections, read_posted,
    standard_for_editor, standard_sections, template_of, version, with_keys,
)
from .services import create_contract, update_contract
from .utils import (
    PLACE, SUBJECT, SUBJECT_CLAUSES, agreement_qr_url, contract_qr_url, generate_agreement_pdf,
    generate_contract_canceled_pdf, generate_contract_docx, generate_contract_pdf, intro_text, qr_base64, total_text,
)


CONTRACT_SEARCH = [
    'code', 'manager',
    'client_company__client_name', 'client_company__tin_number', 'client_company__phone_number',
    'client_person__client_name', 'client_person__pinfl', 'client_person__tin_number', 'client_person__phone_number',
]


def _contract(request, pk, **conditions):
    """The contract, or "not found" when it belongs to an organisation that this person may not open."""
    contract = get_object_or_404(ContractNew, pk=pk, **conditions)
    if not may_open(request.user, contract.partner_id):
        raise Http404
    return contract


def _client_number(contract):
    """INN, or JSHSHIR for a client without INN."""
    if contract.client_company:
        return contract.client_company.tin_number or contract.client_company.pinfl_number_if_yatt or ''
    if contract.client_person:
        return contract.client_person.tin_number or contract.client_person.pinfl or ''
    return ''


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

    filters = ContractNew.STATUS_FILTERS
    counts = contracts.aggregate(all=Count('id'), **{key: Count('id', filter=q) for key, q in filters.items()})
    status = request.GET.get('contract_status')
    if status in filters:
        contracts = contracts.filter(filters[status])
    else:
        status = 'all'
    contracts = contracts.select_related(
        'author', 'partner', 'client_company', 'client_person').defer('sections').order_by('-id')

    if request.GET.get('export') == 'xlsx':
        return xlsx_response(
            '%s-%s.xlsx' % (_('shartnomalar'), timezone.localdate()),
            [_('Raqami'), _('Sana'), _('Holati'), _('Mijoz'), _('INN / JSHSHIR'), _('Telefon'), _("Summa (so'm)"), _("shundan QQS 12% (so'm)"),
             _('Menejer'), _('Muallif'), _('Sotuvchi')],
            ([c.code, c.created_date, str(c.status_label), c.get_client_name(), _client_number(c), c.get_phone_number(),
              c.summ or 0, round((c.summ or 0) / 112 * 12), c.manager, c.author.username if c.author else '',
              c.partner.department_name] for c in contracts.iterator()),
            [10, 12, 15, 40, 17, 18, 18, 20, 20, 16, 30],
        )

    return render(request, "contracts/index.html", {
        "profile": request.profile,
        "page": paginate(request, contracts),
        "summ": contracts.order_by().aggregate(total=Sum('summ'))['total'],
        "query": query,
        "status": status,
        "tabs": [('all', _('Barchasi'), counts['all'], 'files')] + [
            (key, label, counts[key], icon) for key, (label, icon) in STATUS_TABS.items()],
        "start": start,
        "end": end,
        "presets": period_presets(),
        "is_filtered": bool(query or start or end or status != 'all'),
    })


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
        except (IntegrityError, DataError):
            messages.error(request, SAVE_ERROR)
            return redirect(request.path)
        return redirect('contracts:detail', pk=contract.pk)

    return render(request, CREATE_TEMPLATES[kind], {
        "profile": profile, "kind": kind, **_new_contract_context(request, profile, kind),
    })


def _product_options(products):
    return [{'id': p.pk, 'name': p.item_name or '', 'code': p.code or p.cypher_code or '', 'cost': p.default_cost}
            for p in products.order_by('item_name')]


def _blank_row(columns):
    return {'amount': 1, 'extras': extra_inputs(columns)}


def _item_rows(contract, columns):
    """The products of a contract for the form of a contract with these columns, which may be another one."""
    return [{'id': ci.item_id, 'name': ci.item.item_name, 'cost': ci.cost, 'amount': ci.amount, 'note': ci.note,
             'extras': extra_inputs(columns, ci.extra)}
            for ci in contract.contract_items.select_related('item').order_by('pk')]


def _new_contract_context(request, profile, kind):
    """
    An empty form, or one filled from ?copy=<contract> (client and items) or
    ?client=<id> (client only).
    """
    columns = template_of(profile.department).columns
    blank_row = _blank_row(columns)
    context = {'rows': [blank_row], 'blank_row': blank_row}
    model, name = (Client_Person, 'person') if kind == 'person' else (Client_company, 'client')
    source = request.GET.get('copy', '')
    client_id = request.GET.get('client', '')
    if source.isdigit():
        contract = ContractNew.objects.filter(pk=source, deleted=False).first()
        if contract and not may_open(request.user, contract.partner_id):
            contract = None
        client = contract and (contract.client_person if kind == 'person' else contract.client_company)
        if client:
            context.update({name: client, 'rows': _item_rows(contract, columns) or context['rows'], 'copied_from': contract})
    elif client_id.isdigit():
        context[name] = model.objects.filter(pk=client_id).first()

    used = [row['id'] for row in context['rows'] if row.get('id')]
    context['products'] = _product_options(Mahsulot.objects.filter(
        Q(deleted=False, category=profile.department.category) | Q(pk__in=used)))
    return context


def _edit_contract_view(request, pk, kind):
    profile = request.profile
    contract = _contract(request, pk)
    if contract.done_deal:
        return redirect('contracts:detail', pk=contract.pk)

    if request.method == 'POST':
        try:
            update_contract(profile.department, contract, request.POST, kind)
        except (IntegrityError, DataError):
            messages.error(request, SAVE_ERROR)
            return redirect(request.path)
        messages.success(request, _("%(code)s-shartnoma saqlandi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)

    rows, blank_row = _item_rows(contract, contract.columns), _blank_row(contract.columns)
    return render(request, CREATE_TEMPLATES[kind], {
        "profile": profile,
        "kind": kind,
        "contract": contract,
        "client": contract.client_company,
        "person": contract.client_person,
        "rows": rows or [blank_row],
        "blank_row": blank_row,
        "products": _product_options(Mahsulot.objects.filter(Q(deleted=False) | Q(pk__in=[row['id'] for row in rows]))),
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
def resend_notification(request, pk):
    notification = get_object_or_404(
        Notification.objects.select_related('contract'), pk=pk, contract__deleted=False
    )
    if not may_open(request.user, notification.contract.partner_id):
        raise Http404
    if notification.status == Notification.FAILED:
        resend(notification)
        messages.success(request, _("Xabar navbatga qo'yildi va tez orada qayta yuboriladi."))
    return redirect(page_before(request, reverse('contracts:detail', args=[notification.contract_id])))


@login_required
def contract_detail(request, pk):
    
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    # print(ContractNew.objects.filter(pk=pk))
        # Only fetch contracts that are not deleted
    contract = _contract(request, pk, deleted=False)
    notifications = list(contract.notifications.select_related('read_by').order_by('pk'))
    client_kind = 'person' if contract.client_person else 'company'
    if contract.client_company and contract.client_company.pinfl_number_if_yatt:
        client_kind = 'yatt'

    return render(request, "contracts/detail.html", {
        "notifications": notifications,
        "messages_sent": any(n.status == Notification.SENT for n in notifications),
        "messages_failed": any(n.status == Notification.FAILED for n in notifications),
        "messages_unread": any(n.status == Notification.FAILED and not n.read_at for n in notifications),
        "agreements": contract.agreement.filter(deleted=False).order_by('pk'),
        "client_kind": client_kind,
        "profile": profile,
        "sees_log": is_superadmin(request.user),
        **_paper_context(contract, contract_sections(contract)),
        "qr": qr_base64(contract_qr_url(contract)),
    })


def _paper_context(contract, sections, lines=None):
    """What _paper.html needs. The texts and the table are the ones of the PDF and the Word file."""
    table = goods_table(contract_lines(contract) if lines is None else lines, contract_columns(contract))
    return {
        "contract": contract, "sections": sections, "last": last_number(sections),
        "place": PLACE, "intro": intro_text(contract), "subject": SUBJECT, "subject_clauses": SUBJECT_CLAUSES,
        "table": table, "total": total_text(table), "sides": parties(contract),
    }


def _paper(request, contract, sections, lines=None):
    """The contract as the client gets it, with the given text."""
    return render(request, "contracts/_paper.html", _paper_context(contract, sections, lines))


def _points_editor(request, template, current, standard, typed=None, **context):
    """
    The page of the points editor. `current` is what is stored: (sections, columns), and `typed` the same from
    a user whose text is not saved yet. `standard` is the template with what the user can go back to.
    """
    sections, columns = (numbered_sections(typed[0]), typed[1]) if typed else current
    return render(request, template, {
        "sections": sections,
        "columns": columns_for_editor(columns, standard.columns),
        "version": version(*current),
        "last": last_number(sections),
        "unsaved": bool(typed),
        "standard": standard_for_editor(standard.sections),
        "saved": [_saved_clause(clause) for clause in SavedClause.objects.order_by('-pk')[:200]],
        **context,
    })


def _posted(request, current, standard):
    """(sections, columns) as the points editor sent them, checked. Raises SectionsError."""
    sections, columns = current
    if 'columns' in request.POST:  # a page opened before the table could be edited does not send them
        columns = read_columns(request.POST['columns'])
    return read_posted(request.POST, sections, standard.sections), columns


@login_required
def contract_context(request, pk):
    """The points editor: the whole text of a contract and the columns of its table on one page."""
    contract = _contract(request, pk, deleted=False)
    if contract.status != ContractNew.OPEN:
        messages.warning(request, _("%(code)s-shartnoma ochiq emas, matnini o'zgartirib bo'lmaydi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)

    standard, typed = template_of(contract.partner), None
    if request.method == 'POST':
        try:
            with transaction.atomic():
                contract = ContractNew.objects.select_for_update().get(pk=contract.pk)
                current = contract_sections(contract), contract.columns
                typed = _posted(request, current, standard)
                check_version(request.POST, *current)
                changes = activity.document_changes(current, typed)
                if changes:
                    contract.sections, contract.columns = typed
                    contract.save(update_fields=['sections', 'columns', 'updated_at'])
                    activity.record(contract, changes=changes)
            messages.success(request, _("Shartnoma matni saqlandi."))
            return redirect('contracts:detail', pk=contract.pk)
        except SectionsError as error:
            messages.error(request, str(error))

    return _points_editor(
        request, "contracts/context.html", (contract_sections(contract), contract.columns), standard, typed,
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
    """The contract with the text and the table that are still in the editor. Nothing is saved."""
    contract = _contract(request, pk, deleted=False)
    try:
        sections, columns = _posted(request, (contract_sections(contract), contract.columns), template_of(contract.partner))
    except SectionsError as error:
        return JsonResponse({'message': str(error)}, status=400)
    contract.columns = columns
    return _paper(request, contract, numbered_sections(sections))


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
                current = numbered_sections(template.sections), template.columns
                typed = _posted(request, current, standard)
                check_version(request.POST, *current)
                changes = activity.document_changes(current, typed)
                if changes:
                    template.sections, template.columns = with_keys(typed[0]), typed[1]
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
        typed = source.sections, source.columns
        messages.info(request, _("Quyida %(name)s shabloni. Tekshirib, “Saqlash” tugmasini bosing.") % {
            'name': source.department.department_name})

    template = template_of(department)
    return _points_editor(
        request, "contracts/template.html", (numbered_sections(template.sections), template.columns), standard, typed,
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
    """A sample contract with the text and the table that are still in the editor. Nothing is saved."""
    department = get_object_or_404(departments_of(request.user), pk=pk)
    try:
        template = template_of(department)
        sections, columns = _posted(request, (template.sections, template.columns), ContractTemplate(sections=standard_sections()))
    except SectionsError as error:
        return JsonResponse({'message': str(error)}, status=400)
    blank = '_' * 12
    contract = ContractNew(code='___', partner=department, summ=SAMPLE.total, columns=columns, client_company=Client_company(
        client_name=blank, address=blank, tin_number=blank, account_number=blank, bank_address=blank, mfo=blank,
        phone_number=blank, head_of_company=blank))
    return _paper(request, contract, numbered_sections(sections), lines=[SAMPLE])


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


@require_POST
def delete_contract(request, pk):
    contract = _contract(request, pk)
    if contract.done_deal == True:
        messages.warning(request, _("%(code)s-shartnoma yopilgan, uni o'chirib bo'lmaydi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)
    contract.deleted = True
    contract.save()
    messages.success(request, _("%(code)s-shartnoma o'chirildi.") % {'code': contract.code})
    return redirect('contracts:index')
# You can also use messages.warning, messages.info, or messages.error.

    

@require_POST
def close_contract(request, pk):
    contract = _contract(request, pk)
    if contract.deleted == True:
        messages.error(request, _("%(code)s-shartnoma o'chirilgan.") % {'code': contract.code})
        return redirect('contracts:index')
    contract.done_deal = True
    contract.save()
    messages.success(request, _("%(code)s-shartnoma yopildi.") % {'code': contract.code})
    notify_contract_status(contract, "muvaffaqiyatli tasdiqlandi")
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.

@require_POST
def cancel_contract(request, pk):
    contract = _contract(request, pk)
    if contract.canceled == True:
        messages.error(request, _("%(code)s-shartnoma avval bekor qilingan.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)
    contract.canceled = True
    contract.save()

    messages.success(request, _("%(code)s-shartnoma bekor qilindi.") % {'code': contract.code})
    notify_contract_status(contract, "bekor qilindi")
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.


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

@login_required
def add_additional_view(request, pk):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    contract = _contract(request, pk, deleted=False)
    subparagraphs_to_edit = []

    if not request.POST.getlist('items[]'):
        messages.warning(request, _("Qo'shimcha kelishuv uchun kamida bitta bandni tanlang."))
        return redirect('contracts:detail', pk=contract.pk)

    if request.method == "POST":
        selected_items = request.POST.getlist('items[]')
        selected_subparagraphs = []
        for val in selected_items:
            para_num, subkey = map(int, val.split('-'))
            selected_subparagraphs.append((para_num, subkey))

        texts = {(section['number'], clause['key']): clause['text']
                 for section in contract_sections(contract) for clause in section['clauses']}
        for para_num, subkey in selected_subparagraphs:
            subparagraphs_to_edit.append({
                "key": f"{para_num}_{subkey}",
                "number": f"{para_num}.{subkey}",
                "text": texts.get((para_num, subkey), ""),
            })

    return render(request, "contracts/create_new_additional.html", {
        "profile": profile,
        "contract": contract,
        "subparagraphs_to_edit": subparagraphs_to_edit,
    })


@login_required
def save_additional_view(request, pk):
    contract = _contract(request, pk, deleted=False)
    if request.method != 'POST':
        return redirect('contracts:detail', pk=contract.pk)

    clauses = []
    for key, value in request.POST.items():
        match = re.fullmatch(r'text_(\d+)_(\d+)', key)
        text = clean_clause(value) if match else ''
        if text:
            clauses.append((f"{match[1]}.{match[2]}", text))
    if not clauses:
        messages.warning(request, _("Kelishuv saqlanmadi: bandlar matni bo'sh."))
        return redirect('contracts:detail', pk=contract.pk)

    with transaction.atomic():
        latest = Agreement.objects.filter(contract=contract).order_by('-id').first()
        agreement = Agreement.objects.create(contract=contract, code=(latest.code or 0) + 1 if latest else 1)
        AgreementContext.objects.bulk_create([
            AgreementContext(agreement_num=agreement, paragraph_number=number, paragraph_text=text)
            for number, text in clauses
        ])
        activity.record(agreement, changes=[[f'point {number}', None, plain_text(text)] for number, text in clauses])
    messages.success(request, _("Qo'shimcha kelishuv saqlandi."))
    return redirect('contracts:additional', pk=contract.pk, num=agreement.pk)


@login_required
def additional_view(request, pk, num):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    contract = _contract(request, pk, deleted=False)
    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    context_of_additional = AgreementContext.objects.filter(agreement_num=additional, deleted=False)

    return render(request, "contracts/additional_agreement.html", {
        "profile": profile,
        "contract": contract,
        "additional": additional,
        "context": context_of_additional,
        "sides": parties(contract),
        "qr": qr_base64(agreement_qr_url(contract, additional)),
    })

@login_required
def agreement_pdf_view(request, token, num):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    return generate_agreement_pdf(contract.pk, additional.pk)

@csrf_exempt
def public_agreement_pdf_view(request, token, num):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    if not additional.is_public:
        return HttpResponse(_("Ushbu shartnoma ommaviy ko‘rinishda emas."), status=403)
    return generate_agreement_pdf(contract.pk, additional.pk)


@login_required
def make_public_agreement(request, pk, num):
    contract = _contract(request, pk)
    if not contract.is_public:
        contract.make_public()

    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    additional.is_public = True
    additional.save()

    messages.success(request, _("%(code)s-kelishuv uchun QR kod yaratildi. PDF tayyor.") % {'code': additional.code})
    return redirect('contracts:additional', pk=contract.pk, num=additional.pk)
# You can also use messages.warning, messages.info, or messages.error.