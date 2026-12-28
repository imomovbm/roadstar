"""
Outgoing e-mail and SMS queue.

Views only write a row to ``Notification`` (fast, local, in the same transaction
as the contract). Delivery happens afterwards, outside the request:

* a short background thread starts right after the transaction commits;
* ``python manage.py send_notifications`` (cron) picks up everything the thread
  could not deliver: provider errors, or a web process that was stopped.

Rows are claimed with ``SELECT ... FOR UPDATE SKIP LOCKED``, so the thread and
cron can run at the same time without sending the same message twice.
"""
import logging
import smtplib
import threading
from datetime import date, timedelta

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from eskiz_sms import EskizSMS
from eskiz_sms.exceptions import BadRequest, InvalidCredentials

from .models import Notification

logger = logging.getLogger(__name__)

SMTP_TIMEOUT = 20  # seconds
# Wait before attempt 2, 3, 4 and 5. After the fifth failure the row is "failed".
RETRY_DELAYS = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2)]
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
# A row still "sending" after this long belongs to a process that died.
STALE_AFTER = timedelta(minutes=10)


class PermanentError(Exception):
    """Retrying cannot help; a person has to fix something first."""


# --------------------------------------------------------------------------
# Queueing (called from views)
# --------------------------------------------------------------------------

def _enqueue(contract, rows):
    """Queue rows. A failure here must never undo or block the contract."""
    if not rows:
        return
    try:
        with transaction.atomic():
            Notification.objects.bulk_create(rows)
    except Exception:
        logger.exception("Could not queue notifications for contract %s", contract.pk)
        return
    start_background_delivery()


def notify_contract_created(contract):
    client = contract.get_client()
    if client is None:
        return
    today = date.today()
    department = contract.partner.department_name
    rows = []
    if client.email:
        rows.append(Notification(
            contract=contract,
            channel=Notification.EMAIL,
            recipient=client.email,
            subject=f"{contract.code} shartnoma",
            body=(
                f"Hurmatli tadbirkor {client.client_name}, siz va "
                f"{department} bilan {today} da tuzilgan "
                f"summasi {contract.summ:,} so'm {contract.code} raqamli shartnoma imzolash uchun yuborildi. "
                f"Quyida biz sizga shartnomani ilova qilib yuboryapmiz."
            ),
            attach_pdf=True,
        ))
    if client.phone_number:
        link = ''
        if contract.public_token:
            link = f"https://roadstar.uz/contracts/public-pdf/{contract.public_token}/"
        # Eskiz moderates SMS texts: do not change this wording without
        # registering the new template with them first.
        rows.append(Notification(
            contract=contract,
            channel=Notification.SMS,
            recipient=client.phone_number,
            body=(
                f"Hurmatli tadbirkor {client.client_name}, siz va "
                f"{department} bilan {today} da tuzilgan "
                f"summasi {contract.summ:,} so'm {contract.code}-raqamli shartnoma imzolash uchun Didox orqali yuborildi. "
                f"Shartnomani yuklash: {link}"
            ),
        ))
    _enqueue(contract, rows)


def notify_contract_status(contract, status_text):
    """E-mail the client that the contract was confirmed or cancelled."""
    client = contract.get_client()
    if client is None or not client.email or contract.partner is None:
        return
    _enqueue(contract, [Notification(
        contract=contract,
        channel=Notification.EMAIL,
        recipient=client.email,
        subject=f"{contract.code} shartnoma",
        body=(
            f"Hurmatli {client.client_name} sizning {contract.partner.department_name} bilan "
            f"{contract.code} raqamli, {contract.summ} so'mli shartnomangiz {status_text}."
        ),
    )])


def resend(notification):
    """Queue a failed message again, to the client's current address."""
    client = notification.contract.get_client()
    if client is not None:
        current = client.email if notification.channel == Notification.EMAIL else client.phone_number
        notification.recipient = current or notification.recipient
    notification.status = Notification.PENDING
    notification.attempts = 0
    notification.next_attempt_at = timezone.now()
    notification.last_error = ''
    notification.save()
    start_background_delivery()


