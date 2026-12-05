"""
Context processors for getNexiro.
Provides global template variables: SITE_URL, ANALYTICS_PROVIDER, ANALYTICS_ID,
LANGUAGE_BIDI, and global Store hover-cart preview state.
"""

from decimal import Decimal
from django.conf import settings


def site_settings(request):
    """Expose key settings and global store hover-cart preview to all templates."""
    cart_count = 0
    store_currency = 'MAD'
    cart_items = []
    cart_subtotal_display = '$0.00'

    try:
        if hasattr(request, 'session'):
            sess_curr = request.session.get('store_currency')
            if sess_curr in ('MAD', 'USD', 'EUR'):
                store_currency = sess_curr
            else:
                lang = (getattr(request, 'LANGUAGE_CODE', '') or '').lower()
                store_currency = 'MAD' if lang in ('ar', 'fr') else 'USD'

            from core.payments import format_price
            cart_subtotal_display = format_price(Decimal('0.00'), store_currency)

            raw_cart = request.session.get('store_cart', {})
            if isinstance(raw_cart, dict) and raw_cart:
                pids = []
                for entry in raw_cart.values():
                    if isinstance(entry, dict) and entry.get('product_id'):
                        try:
                            pids.append(int(entry['product_id']))
                        except (TypeError, ValueError):
                            pass

                if pids:
                    from core.models import StoreItem
                    products_map = {
                        p.pk: p
                        for p in StoreItem.objects.filter(pk__in=pids, is_active=True).only(
                            'id', 'slug', 'emoji', 'title_en', 'title_fr', 'title_ar',
                            'image', 'external_image_url', 'price_usd', 'price_mad',
                        )
                    }
                    subtotal = Decimal('0.00')
                    for key, entry in raw_cart.items():
                        if not isinstance(entry, dict):
                            continue
                        try:
                            pid = int(entry.get('product_id', 0))
                            qty = max(1, min(50, int(entry.get('qty', 1))))
                        except (TypeError, ValueError):
                            continue
                        product = products_map.get(pid)
                        if not product:
                            continue
                        unit_price = product.get_price_for_currency(store_currency)
                        line_total = (unit_price * qty).quantize(Decimal('0.01'))
                        subtotal += line_total
                        cart_count += qty
                        cart_items.append({
                            'key': key,
                            'title': product.title,
                            'url': product.get_absolute_url(),
                            'thumb': product.display_image_url,
                            'emoji': product.emoji,
                            'variant': str(entry.get('variant', '') or ''),
                            'qty': qty,
                            'line_total_display': format_price(line_total, store_currency),
                        })
                    cart_subtotal_display = format_price(subtotal, store_currency)
    except Exception:
        pass

    return {
        'SITE_URL': getattr(settings, 'SITE_URL', 'https://getnexiro.com'),
        'GTM_ID': getattr(settings, 'GTM_ID', 'GTM-PB4N5P47'),
        'ANALYTICS_PROVIDER': getattr(settings, 'ANALYTICS_PROVIDER', ''),
        'ANALYTICS_ID': getattr(settings, 'ANALYTICS_ID', ''),
        'ALL_LANGS': getattr(settings, 'LANGUAGES', [
            ('en', 'English'),
            ('fr', 'Français'),
            ('ar', 'العربية'),
        ]),
        'store_cart_count': cart_count,
        'store_cart_items': cart_items,
        'store_cart_subtotal': cart_subtotal_display,
        'store_currency': store_currency,
    }
