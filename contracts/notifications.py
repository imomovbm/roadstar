"""
Outgoing e-mail and SMS queue. It needs no cron job.

Views only write a row to ``Notification`` (fast, local, in the same transaction
as the contract). Delivery happens outside the request, in one background thread
of the web process:

* Saving a contract wakes the thread as soon as the transaction commits.
* If the provider fails, the thread sleeps until the next attempt is due and
  tries again. It ends when nothing is waiting.
* If the web process is stopped before that (restart, crash, or no visitors for
  a while), another process takes over: every process looks at the queue when it
  starts and then after visits to any page, at most once a minute. The visitor
  already has the page by then.
* If the answer of the provider is lost, the client may have the message already.
  It is not sent again by itself: the staff see it as failed and decide.

Rows are claimed with ``SELECT ... FOR UPDATE SKIP LOCKED``, so several web
processes can deliver at the same time without sending a message twice.
"""
import atexit
import logging
import re
import smtplib
import threading
import time
from contextlib import suppress
from datetime import timedelta
from email.utils import formataddr
from types import SimpleNamespace

import httpx
from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.db import connection, transaction
from django.db.models import Min, Q
from django.utils import timezone
from django.utils.translation import gettext_noop
from eskiz_sms import EskizSMS, request as eskiz_request
from eskiz_sms.exceptions import BadRequest, HTTPError, InvalidCredentials

from . import activity
from .models import Notification

logger = logging.getLogger(__name__)

SMTP_TIMEOUT = 20  # seconds
ESKIZ_TIMEOUT = httpx.Timeout(20, connect=10)
# Wait before attempt 2, 3, 4 and 5. After the fifth failure the row is "failed".
RETRY_DELAYS = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2)]
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
# A row still "sending" after this long belongs to a process that died.
STALE_AFTER = timedelta(minutes=10)
# How often visits make a web process look for messages left by a stopped one.
CHECK_INTERVAL = 60  # seconds


class _EskizConnection(httpx.Client):
    def __init__(self):
        super().__init__(timeout=ESKIZ_TIMEOUT)


# The library gives Eskiz only 5 seconds and has no setting for it.
eskiz_request.httpx = SimpleNamespace(Client=_EskizConnection, HTTPError=httpx.HTTPError)


class Unreachable(Exception):
    """No connection to the provider, or it did not let us in, so nothing was sent. The site tries again later."""


class PermanentError(Exception):
    """Retrying cannot help; a person has to fix something first."""


class MaybeSent(PermanentError):
    """The message was handed over, but no answer came. Trying again could bring it to the client twice."""

    def __init__(self):
        super().__init__(gettext_noop(
            "Javob kelmadi, xabar yetib borgan bo'lishi mumkin. Mijozga ikki marta ketmasligi uchun u o'zi qayta yuborilmaydi."))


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
    today = contract.created_date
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
            f"{contract.code} raqamli, {contract.current_summ} so'mli shartnomangiz {status_text}."
        ),
    )])


def resend(notification):
    """
    Send this message now, to the client's current address. A waiting one goes earlier: it is
    the same row, so its next automatic attempt does not come on top of this one.
    """
    client = notification.contract.get_client()
    if client is not None:
        current = client.email if notification.channel == Notification.EMAIL else client.phone_number
        notification.recipient = current or notification.recipient
    notification.status = Notification.PENDING
    notification.attempts = 0
    notification.next_attempt_at = timezone.now()
    notification.last_error = ''
    notification.read_at = notification.read_by = None  # another failure is news again
    notification.save()
    activity.record(notification.contract, 'resend', [[notification.channel, None, notification.recipient]])
    start_background_delivery()


def start_background_delivery():
    """Send as soon as the current transaction has committed."""
    if settings.NOTIFICATIONS_BACKGROUND:
        transaction.on_commit(worker.wake, robust=True)


# --------------------------------------------------------------------------
# The bell: failed messages that nobody has marked as read
# --------------------------------------------------------------------------

BELL_SIZE = 20


def bell(department_id):
    """{'rows': the latest ones, 'count': how many in all, 'now': the time of this list}"""
    now = timezone.now()
    unread = Notification.objects.filter(Notification.UNREAD, contract__partner_id=department_id)
    rows = list(unread.select_related('contract__client_company', 'contract__client_person').defer(
        'body', 'contract__sections', 'contract__columns').order_by('-pk')[:BELL_SIZE]) if department_id else []
    return {'rows': rows, 'count': len(rows) if len(rows) < BELL_SIZE else unread.count(), 'now': now}


