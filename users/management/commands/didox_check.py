"""Check the Didox settings, and allow logging in again after a refused password."""
from django.core.management.base import BaseCommand, CommandError

from users import didox
from users.management.commands.soliq_fields import describe


class Command(BaseCommand):
    help = "Log in to Didox once and show which fields it returns for an INN or JSHSHIR. Values are hidden."

    def add_arguments(self, parser):
        parser.add_argument('number', nargs='?', help="INN or JSHSHIR to look up")

    def handle(self, *args, number=None, **options):
        if not didox.is_configured():
            raise CommandError("Set DIDOX_PARTNER_TOKEN, DIDOX_LOGIN and DIDOX_PASSWORD in .env first.")
        try:
            didox.login(retry_refused=True)
            self.stdout.write("Login: OK")
            data = didox.fetch(number) if number else None
        except (didox.DidoxError, OSError) as error:
            raise CommandError(f"Didox: {error}")
        if number and data is None:
            raise CommandError("Didox does not know this number.")
        for path, kind in describe(data or {}):
            self.stdout.write(f'{path}: {kind}')
