"""
Move all data of the site to another database, for example from PostgreSQL to MariaDB:

    python manage.py site_data save roadstar.jsonl.gz     with the old database in .env
    python manage.py site_data load roadstar.jsonl.gz     with the new, empty database in .env

`load` reads everything back and compares it with the file. If one value differs, nothing stays in the new database.
"""
import gzip
import json
import os
import tempfile
from collections import Counter
from datetime import datetime
from itertools import zip_longest

from django.apps import apps
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import Error, connection, models, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.functions import Lower

from contracts.models import ContractNew

ENDING = '.jsonl.gz'


class Encoder(DjangoJSONEncoder):
    """Django's own drops the last three digits of a time, so what comes back would not be the same."""

    def default(self, value):
        return value.isoformat() if isinstance(value, datetime) else super().default(value)


def write(path):
    # Everything but the open sessions: people sign in again once.
    kinds = [(app, None) for app in apps.get_app_configs() if app.label != 'sessions']
    objects = (row for model in serializers.sort_dependencies(kinds, allow_cycles=True) if not model._meta.proxy
               for row in model._base_manager.order_by('pk').iterator(chunk_size=1000))
    with gzip.open(path, 'wt', encoding='utf-8') as file:
        serializers.serialize('jsonl', objects, stream=file, cls=Encoder)


def rows(path):
    with gzip.open(path, 'rt', encoding='utf-8') as lines:
        for line in lines:
            if line.strip():
                row = json.loads(line)
                for field in apps.get_model(row['model'])._meta.many_to_many:
                    row['fields'][field.name].sort()  # a database returns these in any order
                yield row


def same_in_capitals():
    """Unique texts that differ only in capital letters. PostgreSQL keeps both, MariaDB takes only one."""
    for model in apps.get_models():
        for field in model._meta.concrete_fields:
            if field.unique and isinstance(field, models.CharField):
                texts = model._base_manager.annotate(low=Lower(field.name)).values('low').annotate(n=models.Count('pk'))
                for text in texts.filter(n__gt=1, low__isnull=False).values_list('low', flat=True):
                    yield f'{model._meta.label}.{field.name}: {text}'


class Command(BaseCommand):
    help = "Save all data of the site to a file, or load such a file into a new, empty database."

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['save', 'load'])
        parser.add_argument('file', help=f'its name ends in {ENDING}')

    def handle(self, *args, action, file, **options):
        if not file.endswith(ENDING):
            raise CommandError(f"The name of the file must end in {ENDING}")
        path = os.path.abspath(file)
        getattr(self, action)(path)
        for name, number in sorted(Counter(row['model'] for row in rows(path)).items()):
            self.stdout.write(f'{number:>8}  {name}')
        done = "Saved to" if action == 'save' else "Loaded and compared, every value is the same:"
        self.stdout.write(self.style.SUCCESS(f"{done} {file}"))

    def save(self, path):
        if os.path.exists(path):
            raise CommandError("This file exists already. Choose another name.")
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            raise CommandError("The database is older than the code. Run `python manage.py migrate` first.")
        if twice := list(same_in_capitals()):
            raise CommandError("These differ only in capital letters. Change one of each on the site first:\n" + '\n'.join(twice))
        with transaction.atomic():
            if connection.vendor == 'postgresql':  # one moment for all tables, also while somebody works on the site
                connection.cursor().execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            write(path)
        os.chmod(path, 0o600)  # it holds the clients and the passwords of the e-mail accounts

    def load(self, path):
        if not os.path.exists(path):
            raise CommandError("There is no such file.")
        self.prepare()
        if User.objects.exists() or ContractNew.objects.exists():
            raise CommandError("This database already has users or contracts. Load into an empty one.")
        try:
            with transaction.atomic():
                ContentType.objects.all().delete()  # `migrate` made these. The file has them under their old numbers.
                call_command('loaddata', path, verbosity=0)
                self.compare(path)
        except Error as error:
            raise CommandError(f"Nothing was loaded. The database said: {error}")
        finally:
            ContentType.objects.clear_cache()

    def prepare(self):
        """Make the tables. A new database of a hosting may be set to an alphabet without Cyrillic letters."""
        if connection.vendor == 'mysql':
            with connection.cursor() as cursor:
                name = connection.ops.quote_name(connection.settings_dict['NAME'])
                if not connection.introspection.table_names(cursor):
                    cursor.execute(f'ALTER DATABASE {name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')
                cursor.execute('SELECT @@character_set_database')
                if cursor.fetchone()[0] != 'utf8mb4':
                    raise CommandError("The tables were made without Cyrillic letters. Delete the database, create it again "
                                       "and run this command before any other.")
        call_command('migrate', verbosity=0, interactive=False)

    def compare(self, path):
        with tempfile.TemporaryDirectory() as folder:
            copy = os.path.join(folder, 'copy' + ENDING)
            write(copy)
            for old, new in zip_longest(rows(path), rows(copy)):
                if old != new:
                    row = old or new
                    raise CommandError(f"Nothing was loaded: {row['model']} number {row['pk']} is not the same in the new database.")
