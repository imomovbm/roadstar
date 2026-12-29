from django.core.management.base import BaseCommand

from contracts.didox_documents import check_due


class Command(BaseCommand):
    help = "Ask Didox for the new statuses of its documents. The site does this by itself."

    def handle(self, *args, **options):
        check_due()
