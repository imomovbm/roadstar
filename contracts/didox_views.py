"""The Didox buttons of the contract page. What they do is in didox_documents.py."""
import re
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _, gettext_noop
from django.views.decorators.http import require_POST

from roadstar_project.language import translate_stored
from users.didox import DidoxError
from . import didox_documents
from .models import ContractNew, DidoxDocument
from .paper import document_name, file_response
from .views import _contract


def _button(view):
    """Whatever happens, the person ends up on the page of the contract, with the reason when it failed."""
    @login_required
    @wraps(view)
    def wrapper(request, pk):
        contract = _contract(request, pk, deleted=False)
        try:
            response = view(request, contract)
        except DidoxError as error:
            messages.error(request, translate_stored(str(error)))
            response = None
        return response or redirect(reverse('contracts:detail', args=[pk]) + '#didox')
    return wrapper


def _step(view):
    """The same for eimzo.js, which gets the answer or the reason."""
    @require_POST
    @login_required
    @wraps(view)
    def wrapper(request, pk):
        try:
            return JsonResponse(view(request, _contract(request, pk, deleted=False)))
        except DidoxError as error:
            return JsonResponse({'error': translate_stored(str(error))}, status=422)
    return wrapper


@_step
def to_sign(request, contract):
    return didox_documents.to_sign(contract)


@_step
def sign(request, contract):
    doc_id, pkcs7, signature = (request.POST.get(name, '') for name in ('document', 'pkcs7', 'signature'))
    if not re.fullmatch(r'[0-9A-Za-z+/]{100,}={0,2}', pkcs7) or not re.fullmatch(r'[0-9A-Fa-f]{32,1024}', signature):
        raise DidoxError(gettext_noop("E-IMZO javobini o'qib bo'lmadi. E-IMZO dasturini yangilab, qaytadan imzolang."))
    didox_documents.sign(contract, doc_id, pkcs7, signature)
    messages.success(request, _("%(code)s-shartnoma imzolandi, Didox uni mijozga yuboradi.") % {'code': contract.code})
    return {}


@require_POST
@_button
def send(request, contract):
    if contract.status != ContractNew.OPEN:
        messages.warning(request, _("%(code)s-shartnoma ochiq emas, uni Didoxga yuborib bo'lmaydi.") % {'code': contract.code})
        return
    didox_documents.send(contract, request.user)
    messages.success(request, _("%(code)s-shartnoma Didoxga qoralama bo'lib tushdi. Endi uni imzolang.") % {'code': contract.code})


@require_POST
@_button
def check(request, contract):
    document = didox_documents.refresh(contract)
    if document is not None:
        messages.info(request, _("Didoxdagi holati: %(status)s.") % {'status': document.get_status_display()})


@require_POST
@_button
def delete_draft(request, contract):
    didox_documents.delete_draft(contract)
    messages.success(request, _("Didoxdagi qoralama o'chirildi."))


@_button
def pdf(request, contract):
    document = didox_documents.document_of(contract)
    if document is None or document.status not in DidoxDocument.WITH_CLIENT:
        raise Http404
    return file_response(didox_documents.pdf(contract), 'application/pdf', document_name(contract, 'pdf', suffix='(Didox)'))
