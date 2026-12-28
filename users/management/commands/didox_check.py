"""List the fields Didox returns, without their values, so the output is safe to share."""
from django.core.management.base import BaseCommand, CommandError

from users import didox
from users.management.commands.soliq_fields import describe


class Command(BaseCommand):
    help = "Show which fields Didox returns for an INN or JSHSHIR. Values are hidden."

    def add_arguments(self, parser):
        parser.add_argument('number', help="INN or JSHSHIR")

    def handle(self, *args, number, **options):
        account = didox.account()
        if not account:
            raise CommandError("Didox is off. Turn it on at /users/didox first.")
        try:
            data = didox.fetch(account, number)
        except didox.DidoxError as error:
            raise CommandError(f"Didox: {error}")
        if data is None:
            raise CommandError("Didox does not know this number.")
        for path, kind in describe(data):
            self.stdout.write(f'{path}: {kind}')
