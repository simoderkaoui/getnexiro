from django.db import migrations


def forwards_seed(apps, schema_editor):
    from core.management.commands.seed_store import seed_store_catalog
    seed_store_catalog(apps_override=apps)


def backwards_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0033_store_dropshipping_payments'),
    ]

    operations = [
        migrations.RunPython(forwards_seed, backwards_noop),
    ]
