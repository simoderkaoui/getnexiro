from django.db import migrations


def refresh_real_catalog(apps, schema_editor):
    from core.management.commands.seed_store import seed_store_catalog
    seed_store_catalog(apps_override=apps)


def backwards_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0037_only_paypal_and_cod'),
    ]

    operations = [
        migrations.RunPython(refresh_real_catalog, backwards_noop),
    ]