def start_background_delivery():
    if not settings.NOTIFICATIONS_BACKGROUND:
        return  # cron only

    def start():
        try:
            threading.Thread(target=_background_run, name="notifications", daemon=True).start()
        except RuntimeError:  # the host refused a new thread: cron will deliver
            logger.exception("Could not start the notification thread")

    transaction.on_commit(start)


def _background_run():
    try:
        deliver_due()
    except Exception:
        logger.exception("Background notification delivery stopped")
    finally:
        connection.close()


# --------------------------------------------------------------------------
# Delivery (background thread and cron)
# --------------------------------------------------------------------------

def _claim_next():
    now = timezone.now()
    with transaction.atomic():
        row = (
            Notification.objects
            .select_for_update(skip_locked=True)
            .filter(
                Q(status=Notification.PENDING, next_attempt_at__lte=now)
                | Q(status=Notification.SENDING, locked_at__lt=now - STALE_AFTER)
            )
            .order_by('next_attempt_at', 'pk')
            .first()
        )
        if row is None:
            return None
        row.status = Notification.SENDING
        row.attempts += 1
        row.locked_at = now
        row.save(update_fields=['status', 'attempts', 'locked_at'])
    return Notification.objects.select_related(
        'contract__partner', 'contract__client_company', 'contract__client_person'
    ).get(pk=row.pk)


def deliver_due(limit=50):
    """Send everything that is due. Returns (sent, not_sent)."""
    sent = not_sent = 0
    sms_client = None
    for _ in range(limit):
        row = _claim_next()
        if row is None:
            break
        try:
            if row.contract.deleted:
                raise PermanentError("Shartnoma o'chirilgan")
            if row.channel == Notification.EMAIL:
                _send_email(row)
            else:
                sms_client = sms_client or _sms_client()
                _send_sms(sms_client, row)
        except Exception as exc:
            not_sent += 1
            _record_failure(row, exc)
        else:
            sent += 1
            row.status = Notification.SENT
            row.sent_at = timezone.now()
            row.last_error = ''
            row.save(update_fields=['status', 'sent_at', 'last_error'])
    return sent, not_sent


def _record_failure(row, exc):
    permanent = isinstance(exc, (
        PermanentError, InvalidCredentials, BadRequest,
        smtplib.SMTPRecipientsRefused,
    ))
    row.last_error = (str(exc) or type(exc).__name__)[:500]
    if permanent or row.attempts >= MAX_ATTEMPTS:
        row.status = Notification.FAILED
    else:
        row.status = Notification.PENDING
        row.next_attempt_at = timezone.now() + RETRY_DELAYS[row.attempts - 1]
    row.save(update_fields=['status', 'last_error', 'next_attempt_at'])
    logger.warning(
        "Notification %s (%s) attempt %s failed: %s",
        row.pk, row.channel, row.attempts, row.last_error,
    )


def _send_email(row):
    department = row.contract.partner
    if department is None or not department.email or not department.app_password:
        raise PermanentError("Tashkilot uchun email yoki app parol kiritilmagan")

    message = EmailMessage(
        subject=row.subject,
        body=row.body,
        from_email=department.email,
        to=[row.recipient],
        connection=get_connection(
            host='smtp.gmail.com',
            port=587,
            username=department.email,
            password=department.app_password,
            use_tls=True,
            timeout=SMTP_TIMEOUT,
        ),
    )
    if row.attach_pdf:
        from .utils import generate_contract_pdf
        pdf = generate_contract_pdf(row.contract_id)
        name = f"{row.contract.get_client_name()}_{row.contract.code}.pdf"
        message.attach(name, pdf.getvalue(), "application/pdf")
    message.send(fail_silently=False)


def _sms_client():
    if not settings.ESKIZ_EMAIL or not settings.ESKIZ_PASSWORD:
        raise PermanentError(".env faylida ESKIZ_EMAIL va ESKIZ_PASSWORD yo'q")
    return EskizSMS(email=settings.ESKIZ_EMAIL, password=settings.ESKIZ_PASSWORD)


def _send_sms(client, row):
    client.send_sms(row.recipient, message=row.body, from_whom='4546', callback_url=None)
