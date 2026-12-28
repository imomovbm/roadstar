"""Finds a client's details at soliq.uz and Didox together, as our form fields."""
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as NotInTime

from django.db.models import Count

from . import didox, soliq
from .models import Client_company, Department

logger = logging.getLogger(__name__)

DIDOX_SECONDS = 10   # how long a found client may wait for the bank details


class LookupFailed(Exception):
    """Carries the text shown to the operator and the HTTP status to answer with."""

    def __init__(self, message, status, need_passport=False):
        super().__init__(message)
        self.status = status
        self.need_passport = need_passport


def find(kind, number, passport=''):
    """
    kind is 'company' (number is the INN), 'yatt' or 'person' (number is the JSHSHIR).
    soliq.uz needs a passport for the last two, Didox does not.
    """
    ask_soliq = kind == 'company' or bool(passport)
    if not ask_soliq and not didox.is_configured():
        raise LookupFailed("Pasport seriya va raqamini kiriting", 400, need_passport=True)

    pool = ThreadPoolExecutor(max_workers=1)
    job = pool.submit(didox.lookup, number) if didox.is_configured() else None
    pool.shutdown(wait=False)

    failure, from_soliq = LookupFailed("Ma'lumot topilmadi", 404), {}
    if ask_soliq:
        try:
            from_soliq = soliq.lookup_company(number) if kind == 'company' else (
                soliq.lookup_entrepreneur(number, passport))
        except soliq.SoliqError as error:
            failure = LookupFailed(str(error), error.status)

    from_didox = {}
    if job:
        try:
            from_didox = job.result(timeout=DIDOX_SECONDS) or {}
        except (didox.DidoxError, NotInTime, OSError) as error:  # OSError: the cache folder
            logger.warning("Didox lookup: %s", str(error) or "no answer in time")
            if not ask_soliq:
                failure = LookupFailed("Didox xizmati javob bermadi", 502)

    if not from_soliq and not from_didox:
        raise failure
    return _combine(kind, from_soliq, from_didox)


def _combine(kind, from_soliq, from_didox):
    if kind == 'person':
        # soliq.uz knows a person only as a YATT, so its name and address are those of the business.
        from_soliq = {**from_soliq, 'client_name': from_soliq.get('person_name'), 'address': '', 'head_of_company': ''}
        from_didox = {**from_didox, 'head_of_company': ''}
    elif kind == 'yatt' and from_didox:
        from_didox = {**from_didox, 'head_of_company': from_didox['head_of_company'] or from_didox['client_name']}
    fields = {key: from_soliq.get(key) or from_didox.get(key) or '' for key in {**from_didox, **from_soliq}}
    fields['bank_address'] = saved_bank_name(fields.get('mfo')) or fields.get('bank_address', '')
    sources = (('soliq.uz', from_soliq), ('Didox', from_didox))
    fields['source'] = ' va '.join(name for name, found in sources if found.get('client_name'))
    return fields


def saved_bank_name(mfo):
    """The bank name most often saved with this MFO, so that all contracts write it the same way."""
    for model in (Client_company, Department) if mfo else ():
        bank = (
            model.objects.filter(mfo=mfo).exclude(bank_address=None).exclude(bank_address='')
            .values('bank_address').annotate(uses=Count('id')).order_by('-uses', 'bank_address').first()
        )
        if bank:
            return bank['bank_address']
    return ''


def bank_name(mfo):
    return saved_bank_name(mfo) or didox.bank_name(mfo)
