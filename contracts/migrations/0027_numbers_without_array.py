from django.db import migrations


def array_to_json(apps, schema_editor):
    """The column of a PostgreSQL database that ran 0008 when the field was still an array. A newer one has JSON already."""
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT data_type FROM information_schema.columns WHERE table_schema = current_schema()"
            " AND table_name = 'contracts_contractnew' AND column_name = 'paragraph_numbers'"
        )
        if cursor.fetchone() == ("ARRAY",):
            cursor.execute(
                "ALTER TABLE contracts_contractnew ALTER COLUMN paragraph_numbers TYPE jsonb"
                " USING to_jsonb(paragraph_numbers)"
            )


class Migration(migrations.Migration):

    dependencies = [
        ("contracts", "0026_didox_document"),
    ]

    operations = [migrations.RunPython(array_to_json, migrations.RunPython.noop)]
