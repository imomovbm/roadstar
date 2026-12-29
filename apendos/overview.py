"""The start page: numbers of today, the findings, when and by whom the site is used."""
from collections import Counter
from datetime import timedelta

from django.contrib.auth.models import User
from django.db.models import Count, Max, Q
from django.utils import timezone

from contracts import activity
from contracts.models import ActivityLog
from users.listing import within_days
from . import findings
from .base import NIGHT, address_of, list_address, moment, night_hours
from .models import SiteError

FEED = 10   # entries in "what happens now"
DAYS = 14   # of the map of hours
MONTH = 30  # days of the table of people
LEVELS = 5  # shades of the map


def latest(count=FEED):
    entries = activity.describe(ActivityLog.objects.select_related('author', 'content_type', 'department').order_by('-pk')[:count])
    for entry in entries:
        entry.address = address_of(entry)
    return entries


def _hours(person):
    """The map: a row for each of the last days, a cell for each hour."""
    today = timezone.localdate()
    log = ActivityLog.objects.filter(within_days('created_at', today - timedelta(days=DAYS - 1), today))
    if person:
        log = log.filter(author=person)
    # Sorted into hours here: MariaDB may not know our time zone.
    counts = Counter(timezone.localtime(at).strftime('%Y-%m-%dT%H') for at in log.values_list('created_at', flat=True))
    most = max(counts.values(), default=0)
    who = {'author__id__exact': person.pk} if person else {}
    days = []
    for back in range(DAYS):
        day = today - timedelta(days=back)
        cells = []
        for hour in range(24):
            key = f'{day:%Y-%m-%d}T{hour:02}'
            count = counts[key]
            cells.append({
                'hour': hour, 'count': count, 'level': -(-count * LEVELS // most) if count else 0, 'night': hour >= NIGHT[0] or hour < NIGHT[1],
                'address': list_address(ActivityLog, created_at=key, **who) if count else None,
            })
        days.append({'day': day, 'cells': cells, 'count': sum(cell['count'] for cell in cells),
                     'address': list_address(ActivityLog, created_at=f'{day:%Y-%m-%d}', **who)})
    return {'days': days, 'hours': range(24), 'levels': range(LEVELS + 1), 'total': sum(counts.values())}


def _people():
    """What everybody did in the last month, the busiest first."""
    today = timezone.localdate()
    rows = list(ActivityLog.objects.filter(within_days('created_at', today - timedelta(days=MONTH - 1), today), author__isnull=False).values(
        'author').annotate(
        times=Count('pk'), made=Count('pk', filter=Q(event='create')), deleted=Count('pk', filter=Q(event='delete')),
        night=Count('pk', filter=night_hours('created_at', MONTH)), last=Max('created_at')).order_by('-times'))
    people = User.objects.in_bulk([row['author'] for row in rows])
    for row in rows:
        row['person'] = people[row['author']]
        row['share'] = round(100 * row['times'] / rows[0]['times'])
        row['last'] = moment(row['last'])
        row['look'] = address_of(row['person'])
        row['address'] = list_address(ActivityLog, author__id__exact=row['author'], created_at=str(MONTH))
        row['night_address'] = list_address(ActivityLog, author__id__exact=row['author'], created_at='night')
        row['deleted_address'] = list_address(ActivityLog, author__id__exact=row['author'], event__exact='delete', created_at=str(MONTH))
    return rows


def _chosen(request, people):
    wanted = request.GET.get('person', '')
    return next((row['person'] for row in people if str(row['author']) == wanted), None)


def context(request):
    today = timezone.localdate()
    yesterday = today - timedelta(days=1)
    work = ActivityLog.objects.filter(within_days('created_at', yesterday, today)).aggregate(
        today=Count('pk', filter=within_days('created_at', today, None)),
        yesterday=Count('pk', filter=within_days('created_at', None, yesterday)),
        people=Count('author', distinct=True, filter=within_days('created_at', today, None)))
    found, fine = findings.look()
    people = _people()
    person = _chosen(request, people)
    return {
        'work': work, 'found': found, 'fine': fine, 'groups': [
            ('bugs', [row for row in found if row['group'] == 'bugs']), ('misuse', [row for row in found if row['group'] == 'misuse'])],
        'errors': SiteError.objects.filter(solved_at=None).count(), 'errors_address': list_address(SiteError, state='open'),
        'today_address': list_address(ActivityLog, created_at='today'),
        'active_users': User.objects.filter(is_active=True).count(), 'users_address': list_address(User, last_login='today'),
        'map': _hours(person), 'people': people, 'chosen': person, 'month': MONTH, 'log_address': list_address(ActivityLog),
        'feed': latest(), 'checked_at': timezone.localtime(),
    }
