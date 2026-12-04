from django.db import migrations


def update_payment_copy(apps, schema_editor):
    from core.management.commands.seed_store import seed_store_catalog
    StoreOrder = apps.get_model('core', 'StoreOrder')
    StoreOrder.objects.filter(payment_method__in=['cmi', 'cod']).update(payment_method='card')
    StoreOrder.objects.filter(payment_status='cod_pending').update(payment_status='pending')
    seed_store_catalog(apps_override=apps)


def backwards_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0035_replace_cmi_with_credit_card'),
    ]

    operations = [
        migrations.RunPython(update_payment_copy, backwards_noop),
    ]
