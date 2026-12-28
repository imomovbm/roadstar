"""List the fields soliq.uz returns, without their values, so the output is safe to share."""
from django.core.management.base import BaseCommand, CommandError

from users import soliq


def describe(data, path=''):
    if isinstance(data, dict):
        for key, value in data.items():
            yield from describe(value, f'{path}.{key}' if path else key)
    elif isinstance(data, list) and data:
        yield from describe(data[0], f'{path}[]')
    else:
        yield path, 'empty' if data in (None, '', []) else type(data).__name__


class Command(BaseCommand):
    help = "Show which fields soliq.uz returns for an INN, or for a JSHSHIR and passport. Values are hidden."

    def add_arguments(self, parser):
        parser.add_argument('number', help="INN, or the JSHSHIR of a YATT")
        parser.add_argument('passport', nargs='?', help="needed with a JSHSHIR, for example AA1234567")

    def handle(self, *args, number, passport=None, **options):
        try:
            data = soliq.fetch_entrepreneur(number, passport) if passport else soliq.fetch_company(number)
        except soliq.SoliqError as error:
            raise CommandError(str(error))
        for path, kind in describe(data):
            self.stdout.write(f'{path}: {kind}')