# --------------------------------------------------------------------------
# Background thread
# --------------------------------------------------------------------------

class Worker:
    """The delivery thread of this web process: one at most, only while needed."""

    def __init__(self):
        self._lock = threading.Lock()  # a thread never ends while wake() counts on it
        self._wake = threading.Event()
        self._stopping = False
        self._thread = None

    def wake(self):
        """Look at the queue now, in the background. Returns immediately."""
        with self._lock:
            self._wake.set()
            if self._stopping or (self._thread and self._thread.is_alive()):
                return
            thread = threading.Thread(target=self._run, name='notifications', daemon=True)
            try:
                thread.start()
            except RuntimeError:  # the server is out of threads: a later visit tries again
                logger.exception("Could not start the notification thread")
            else:
                self._thread = thread

    def stop(self):
        """
        The web process is exiting. Let the message being sent finish, so that it
        is recorded and not sent again later. Passenger allows 60 seconds.
        """
        with self._lock:
            self._stopping = True
            self._wake.set()
            thread = self._thread
        if thread:
            thread.join(timeout=SMTP_TIMEOUT + 10)

    def _run(self):
        try:
            while not self._stopping:
                self._wake.clear()
                deliver_due(should_stop=lambda: self._stopping)
                delay = _seconds_until_next()
                connection.close()  # hold no database connection while asleep
                with self._lock:
                    if delay is None and not self._wake.is_set():
                        self._thread = None
                        return
                self._wake.wait(delay)
        except Exception:
            # For example, the database is down. The next visit starts a new thread.
            logger.exception("Background notification delivery stopped")
            with self._lock:
                self._thread = None
        finally:
            connection.close()


worker = Worker()
atexit.register(worker.stop)

_next_check = 0


def check_queue(**kwargs):
    """
    Look for messages that another web process left behind. Runs when a process
    starts (wsgi.py) and after each response has been sent (request_finished).
    """
    global _next_check
    now = time.monotonic()
    if settings.NOTIFICATIONS_BACKGROUND and now >= _next_check:
        _next_check = now + CHECK_INTERVAL
        worker.wake()


# --------------------------------------------------------------------------
# Delivery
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
            # New messages first: a provider that is down must not hold up the other one.
            .order_by('attempts', 'next_attempt_at', 'pk')
            .first()
        )
        if row is None:
            return None
        interrupted = row.status == Notification.SENDING
        row.status = Notification.SENDING
        row.attempts += 1
        row.locked_at = now
        row.save(update_fields=['status', 'attempts', 'locked_at'])
    row = Notification.objects.select_related(
        'contract__partner', 'contract__client_company', 'contract__client_person'
    ).get(pk=row.pk)
    row.interrupted = interrupted  # its process died while sending it
    return row


def _seconds_until_next():
    """How long until a waiting message can be claimed, or None if none waits."""
    waiting = Notification.objects.filter(
        status__in=[Notification.PENDING, Notification.SENDING]
    ).aggregate(
        retry=Min('next_attempt_at', filter=Q(status=Notification.PENDING)),
        locked=Min('locked_at', filter=Q(status=Notification.SENDING)),
    )
    due = []
    if waiting['retry']:
        due.append(waiting['retry'])
    if waiting['locked']:
        due.append(waiting['locked'] + STALE_AFTER)
    if not due:
        return None
    # At least a second: a row can be due but held by another process.
    return max(1, (min(due) - timezone.now()).total_seconds())


def deliver_due(limit=50, should_stop=lambda: False):
    """Send everything that is due. Returns (sent, not_sent)."""
    sent = not_sent = 0
    sms_client = None
    for _ in range(limit):
        if should_stop():
            break
        row = _claim_next()
        if row is None:
            break
        try:
            if row.contract.deleted:
                raise PermanentError(gettext_noop("Shartnoma o'chirilgan"))
            if row.interrupted:
                raise MaybeSent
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


