from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("contracts", "0023_goods_in_agreements"),
    ]

    # Contracts that exist get True and keep the names that were signed, new ones get False.
    operations = [
        migrations.AddField(
            model_name="contractnew",
            name="old_party_names",
            field=models.BooleanField(default=True, editable=False),
        ),
        migrations.AlterField(
            model_name="contractnew",
            name="old_party_names",
            field=models.BooleanField(default=False, editable=False),
        ),
    ]
