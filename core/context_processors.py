"""
Context processors for getNexiro.
Provides global template variables: SITE_URL, ANALYTICS_PROVIDER, ANALYTICS_ID,
LANGUAGE_BIDI, and global Store cart count & active currency.
"""

from django.conf import settings


def site_settings(request):
    """Expose key settings and store cart state to all templates."""
    cart_count = 0
    store_currency = 'MAD'
    try:
        if hasattr(request, 'session'):
            cart = request.session.get('store_cart', {})
            if isinstance(cart, dict):
                cart_count = sum(int(item.get('qty', 0)) for item in cart.values() if isinstance(item, dict))
            sess_curr = request.session.get('store_currency')
            if sess_curr in ('MAD', 'USD', 'EUR'):
                store_currency = sess_curr
            else:
                lang = (getattr(request, 'LANGUAGE_CODE', '') or '').lower()
                store_currency = 'MAD' if lang in ('ar', 'fr') else 'USD'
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
        'store_currency': store_currency,
    }
