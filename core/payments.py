"""
getNexiro Store — Payment Gateway Integrations (Morocco + International).

Supported Gateways:
1. CMI (Centre Monétique Interbancaire — Morocco, MAD, ver3 HMAC-SHA512 3D-Pay Hosting)
2. COD (Cash on Delivery / Paiement à la livraison — Morocco, MAD)
3. PayPal (International Orders API v2 — USD / EUR)

When live merchant credentials (CMI_CLIENT_ID/CMI_STORE_KEY or
PAYPAL_CLIENT_ID/PAYPAL_CLIENT_SECRET) are not configured in `.env`,
built-in Sandbox Simulator routes let you test the entire checkout flow locally
without failing, while displaying clear setup status.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


# ── Supported Currencies & Countries ──────────────────────────

SUPPORTED_CURRENCIES = {
    'MAD': {'symbol': 'MAD', 'label': 'MAD (Moroccan Dirham)'},
    'USD': {'symbol': '$', 'label': 'USD ($)'},
    'EUR': {'symbol': '€', 'label': 'EUR (€)'},
}

COUNTRIES = [
    ('MA', 'Morocco / Maroc / المغرب'),
    ('FR', 'France'),
    ('ES', 'Spain'),
    ('DE', 'Germany'),
    ('GB', 'United Kingdom'),
    ('US', 'United States'),
    ('CA', 'Canada'),
    ('AE', 'United Arab Emirates'),
    ('SA', 'Saudi Arabia'),
    ('BE', 'Belgium'),
    ('NL', 'Netherlands'),
    ('CH', 'Switzerland'),
    ('INTL', 'Other International Destination'),
]


def get_usd_to_rate(currency):
    curr = (currency or 'USD').upper()
    if curr == 'MAD':
        return Decimal(str(getattr(settings, 'STORE_USD_TO_MAD', 10.00)))
    if curr == 'EUR':
        return Decimal(str(getattr(settings, 'STORE_USD_TO_EUR', 0.92)))
    return Decimal('1.00')


def convert_usd_to_currency(amount_usd, currency):
    rate = get_usd_to_rate(currency)
    val = (Decimal(str(amount_usd)) * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return val


def convert_currency_to_usd(amount, currency):
    rate = get_usd_to_rate(currency)
    if rate <= 0:
        return Decimal(str(amount))
    return (Decimal(str(amount)) / rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def format_price(amount, currency='USD'):
    curr = (currency or 'USD').upper()
    amt = Decimal(str(amount)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if curr == 'MAD':
        return f"{amt} MAD"
    if curr == 'EUR':
        return f"€{amt}"
    return f"${amt}"


def calculate_shipping_fee_usd(subtotal_usd, country_code, has_physical_items, payment_method='paypal'):
    """
    Calculate shipping / COD fee in USD:
    - Pure digital carts have $0 shipping.
    - Orders >= threshold qualify for free shipping ($0).
    - Morocco physical orders: ~$3.50 (35 MAD).
    - International physical orders: $8.00 flat rate.
    """
    if not has_physical_items:
        return Decimal('0.00')
    threshold = Decimal(str(getattr(settings, 'STORE_FREE_SHIPPING_THRESHOLD_USD', 50.00)))
    if Decimal(str(subtotal_usd)) >= threshold:
        return Decimal('0.00')
    if (country_code or '').upper() == 'MA':
        return Decimal(str(getattr(settings, 'STORE_SHIPPING_FEE_MA_USD', 3.50)))
    return Decimal(str(getattr(settings, 'STORE_SHIPPING_FEE_INTL_USD', 8.00)))


# ── 1. CMI Morocco (Centre Monétique Interbancaire) ───────────

def cmi_is_configured():
    return bool(
        getattr(settings, 'CMI_CLIENT_ID', '').strip()
        and getattr(settings, 'CMI_STORE_KEY', '').strip()
    )


def _cmi_escape(value):
    """Official CMI ver3 escaping: escape backslash then pipe."""
    s = str(value if value is not None else '')
    return s.replace('\\', '\\\\').replace('|', '\\|')


def compute_cmi_hash(params, store_key):
    """
    Compute official CMI Morocco ver3 SHA-512 base64 hash.
    Keys are sorted case-insensitively; 'hash' and 'encoding' are excluded.
    """
    excluded = {'hash', 'encoding'}
    sorted_keys = sorted(
        (k for k in params.keys() if k.lower() not in excluded),
        key=lambda k: k.lower(),
    )
    parts = [_cmi_escape(params[k]) for k in sorted_keys]
    parts.append(_cmi_escape(store_key))
    hash_input = '|'.join(parts)
    digest = hashlib.sha512(hash_input.encode('utf-8')).digest()
    return base64.b64encode(digest).decode('ascii')


def build_cmi_payment_payload(order, ok_url, fail_url, callback_url, shop_url):
    """
    Build signed POST payload for CMI 3D_PAY_HOSTING gateway.
    Always converts/charges in MAD (ISO-4217 numeric code 504).
    """
    client_id = getattr(settings, 'CMI_CLIENT_ID', '').strip()
    store_key = getattr(settings, 'CMI_STORE_KEY', '').strip()

    if order.currency == 'MAD':
        amount_mad = Decimal(str(order.total_amount)).quantize(Decimal('0.01'))
    else:
        amount_mad = convert_usd_to_currency(order.total_usd, 'MAD')

    lang = (order.language or 'fr').lower()
    if lang not in ('en', 'fr', 'ar'):
        lang = 'fr'

    params = {
        'clientid': client_id,
        'amount': f"{amount_mad:.2f}",
        'okUrl': ok_url,
        'failUrl': fail_url,
        'TranType': 'PreAuth',
        'callbackUrl': callback_url,
        'shopurl': shop_url,
        'currency': '504',  # MAD
        'rnd': secrets.token_hex(10),
        'storetype': '3D_PAY_HOSTING',
        'hashAlgorithm': 'ver3',
        'lang': lang,
        'refreshtime': '5',
        'oid': order.order_number,
        'email': order.customer_email,
        'BillToName': order.customer_name[:60],
        'BillToStreet1': (order.address_line or 'Morocco')[:80],
        'BillToCity': (order.city or 'Tangier')[:50],
        'BillToCountry': (order.country or 'MA')[:2],
        'tel': order.customer_phone[:25],
        'AutoRedirect': 'true',
        'encoding': 'UTF-8',
    }
    params['HASH'] = compute_cmi_hash(params, store_key)
    return params


def verify_cmi_callback(post_data):
    """
    Verify incoming CMI server-to-server callback / okUrl POST signature.
    Returns (is_valid_signature: bool, is_approved: bool).
    """
    store_key = getattr(settings, 'CMI_STORE_KEY', '').strip()
    if not store_key:
        return False, False

    received_hash = (post_data.get('HASH') or post_data.get('hash') or '').strip()
    if not received_hash:
        return False, False

    params = {k: v for k, v in post_data.items()}
    expected_hash = compute_cmi_hash(params, store_key)
    is_valid = hmac.compare_digest(received_hash, expected_hash)

    proc_code = (post_data.get('ProcReturnCode') or '').strip()
    response_txt = (post_data.get('Response') or '').strip().lower()
    is_approved = is_valid and proc_code == '00' and response_txt == 'approved'
    return is_valid, is_approved


# ── 2. PayPal International (Orders API v2) ───────────────────

def paypal_is_configured():
    return bool(
        getattr(settings, 'PAYPAL_CLIENT_ID', '').strip()
        and getattr(settings, 'PAYPAL_CLIENT_SECRET', '').strip()
    )


def get_paypal_access_token():
    """Fetch & cache PayPal OAuth2 bearer token."""
    cache_key = f"paypal_token_{getattr(settings, 'PAYPAL_MODE', 'sandbox')}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    client_id = getattr(settings, 'PAYPAL_CLIENT_ID', '').strip()
    secret = getattr(settings, 'PAYPAL_CLIENT_SECRET', '').strip()
    base_url = getattr(settings, 'PAYPAL_API_BASE', 'https://api-m.sandbox.paypal.com')

    creds = base64.b64encode(f"{client_id}:{secret}".encode('utf-8')).decode('ascii')
    req = urllib.request.Request(
        f"{base_url}/v1/oauth2/token",
        data=b"grant_type=client_credentials",
        headers={
            'Authorization': f'Basic {creds}',
            'Content-Type': 'application/x-www-form-urlencoded',
            'Accept': 'application/json',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        token = data['access_token']
        ttl = max(60, int(data.get('expires_in', 3600)) - 120)
        cache.set(cache_key, token, ttl)
        return token


def create_paypal_order(order, return_url, cancel_url):
    """
    Create a PayPal Order v2 and return (paypal_order_id, approve_url, raw_response).
    PayPal does not support MAD directly, so MAD orders charge USD equivalent.
    """
    token = get_paypal_access_token()
    base_url = getattr(settings, 'PAYPAL_API_BASE', 'https://api-m.sandbox.paypal.com')

    if order.currency in ('USD', 'EUR'):
        pp_currency = order.currency
        pp_amount = Decimal(str(order.total_amount)).quantize(Decimal('0.01'))
    else:
        pp_currency = 'USD'
        pp_amount = Decimal(str(order.total_usd)).quantize(Decimal('0.01'))

    payload = {
        'intent': 'CAPTURE',
        'purchase_units': [{
            'reference_id': order.order_number,
            'invoice_id': order.order_number,
            'description': f"getNexiro Store Order {order.order_number}",
            'amount': {
                'currency_code': pp_currency,
                'value': f"{pp_amount:.2f}",
            },
        }],
        'application_context': {
            'brand_name': 'getNexiro Store',
            'landing_page': 'BILLING',
            'user_action': 'PAY_NOW',
            'return_url': return_url,
            'cancel_url': cancel_url,
        },
    }

    req = urllib.request.Request(
        f"{base_url}/v2/checkout/orders",
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        approve_url = ''
        for link in data.get('links', []):
            if link.get('rel') in ('approve', 'payer-action'):
                approve_url = link.get('href', '')
                break
        return data.get('id', ''), approve_url, data


def capture_paypal_order(paypal_order_id):
    """Capture an approved PayPal order v2 and return (is_completed, raw_response)."""
    token = get_paypal_access_token()
    base_url = getattr(settings, 'PAYPAL_API_BASE', 'https://api-m.sandbox.paypal.com')

    req = urllib.request.Request(
        f"{base_url}/v2/checkout/orders/{urllib.parse.quote(paypal_order_id)}/capture",
        data=b"{}",
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        status = (data.get('status') or '').upper()
        return status == 'COMPLETED', data
