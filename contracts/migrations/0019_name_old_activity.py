from django.db import migrations
from django.db.models import OuterRef, Subquery, Value
from django.db.models.functions import Coalesce, Concat


def name_old_entries(apps, schema_editor):
    """Entries from before the log page know only the id of the contract and of the person."""
    ActivityLog = apps.get_model('contracts', 'ActivityLog')
    ContractNew = apps.get_model('contracts', 'ContractNew')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    User = apps.get_model('auth', 'User')

    contracts = ContentType.objects.filter(app_label='contracts', model='contractnew').values('pk')
    contract = ContractNew.objects.filter(pk=OuterRef('object_id'))
    author = User.objects.filter(pk=OuterRef('author_id'))
    ActivityLog.objects.filter(label='').update(
        author_name=Coalesce(Subquery(author.values('username')[:1]), Value('')))
    ActivityLog.objects.filter(label='', content_type__in=contracts).update(
        label=Coalesce(Subquery(contract.annotate(name=Concat(Value('№ '), 'code')).values('name')[:1]), Value('')),
        department_id=Subquery(contract.values('partner_id')[:1]))


class Migration(migrations.Migration):
    # Apart from 0018: PostgreSQL does not change the columns and the rows of a table in one transaction.
    dependencies = [
        ('contracts', '0018_activity_and_read'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]
    operations = [migrations.RunPython(name_old_entries, migrations.RunPython.noop)]
