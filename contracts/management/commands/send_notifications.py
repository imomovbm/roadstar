from django.core.management.base import BaseCommand

from contracts.notifications import deliver_due, run_sender


class Command(BaseCommand):
    help = "Send the contract e-mails and SMS that are due now. The site does this by itself."

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=50)
        parser.add_argument('--wait', action='store_true', help="go on until no message is waiting; the site uses this")

    def handle(self, *args, **options):
        if options['wait']:
            run_sender()
            return
        sent, not_sent = deliver_due(limit=options['limit'])
        if sent or not_sent:
            self.stdout.write(f"sent: {sent}, not sent: {not_sent}")
