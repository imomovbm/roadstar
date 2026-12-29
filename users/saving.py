"""What the forms share: saving without an error page, and the way back to the page of the form."""
from django.contrib import messages
from django.db import DataError, IntegrityError, connections, transaction
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _


def save_checked(request, *objects, taken=''):
    """
    Save all or nothing, and explain what is wrong instead of failing with an error page.
    `taken` is the message for a number that belongs to somebody else.
    """
    try:
        with transaction.atomic():
            for obj in objects:
                obj.save()
    except IntegrityError:
        messages.error(request, taken or _("Saqlanmadi: maydonlardan biri noto'g'ri to'ldirilgan."))
    except DataError:
        messages.error(request, _("Saqlanmadi: maydonlardan biri juda uzun yoki raqam juda katta."))
    else:
        return True
    return False


def for_update(rows):
    """
    Lock the rows until the end of the transaction. PostgreSQL then locks no joined rows, and lets others still save
    something that points to these. MariaDB has neither option.
    """
    can = connections[rows.db].features
    return rows.select_for_update(no_key=can.has_select_for_no_key_update, of=('self',) if can.has_select_for_update_of else ())


def own_address(request, address):
    """The address if it is a page of this site, else None."""
    return address if url_has_allowed_host_and_scheme(address, {request.get_host()}) else None


def page_before(request, otherwise):
    """The page of this site that the button was on."""
    return own_address(request, request.META.get('HTTP_REFERER', '')) or otherwise
