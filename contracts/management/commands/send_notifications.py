from django.core.management.base import BaseCommand

from contracts.notifications import deliver_due


class Command(BaseCommand):
    help = "Send queued contract e-mails and SMS that are due (run it from cron)."

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=50)

    def handle(self, *args, **options):
        sent, not_sent = deliver_due(limit=options['limit'])
        if sent or not_sent:
            self.stdout.write(f"sent: {sent}, not sent: {not_sent}")
