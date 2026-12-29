"""The Didox buttons of the contract page. What they do is in didox_documents.py."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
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


@require_POST
@_button
def send(request, contract):
    if contract.status != ContractNew.OPEN:
        messages.warning(request, _("%(code)s-shartnoma ochiq emas, uni Didoxga yuborib bo'lmaydi.") % {'code': contract.code})
        return
    didox_documents.send(contract, request.user)
    messages.success(request, _("%(code)s-shartnoma Didoxga qoralama bo'lib tushdi. Endi uni didox.uz da imzolang.") % {'code': contract.code})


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
