"""
getNexiro Store — Payment Gateway Integrations (Credit Card & PayPal).

Supported Gateways ONLY:
1. Credit / Debit Card (Stripe Checkout REST API — Visa, Mastercard, Apple/Google Pay in MAD / USD / EUR)
2. PayPal (PayPal Orders API v2 — PayPal Balance or Card in USD / EUR)

When live merchant credentials (STRIPE_SECRET_KEY or PAYPAL_CLIENT_ID/PAYPAL_CLIENT_SECRET)
are not configured in `.env`, built-in Sandbox Simulator routes let you test the entire
checkout flow safely without errors.
"""

import base64
import hashlib
import hmac
import json
import logging
import time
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
    return (Decimal(str(amount_usd)) * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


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


def calculate_shipping_fee_usd(subtotal_usd, country_code, has_physical_items, payment_method='card'):
    """
    Calculate flat shipping fee in USD:
    - Pure digital carts have $0 shipping.
    - Orders >= threshold qualify for free shipping ($0).
    - Morocco physical orders: $3.50 (35 MAD).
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


# ── 1. Credit / Debit Card (Stripe Checkout REST API) ─────────

def card_is_configured():
    return bool(getattr(settings, 'STRIPE_SECRET_KEY', '').strip())


def create_stripe_checkout_session(order, success_url, cancel_url):
    """
    Create a Stripe Hosted Checkout Session via REST API (zero external pip deps).
    Supports Visa, Mastercard, Apple Pay & Google Pay in MAD, USD, or EUR.
    Returns (session_id, checkout_url, raw_response).
    """
    secret_key = getattr(settings, 'STRIPE_SECRET_KEY', '').strip()
    currency_lower = (order.currency or 'USD').lower()
    if currency_lower not in ('mad', 'usd', 'eur'):
        currency_lower = 'usd'
        unit_cents = int((Decimal(str(order.total_usd)) * 100).quantize(Decimal('1')))
    else:
        unit_cents = int((Decimal(str(order.total_amount)) * 100).quantize(Decimal('1')))

    form_pairs = [
        ('mode', 'payment'),
        ('success_url', success_url),
        ('cancel_url', cancel_url),
        ('client_reference_id', order.order_number),
        ('customer_email', order.customer_email),
        ('payment_method_types[0]', 'card'),
        ('line_items[0][quantity]', '1'),
        ('line_items[0][price_data][currency]', currency_lower),
        ('line_items[0][price_data][unit_amount]', str(max(50, unit_cents))),
        ('line_items[0][price_data][product_data][name]', f"getNexiro Store Order {order.order_number}"),
        ('metadata[order_number]', order.order_number),
    ]
    encoded = urllib.parse.urlencode(form_pairs).encode('utf-8')
    auth_header = base64.b64encode(f"{secret_key}:".encode('utf-8')).decode('ascii')

    req = urllib.request.Request(
        'https://api.stripe.com/v1/checkout/sessions',
        data=encoded,
        headers={
            'Authorization': f'Basic {auth_header}',
            'Content-Type': 'application/x-www-form-urlencoded',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        return data.get('id', ''), data.get('url', ''), data


def retrieve_stripe_checkout_session(session_id):
    """Fetch a Stripe Checkout Session to confirm payment_status == 'paid'."""
    secret_key = getattr(settings, 'STRIPE_SECRET_KEY', '').strip()
    auth_header = base64.b64encode(f"{secret_key}:".encode('utf-8')).decode('ascii')
    req = urllib.request.Request(
        f"https://api.stripe.com/v1/checkout/sessions/{urllib.parse.quote(session_id)}",
        headers={'Authorization': f'Basic {auth_header}'},
        method='GET',
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        return (data.get('payment_status') == 'paid'), data


def verify_stripe_webhook_signature(raw_body_bytes, sig_header, webhook_secret=None, tolerance_sec=300):
    """
    Verify official Stripe-Signature header (`t=...,v1=...`) using constant-time HMAC-SHA256.
    """
    secret = (webhook_secret or getattr(settings, 'STRIPE_WEBHOOK_SECRET', '')).strip()
    if not secret or not sig_header:
        return False

    timestamp = None
    signatures = []
    for part in sig_header.split(','):
        if '=' not in part:
            continue
        k, v = part.strip().split('=', 1)
        if k == 't':
            timestamp = v
        elif k == 'v1':
            signatures.append(v)

    if not timestamp or not signatures:
        return False

    try:
        ts_int = int(timestamp)
    except ValueError:
        return False

    if abs(int(time.time()) - ts_int) > tolerance_sec:
        return False

    signed_payload = f"{timestamp}.".encode('utf-8') + raw_body_bytes
    expected = hmac.new(secret.encode('utf-8'), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in signatures)


# ── 2. PayPal (Orders API v2 — International & Morocco) ───────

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
    PayPal does not support MAD directly, so MAD orders settle in USD equivalent.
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