def _is_permanent(exc):
    """True if trying again cannot help. SMTP 4xx and HTTP 5xx errors are temporary."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return all(code >= 500 for code, _ in exc.recipients.values())
    if isinstance(exc, BadRequest):
        # The library raises it for every HTTP error and keeps the code only in the text.
        code = re.search(r'status_code=(\d+)$', str(exc))
        return code is not None and code[1].startswith('4') and code[1] != '429'
    return isinstance(exc, (PermanentError, InvalidCredentials))


# What the staff read instead of the provider's own words, which stay in the log.
REASONS = {
    InvalidCredentials: gettext_noop(
        "Eskiz login yoki parolni qabul qilmadi. .env faylidagi ESKIZ_EMAIL va ESKIZ_PASSWORD ni tekshiring."),
    smtplib.SMTPAuthenticationError: gettext_noop(
        "Gmail tashkilotning emaili yoki app parolini qabul qilmadi. Ularni tashkilot ma'lumotlarida tekshiring."),
    smtplib.SMTPRecipientsRefused: gettext_noop(
        "Pochta serveri mijozning email manzilini qabul qilmadi. Manzilni tekshiring."),
}


def _record_failure(row, exc):
    row.last_error = (REASONS.get(type(exc)) or str(exc) or type(exc).__name__)[:500]
    if _is_permanent(exc) or row.attempts >= MAX_ATTEMPTS:
        row.status = Notification.FAILED
    else:
        row.status = Notification.PENDING
        row.next_attempt_at = timezone.now() + RETRY_DELAYS[row.attempts - 1]
    row.save(update_fields=['status', 'last_error', 'next_attempt_at'])
    logger.warning(
        "Notification %s (%s) attempt %s failed: %r",
        row.pk, row.channel, row.attempts, exc.__cause__ or exc,
    )


def _send_email(row):
    department = row.contract.partner
    own_gmail = department is not None and department.has_gmail
    if own_gmail:
        sender = {'from_email': department.email}
        server = get_connection(
            host='smtp.gmail.com',
            port=587,
            username=department.email,
            password=department.app_password,
            use_tls=True,
            use_ssl=False,  # the setting is for the site's mailbox
            timeout=SMTP_TIMEOUT,
        )
    elif settings.EMAIL_HOST_PASSWORD:
        # The client sees the name of the organisation, and answers to its own address if it has one.
        name, address = (department.department_name, department.email) if department else (None, None)
        sender = {
            'from_email': formataddr((name, settings.EMAIL_HOST_USER)),
            'reply_to': [address] if address else None,
        }
        server = get_connection(timeout=SMTP_TIMEOUT)
    else:
        raise PermanentError(gettext_noop(
            "Tashkilotning Gmaili ham, saytning umumiy pochtasi ham sozlanmagan, shuning uchun email yuborilmadi."))

    message = EmailMessage(subject=row.subject, body=row.body, to=[row.recipient], connection=server, **sender)
    if row.attach_pdf:
        from .paper import document_name
        from .utils import generate_contract_pdf
        pdf = generate_contract_pdf(row.contract_id)
        message.attach(document_name(row.contract, 'pdf'), pdf.getvalue(), "application/pdf")
    try:
        server.open()  # and sign in
    except smtplib.SMTPResponseException as exc:  # the server has answered, for example that the password is wrong
        if not own_gmail and isinstance(exc, smtplib.SMTPAuthenticationError):
            raise Unreachable(gettext_noop(
                "Saytning umumiy pochtasi parolni qabul qilmadi. .env faylidagi SITE_EMAIL_PASSWORD ni tekshiring.")) from exc
        raise
    except OSError as exc:  # smtplib's own errors are OSErrors too, and a certificate for another name
        raise Unreachable(
            gettext_noop("Gmail bilan bog'lanib bo'lmadi, shuning uchun email hali yuborilmadi.") if own_gmail else
            gettext_noop("Saytning umumiy pochtasi bilan bog'lanib bo'lmadi, shuning uchun email hali yuborilmadi. "
                         ".env faylidagi SITE_EMAIL_HOST ni tekshiring.")) from exc
    try:
        message.send(fail_silently=False)
    except smtplib.SMTPServerDisconnected as exc:
        raise MaybeSent from exc
    finally:
        with suppress(smtplib.SMTPException):  # the message is already accepted or refused
            server.close()


def _sms_client():
    if not settings.ESKIZ_EMAIL or not settings.ESKIZ_PASSWORD:
        raise PermanentError(gettext_noop(".env faylida ESKIZ_EMAIL va ESKIZ_PASSWORD yo'q"))
    return EskizSMS(email=settings.ESKIZ_EMAIL, password=settings.ESKIZ_PASSWORD)


def _send_sms(client, row):
    signed_in = False
    try:
        client.token.get()
        signed_in = True
        client.send_sms(row.recipient, message=row.body, from_whom='4546', callback_url=None)
    except HTTPError as exc:
        # The library keeps the reason only as the context. Without a connection nothing was sent.
        if signed_in and isinstance(exc.__context__, (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError)):
            raise MaybeSent from exc
        raise Unreachable(gettext_noop("Eskiz (SMS xizmati) bilan bog'lanib bo'lmadi, shuning uchun SMS hali yuborilmadi.")) from exc
