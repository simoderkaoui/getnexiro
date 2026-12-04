"""
getNexiro Store — E-Commerce, Dropshipping, Cart & Payment Gateway Views.

Supports:
- Multilingual Store catalog (EN / FR / AR) with category, type, search & sort filters
- Currency switcher (MAD, USD, EUR)
- Session shopping cart (AJAX JSON + standard POST)
- Checkout supporting:
  1. CMI Morocco (Visa / Mastercard / CMI Card — MAD)
  2. Cash on Delivery (Morocco — MAD)
  3. PayPal International (Orders API v2 — USD / EUR)
- Built-in Sandbox simulators when CMI / PayPal live keys are not yet configured
- Automated dropshipping dispatch + order confirmation & tracking portal
"""

import hmac
import json
import logging
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, get_language
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.dropshipping import dispatch_order_to_suppliers
from core.emails import send_store_order_emails
from core.models import (
    SiteConfig,
    StoreCategory,
    StoreItem,
    StoreOrder,
    StoreOrderItem,
    StorePaymentTransaction,
)
from core.payments import (
    COUNTRIES,
    SUPPORTED_CURRENCIES,
    build_cmi_payment_payload,
    calculate_shipping_fee_usd,
    capture_paypal_order,
    cmi_is_configured,
    convert_usd_to_currency,
    create_paypal_order,
    format_price,
    paypal_is_configured,
    verify_cmi_callback,
)

logger = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────

def _get_store_currency(request):
    sess_curr = request.session.get('store_currency')
    if sess_curr in SUPPORTED_CURRENCIES:
        return sess_curr
    lang = (get_language() or 'en').lower()
    return 'MAD' if lang in ('ar', 'fr') else 'USD'


def _get_cart_raw(request):
    cart = request.session.get('store_cart', {})
    return cart if isinstance(cart, dict) else {}


def _build_cart_summary(request, currency=None, country_code=None, payment_method='paypal'):
    """Resolve session cart into detailed line items, totals, COD eligibility & shipping."""
    curr = (currency or _get_store_currency(request)).upper()
    country = (country_code or request.session.get('store_country') or ('MA' if curr == 'MAD' else 'INTL')).upper()
    raw = _get_cart_raw(request)

    ids = []
    for k, entry in raw.items():
        if isinstance(entry, dict) and entry.get('product_id'):
            try:
                ids.append(int(entry['product_id']))
            except (TypeError, ValueError):
                pass

    products_map = {
        p.pk: p
        for p in StoreItem.objects.filter(pk__in=ids, is_active=True).select_related('category', 'supplier')
    }

    lines = []
    subtotal_usd = Decimal('0.00')
    subtotal_curr = Decimal('0.00')
    supplier_cost_usd = Decimal('0.00')
    total_qty = 0
    has_physical = False
    has_digital = False
    all_allow_cod = True

    cleaned_raw = {}
    for key, entry in raw.items():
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

        variant = str(entry.get('variant', '') or '')[:120]
        cleaned_raw[key] = {'product_id': pid, 'qty': qty, 'variant': variant}

        unit_price_curr = product.get_price_for_currency(curr)
        unit_price_usd = Decimal(str(product.price_usd))
        line_total_curr = (unit_price_curr * qty).quantize(Decimal('0.01'))
        line_total_usd = (unit_price_usd * qty).quantize(Decimal('0.01'))
        unit_cost_usd = (Decimal(str(product.supplier_cost_usd)) + Decimal(str(product.shipping_cost_usd))).quantize(Decimal('0.01'))

        subtotal_curr += line_total_curr
        subtotal_usd += line_total_usd
        supplier_cost_usd += (unit_cost_usd * qty).quantize(Decimal('0.01'))
        total_qty += qty

        if product.is_digital:
            has_digital = True
            all_allow_cod = False
        else:
            has_physical = True
            if not product.allow_cod_morocco:
                all_allow_cod = False

        lines.append({
            'key': key,
            'product': product,
            'qty': qty,
            'variant': variant,
            'unit_price': unit_price_curr,
            'unit_price_display': format_price(unit_price_curr, curr),
            'line_total': line_total_curr,
            'line_total_display': format_price(line_total_curr, curr),
            'unit_price_usd': unit_price_usd,
        })

    if cleaned_raw != raw:
        request.session['store_cart'] = cleaned_raw
        request.session.modified = True

    shipping_usd = calculate_shipping_fee_usd(subtotal_usd, country, has_physical, payment_method)
    shipping_curr = convert_usd_to_currency(shipping_usd, curr) if curr != 'USD' else shipping_usd
    total_curr = (subtotal_curr + shipping_curr).quantize(Decimal('0.01'))
    total_usd = (subtotal_usd + shipping_usd).quantize(Decimal('0.01'))
    free_threshold_usd = Decimal(str(getattr(settings, 'STORE_FREE_SHIPPING_THRESHOLD_USD', 50.00)))
    free_threshold_curr = convert_usd_to_currency(free_threshold_usd, curr)

    return {
        'lines': lines,
        'total_qty': total_qty,
        'currency': curr,
        'country': country,
        'subtotal': subtotal_curr,
        'subtotal_display': format_price(subtotal_curr, curr),
        'shipping_fee': shipping_curr,
        'shipping_display': _('FREE') if shipping_curr == Decimal('0.00') else format_price(shipping_curr, curr),
        'total': total_curr,
        'total_display': format_price(total_curr, curr),
        'total_usd': total_usd,
        'total_mad': convert_usd_to_currency(total_usd, 'MAD'),
        'supplier_cost_usd': supplier_cost_usd,
        'has_physical': has_physical,
        'has_digital': has_digital,
        'cod_eligible': has_physical and all_allow_cod and country == 'MA',
        'free_threshold_display': format_price(free_threshold_curr, curr),
    }


def _mark_order_paid(order, gateway, txn_id, raw_payload=''):
    """Idempotently mark a StoreOrder as paid, log transaction, dispatch dropship, & email."""
    with transaction.atomic():
        locked = StoreOrder.objects.select_for_update().get(pk=order.pk)
        already_paid = locked.payment_status == 'paid'
        if not already_paid:
            locked.payment_status = 'paid'
            locked.paid_at = timezone.now()
            if txn_id:
                locked.gateway_reference = txn_id[:180]
            if locked.fulfillment_status == 'pending':
                locked.fulfillment_status = 'delivered' if not locked.has_physical_items else 'awaiting_supplier'
            locked.save(update_fields=['payment_status', 'paid_at', 'gateway_reference', 'fulfillment_status', 'updated_at'])

            for item in locked.items.select_related('product').all():
                if item.product:
                    StoreItem.objects.filter(pk=item.product.pk).update(
                        sales_count=F('sales_count') + item.quantity
                    )

        StorePaymentTransaction.objects.create(
            order=locked,
            gateway=gateway,
            gateway_transaction_id=str(txn_id or '')[:200],
            amount=locked.total_amount,
            currency=locked.currency,
            status='captured',
            raw_payload=str(raw_payload)[:4000],
        )

    if not already_paid:
        try:
            dispatch_order_to_suppliers(locked)
        except Exception as exc:
            logger.warning("Dropship dispatch error for %s: %s", locked.order_number, exc)
        send_store_order_emails(locked)


def _authorize_order_view(request, order):
    """Ensure only the order owner (via ?token= or session) or staff can view order details."""
    if request.user.is_staff:
        return True
    token = (request.GET.get('token') or '').strip()
    if token and order.access_token and hmac.compare_digest(token, order.access_token):
        return True
    allowed_orders = request.session.get('owned_store_orders', [])
    return order.order_number in allowed_orders


def _remember_owned_order(request, order):
    owned = list(request.session.get('owned_store_orders', []))
    if order.order_number not in owned:
        owned.append(order.order_number)
    request.session['owned_store_orders'] = owned[-20:]
    request.session.modified = True


# ── Catalog & Product Detail ──────────────────────────────────

def store_catalog(request):
    """Live getNexiro Dev & Dropshipping Store catalog."""
    config = SiteConfig.load()
    currency = _get_store_currency(request)
    categories = StoreCategory.objects.filter(is_active=True)

    active_category = (request.GET.get('category') or '').strip()
    active_type = (request.GET.get('type') or '').strip()
    search_q = (request.GET.get('q') or '').strip()
    sort_by = (request.GET.get('sort') or 'featured').strip()

    products = StoreItem.objects.filter(is_active=True).select_related('category', 'supplier')
    if active_category:
        products = products.filter(category__slug=active_category)
    if active_type in dict(StoreItem.PRODUCT_TYPE_CHOICES):
        products = products.filter(product_type=active_type)
    if search_q:
        products = products.filter(
            Q(title_en__icontains=search_q)
            | Q(title_fr__icontains=search_q)
            | Q(title_ar__icontains=search_q)
            | Q(description_en__icontains=search_q)
            | Q(sku__icontains=search_q)
        )

    if sort_by == 'price_asc':
        products = products.order_by('price_usd', 'order')
    elif sort_by == 'price_desc':
        products = products.order_by('-price_usd', 'order')
    elif sort_by == 'bestselling':
        products = products.order_by('-sales_count', '-is_featured', 'order')
    else:
        products = products.order_by('-is_featured', 'order', 'pk')

    ctx = {
        'config': config,
        'categories': categories,
        'products': products,
        'active_category': active_category,
        'active_type': active_type,
        'search_q': search_q,
        'sort_by': sort_by,
        'currency': currency,
        'currencies': SUPPORTED_CURRENCIES,
        'product_types': StoreItem.PRODUCT_TYPE_CHOICES,
        'cart_summary': _build_cart_summary(request, currency=currency),
        'page_seo_title': f"{_('Developer Hardware, Tools & Merch Store')} | getNexiro",
        'page_seo_description': _(
            "Shop curated developer keyboards, USB-C hubs, ESP32 kits, dev merch, and Django SaaS toolkits. "
            "Cash on Delivery & CMI Cards in Morocco, plus PayPal worldwide."
        ),
        'breadcrumbs': [
            {'name': _('Home'), 'url': reverse('core:home')},
            {'name': _('Store'), 'url': request.path},
        ],
    }
    return render(request, 'core/store.html', ctx)


def store_product_detail(request, slug):
    """Detailed product page with specs, dropshipping shipping badge, variants & JSON-LD Product."""
    config = SiteConfig.load()
    currency = _get_store_currency(request)
    product = get_object_or_404(
        StoreItem.objects.select_related('category', 'supplier'),
        slug=slug,
        is_active=True,
    )

    related_products = StoreItem.objects.filter(
        is_active=True, category=product.category
    ).exclude(pk=product.pk).select_related('category')[:4]
    if not related_products.exists():
        related_products = StoreItem.objects.filter(is_active=True).exclude(pk=product.pk)[:4]

    ctx = {
        'config': config,
        'product': product,
        'product_price_curr': product.get_price_for_currency(currency),
        'related_products': related_products,
        'currency': currency,
        'currencies': SUPPORTED_CURRENCIES,
        'cart_summary': _build_cart_summary(request, currency=currency),
        'page_seo_title': product.seo_title or f"{product.title} | getNexiro Store",
        'page_seo_description': product.seo_description or product.short_description,
        'breadcrumbs': [
            {'name': _('Home'), 'url': reverse('core:home')},
            {'name': _('Store'), 'url': reverse('core:store')},
            {'name': product.title, 'url': request.path},
        ],
    }
    return render(request, 'core/store_product.html', ctx)


def store_set_currency(request):
    """Switch store currency (MAD / USD / EUR)."""
    curr = (request.POST.get('currency') or request.GET.get('currency') or 'USD').upper()
    if curr in SUPPORTED_CURRENCIES:
        request.session['store_currency'] = curr
        request.session.modified = True
    next_url = request.POST.get('next') or request.GET.get('next') or request.META.get('HTTP_REFERER') or reverse('core:store')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = reverse('core:store')
    return redirect(next_url)


# ── Shopping Cart ─────────────────────────────────────────────

def store_cart(request):
    """View and edit shopping cart."""
    config = SiteConfig.load()
    currency = _get_store_currency(request)
    summary = _build_cart_summary(request, currency=currency)
    ctx = {
        'config': config,
        'currency': currency,
        'currencies': SUPPORTED_CURRENCIES,
        'cart': summary,
        'page_seo_title': f"{_('Your Cart')} | getNexiro Store",
        'noindex': True,
        'breadcrumbs': [
            {'name': _('Home'), 'url': reverse('core:home')},
            {'name': _('Store'), 'url': reverse('core:store')},
            {'name': _('Cart'), 'url': request.path},
        ],
    }
    return render(request, 'core/store_cart.html', ctx)


@require_POST
def store_cart_add(request):
    """Add a product (and optional variant) to the session cart."""
    try:
        pid = int(request.POST.get('product_id', 0))
        qty = max(1, min(50, int(request.POST.get('qty', 1))))
    except (TypeError, ValueError):
        pid, qty = 0, 1

    product = get_object_or_404(StoreItem, pk=pid, is_active=True)
    variant = (request.POST.get('variant') or '').strip()[:120]
    if not variant and product.variants_list:
        variant = product.variants_list[0]

    key = f"{product.pk}:{variant}" if variant else str(product.pk)
    cart = _get_cart_raw(request).copy()
    existing_qty = int(cart.get(key, {}).get('qty', 0)) if isinstance(cart.get(key), dict) else 0
    cart[key] = {
        'product_id': product.pk,
        'qty': min(50, existing_qty + qty),
        'variant': variant,
    }
    request.session['store_cart'] = cart
    request.session.modified = True

    summary = _build_cart_summary(request)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', '')
    if is_ajax:
        return JsonResponse({
            'ok': True,
            'cart_count': summary['total_qty'],
            'subtotal': summary['subtotal_display'],
            'message': _('Added %(title)s to cart.') % {'title': product.title},
        })

    if request.POST.get('buy_now') == '1':
        return redirect('core:store_checkout')
    messages.success(request, _('Added "%(title)s" to your cart.') % {'title': product.title})
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or reverse('core:store_cart')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = reverse('core:store_cart')
    return redirect(next_url)


@require_POST
def store_cart_update(request):
    """Update item quantity or remove item from cart."""
    key = (request.POST.get('key') or '').strip()
    action = (request.POST.get('action') or 'set').strip()
    cart = _get_cart_raw(request).copy()

    if key in cart:
        if action == 'remove':
            cart.pop(key, None)
        else:
            try:
                qty = int(request.POST.get('qty', 1))
            except (TypeError, ValueError):
                qty = 1
            if qty <= 0:
                cart.pop(key, None)
            else:
                cart[key]['qty'] = min(50, qty)
        request.session['store_cart'] = cart
        request.session.modified = True

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        summary = _build_cart_summary(request)
        return JsonResponse({'ok': True, 'cart_count': summary['total_qty'], 'total': summary['total_display']})
    return redirect('core:store_cart')


# ── Checkout & Order Creation ─────────────────────────────────

def store_checkout(request):
    """Unified checkout for Morocco (CMI / COD) and International (PayPal)."""
    config = SiteConfig.load()
    currency = _get_store_currency(request)
    default_country = (request.GET.get('country') or ('MA' if currency == 'MAD' else 'INTL')).upper()
    summary = _build_cart_summary(request, currency=currency, country_code=default_country)

    if not summary['lines']:
        messages.info(request, _('Your cart is empty. Pick a developer tool or gear item first!'))
        return redirect('core:store')

    errors = []
    form_data = {
        'customer_name': '',
        'customer_email': '',
        'customer_phone': '',
        'country': default_country,
        'city': '',
        'address_line': '',
        'postal_code': '',
        'shipping_notes': '',
        'payment_method': 'cmi' if default_country == 'MA' else 'paypal',
    }

    if request.method == 'POST':
        form_data = {k: (request.POST.get(k) or '').strip() for k in form_data}
        country_code = (form_data['country'] or 'MA').upper()
        payment_method = form_data['payment_method']

        if not form_data['customer_name']:
            errors.append(_('Please enter your full name.'))
        if not form_data['customer_email'] or '@' not in form_data['customer_email']:
            errors.append(_('Please enter a valid email address for order & tracking updates.'))
        if not form_data['customer_phone']:
            errors.append(_('Please enter your phone or WhatsApp number for delivery coordination.'))

        # Decide actual billing currency per payment gateway:
        # CMI & COD operate in MAD; PayPal operates in USD or EUR.
        if payment_method in ('cmi', 'cod'):
            charge_currency = 'MAD'
        elif currency == 'EUR':
            charge_currency = 'EUR'
        else:
            charge_currency = 'USD'

        summary = _build_cart_summary(request, currency=charge_currency, country_code=country_code, payment_method=payment_method)

        if summary['has_physical'] and not form_data['city']:
            errors.append(_('Please provide your delivery city.'))
        if summary['has_physical'] and not form_data['address_line']:
            errors.append(_('Please provide your street delivery address.'))

        if payment_method not in ('cmi', 'cod', 'paypal'):
            errors.append(_('Please choose a valid payment method.'))
        if payment_method == 'cod' and country_code != 'MA':
            errors.append(_('Cash on Delivery is available in Morocco only. Please choose PayPal for international orders.'))
        if payment_method == 'cod' and not summary['cod_eligible']:
            errors.append(_('Cash on Delivery is not available for digital-only or print-on-demand items in your cart. Please pay via CMI or PayPal.'))

        if not errors:
            lang = (get_language() or 'en').lower()[:2]
            country_name = dict(COUNTRIES).get(country_code, country_code)
            shipping_usd = calculate_shipping_fee_usd(
                sum(Decimal(str(l['unit_price_usd'])) * l['qty'] for l in summary['lines']),
                country_code,
                summary['has_physical'],
                payment_method,
            )
            supplier_cost_total = summary['supplier_cost_usd']
            est_profit = (summary['total_usd'] - supplier_cost_total - shipping_usd).quantize(Decimal('0.01'))

            with transaction.atomic():
                order = StoreOrder.objects.create(
                    customer_name=form_data['customer_name'][:150],
                    customer_email=form_data['customer_email'][:254],
                    customer_phone=form_data['customer_phone'][:40],
                    language=lang if lang in ('en', 'fr', 'ar') else 'en',
                    country=country_code[:4],
                    country_name=country_name[:80],
                    city=form_data['city'][:120],
                    address_line=form_data['address_line'][:300],
                    postal_code=form_data['postal_code'][:30],
                    shipping_notes=form_data['shipping_notes'][:600],
                    currency=charge_currency,
                    payment_method=payment_method,
                    payment_status='cod_pending' if payment_method == 'cod' else 'pending',
                    subtotal=summary['subtotal'],
                    shipping_fee=summary['shipping_fee'],
                    total_amount=summary['total'],
                    total_usd=summary['total_usd'],
                    supplier_cost_usd=supplier_cost_total,
                    estimated_profit_usd=est_profit,
                    fulfillment_status='awaiting_supplier' if payment_method == 'cod' else 'pending',
                )
                for line in summary['lines']:
                    prod = line['product']
                    unit_cost = (Decimal(str(prod.supplier_cost_usd)) + Decimal(str(prod.shipping_cost_usd))).quantize(Decimal('0.01'))
                    StoreOrderItem.objects.create(
                        order=order,
                        product=prod,
                        product_title=prod.title_en[:200],
                        product_sku=prod.sku[:64],
                        product_type=prod.product_type,
                        selected_variant=line['variant'],
                        supplier_name=prod.supplier.name if prod.supplier else 'Direct',
                        supplier_sku=prod.supplier_sku[:120],
                        supplier_product_url=prod.supplier_product_url[:600],
                        quantity=line['qty'],
                        unit_price=line['unit_price'],
                        unit_cost_usd=unit_cost,
                        line_total=line['line_total'],
                    )
                StorePaymentTransaction.objects.create(
                    order=order,
                    gateway=payment_method,
                    amount=order.total_amount,
                    currency=order.currency,
                    status='authorized' if payment_method == 'cod' else 'initiated',
                    raw_payload='Order initiated from checkout',
                )

            _remember_owned_order(request, order)
            request.session['store_country'] = country_code
            request.session['store_cart'] = {}
            request.session.modified = True

            if payment_method == 'cod':
                try:
                    dispatch_order_to_suppliers(order)
                except Exception:
                    pass
                send_store_order_emails(order, request=request)
                return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")

            if payment_method == 'cmi':
                return redirect('core:store_cmi_start', order_number=order.order_number)

            if payment_method == 'paypal':
                return redirect('core:store_paypal_start', order_number=order.order_number)

    ctx = {
        'config': config,
        'cart': summary,
        'currency': currency,
        'currencies': SUPPORTED_CURRENCIES,
        'countries': COUNTRIES,
        'form_data': form_data,
        'errors': errors,
        'cmi_live': cmi_is_configured(),
        'paypal_live': paypal_is_configured(),
        'page_seo_title': f"{_('Checkout — CMI Morocco, COD & PayPal')} | getNexiro Store",
        'noindex': True,
        'breadcrumbs': [
            {'name': _('Home'), 'url': reverse('core:home')},
            {'name': _('Store'), 'url': reverse('core:store')},
            {'name': _('Checkout'), 'url': request.path},
        ],
    }
    return render(request, 'core/store_checkout.html', ctx)


# ── CMI Morocco Gateway Views ─────────────────────────────────

def store_cmi_start(request, order_number):
    """Initiate CMI 3D-Pay Hosting redirect (or Sandbox simulator if CMI keys aren't configured yet)."""
    order = get_object_or_404(StoreOrder, order_number=order_number)
    if not _authorize_order_view(request, order):
        return redirect('core:store')

    if order.payment_status == 'paid':
        return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")

    if cmi_is_configured():
        ok_url = request.build_absolute_uri(reverse('core:store_cmi_ok'))
        fail_url = request.build_absolute_uri(reverse('core:store_cmi_fail'))
        callback_url = request.build_absolute_uri(reverse('core:store_cmi_callback'))
        shop_url = request.build_absolute_uri(reverse('core:store'))
        payload = build_cmi_payment_payload(order, ok_url, fail_url, callback_url, shop_url)
        return render(request, 'core/store_gateway_cmi.html', {
            'config': SiteConfig.load(),
            'order': order,
            'cmi_url': settings.CMI_GATEWAY_URL,
            'payload': payload,
            'is_live': True,
            'noindex': True,
        })

    # Sandbox Simulator when CMI_CLIENT_ID / CMI_STORE_KEY aren't configured yet
    amount_mad = order.total_amount if order.currency == 'MAD' else convert_usd_to_currency(order.total_usd, 'MAD')
    return render(request, 'core/store_gateway_cmi.html', {
        'config': SiteConfig.load(),
        'order': order,
        'amount_mad': amount_mad,
        'is_live': False,
        'noindex': True,
    })


@require_POST
def store_cmi_sandbox_complete(request, order_number):
    """Simulate CMI approval/decline ONLY when live CMI merchant keys are not configured."""
    if cmi_is_configured():
        return HttpResponse('Live CMI configured; simulator disabled.', status=403)
    order = get_object_or_404(StoreOrder, order_number=order_number)
    if not _authorize_order_view(request, order):
        return redirect('core:store')

    outcome = request.POST.get('outcome', 'approve')
    if outcome == 'approve':
        _mark_order_paid(order, 'cmi', f'CMI-SANDBOX-{order.order_number}', 'Simulated CMI 3DSecure approval')
        messages.success(request, _('CMI test payment approved! Order confirmed.'))
    else:
        order.payment_status = 'failed'
        order.save(update_fields=['payment_status'])
        StorePaymentTransaction.objects.create(
            order=order, gateway='cmi', amount=order.total_amount, currency=order.currency,
            status='failed', raw_payload='Simulated CMI decline',
        )
        messages.error(request, _('CMI test payment was declined. You can retry payment below.'))
    return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")


@csrf_exempt
@require_POST
def store_cmi_callback(request):
    """Official CMI server-to-server IPN callbackUrl verifying HMAC-SHA512."""
    post_data = request.POST.dict()
    oid = (post_data.get('oid') or '').strip()
    order = StoreOrder.objects.filter(order_number=oid).first()
    if not order:
        return HttpResponse('FAILURE', status=404)

    is_valid, is_approved = verify_cmi_callback(post_data)
    safe_log = {k: v for k, v in post_data.items() if k.lower() not in ('hash',)}
    if is_valid and is_approved:
        txn_id = post_data.get('TransId') or post_data.get('AuthCode') or oid
        _mark_order_paid(order, 'cmi', txn_id, json.dumps(safe_log))
        return HttpResponse('ACTION=POSTAUTH')

    StorePaymentTransaction.objects.create(
        order=order, gateway='cmi',
        gateway_transaction_id=post_data.get('TransId', '')[:200],
        amount=order.total_amount, currency=order.currency,
        status='failed', raw_payload=json.dumps(safe_log)[:4000],
    )
    return HttpResponse('APPROVED' if is_valid else 'FAILURE')


@csrf_exempt
def store_cmi_ok(request):
    """Customer return URL from CMI 3D-Secure on success."""
    data = request.POST.dict() if request.method == 'POST' else request.GET.dict()
    oid = (data.get('oid') or '').strip()
    order = get_object_or_404(StoreOrder, order_number=oid)
    if request.method == 'POST':
        is_valid, is_approved = verify_cmi_callback(data)
        if is_valid and is_approved:
            _mark_order_paid(order, 'cmi', data.get('TransId') or oid, json.dumps(data))
    _remember_owned_order(request, order)
    messages.success(request, _('Payment completed via CMI! Thank you for your order.'))
    return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")


@csrf_exempt
def store_cmi_fail(request):
    """Customer return URL from CMI on failure or cancellation."""
    data = request.POST.dict() if request.method == 'POST' else request.GET.dict()
    oid = (data.get('oid') or '').strip()
    order = StoreOrder.objects.filter(order_number=oid).first()
    if order:
        if order.payment_status == 'pending':
            order.payment_status = 'failed'
            order.save(update_fields=['payment_status'])
        _remember_owned_order(request, order)
        messages.error(request, _('CMI card payment was not completed. Please try again or pick another method.'))
        return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")
    return redirect('core:store')


# ── PayPal International Gateway Views ────────────────────────

def store_paypal_start(request, order_number):
    """Create PayPal Order v2 and redirect to PayPal checkout (or Sandbox simulator if unconfigured)."""
    order = get_object_or_404(StoreOrder, order_number=order_number)
    if not _authorize_order_view(request, order):
        return redirect('core:store')

    if order.payment_status == 'paid':
        return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")

    if paypal_is_configured():
        return_url = request.build_absolute_uri(reverse('core:store_paypal_return')) + f"?oid={order.order_number}"
        cancel_url = request.build_absolute_uri(reverse('core:store_paypal_cancel')) + f"?oid={order.order_number}"
        try:
            pp_id, approve_url, raw = create_paypal_order(order, return_url, cancel_url)
            order.gateway_reference = pp_id
            order.save(update_fields=['gateway_reference'])
            StorePaymentTransaction.objects.create(
                order=order, gateway='paypal', gateway_transaction_id=pp_id,
                amount=order.total_amount, currency=order.currency,
                status='initiated', raw_payload=json.dumps(raw)[:4000],
            )
            if approve_url:
                return redirect(approve_url)
        except Exception as exc:
            logger.error("PayPal create order error for %s: %s", order.order_number, exc)
            messages.error(request, _('Could not reach PayPal API. Please verify credentials or try again.'))
            return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")

    # Sandbox Simulator when PAYPAL_CLIENT_ID / PAYPAL_CLIENT_SECRET aren't configured yet
    return render(request, 'core/store_gateway_paypal.html', {
        'config': SiteConfig.load(),
        'order': order,
        'pp_currency': order.currency if order.currency in ('USD', 'EUR') else 'USD',
        'pp_amount': order.total_amount if order.currency in ('USD', 'EUR') else order.total_usd,
        'is_live': False,
        'noindex': True,
    })


@require_POST
def store_paypal_sandbox_complete(request, order_number):
    """Simulate PayPal completion ONLY when live PayPal API credentials are not configured."""
    if paypal_is_configured():
        return HttpResponse('Live PayPal configured; simulator disabled.', status=403)
    order = get_object_or_404(StoreOrder, order_number=order_number)
    if not _authorize_order_view(request, order):
        return redirect('core:store')

    outcome = request.POST.get('outcome', 'approve')
    if outcome == 'approve':
        _mark_order_paid(order, 'paypal', f'PP-SANDBOX-{order.order_number}', 'Simulated PayPal Orders v2 capture')
        messages.success(request, _('PayPal test payment captured! Order confirmed.'))
    else:
        StorePaymentTransaction.objects.create(
            order=order, gateway='paypal', amount=order.total_amount, currency=order.currency,
            status='cancelled', raw_payload='Simulated PayPal cancel',
        )
        messages.warning(request, _('PayPal checkout was cancelled.'))
    return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")


def store_paypal_return(request):
    """Capture PayPal Order v2 after customer approves on PayPal."""
    pp_token = (request.GET.get('token') or '').strip()
    oid = (request.GET.get('oid') or '').strip()
    order = StoreOrder.objects.filter(order_number=oid).first() or StoreOrder.objects.filter(gateway_reference=pp_token).first()
    if not order:
        return redirect('core:store')

    _remember_owned_order(request, order)
    if pp_token and paypal_is_configured():
        try:
            completed, raw = capture_paypal_order(pp_token)
            if completed:
                _mark_order_paid(order, 'paypal', pp_token, json.dumps(raw))
                messages.success(request, _('PayPal payment verified & captured! Thank you for your order.'))
            else:
                messages.warning(request, _('PayPal payment status is pending verification.'))
        except Exception as exc:
            logger.error("PayPal capture failed for %s: %s", order.order_number, exc)
            messages.error(request, _('Unable to finalize PayPal capture automatically. Please contact support with your order number.'))

    return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")


def store_paypal_cancel(request):
    oid = (request.GET.get('oid') or '').strip()
    order = StoreOrder.objects.filter(order_number=oid).first()
    if order:
        _remember_owned_order(request, order)
        StorePaymentTransaction.objects.create(
            order=order, gateway='paypal', amount=order.total_amount, currency=order.currency,
            status='cancelled', raw_payload='Customer cancelled on PayPal',
        )
        messages.warning(request, _('PayPal payment was cancelled. You can retry anytime below.'))
        return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")
    return redirect('core:store')


# ── Order Confirmation & Public Order Tracker ─────────────────

def store_order_detail(request, order_number):
    """Order confirmation, digital download vault, dropship tracking & payment retry page."""
    order = get_object_or_404(
        StoreOrder.objects.prefetch_related('items__product', 'transactions'),
        order_number=order_number,
    )
    if not _authorize_order_view(request, order):
        messages.error(request, _('Please enter your order number and email below to view your order.'))
        return redirect('core:store_track')

    ctx = {
        'config': SiteConfig.load(),
        'order': order,
        'items': order.items.select_related('product').all(),
        'currency': _get_store_currency(request),
        'page_seo_title': f"{_('Order')} {order.order_number} | getNexiro Store",
        'noindex': True,
        'breadcrumbs': [
            {'name': _('Home'), 'url': reverse('core:home')},
            {'name': _('Store'), 'url': reverse('core:store')},
            {'name': order.order_number, 'url': request.path},
        ],
    }
    return render(request, 'core/store_order_detail.html', ctx)


def store_order_track(request):
    """Public dropship order tracker (requires matching Order Number + Email)."""
    config = SiteConfig.load()
    error = ''
    if request.method == 'POST':
        order_number = (request.POST.get('order_number') or '').strip().upper()
        email = (request.POST.get('email') or '').strip().lower()
        order = StoreOrder.objects.filter(order_number__iexact=order_number, customer_email__iexact=email).first()
        if order:
            _remember_owned_order(request, order)
            return redirect(f"{reverse('core:store_order_detail', kwargs={'order_number': order.order_number})}?token={order.access_token}")
        error = _('No matching order found. Please verify both your Order Number and Email Address.')

    return render(request, 'core/store_track.html', {
        'config': config,
        'error': error,
        'page_seo_title': f"{_('Track Your Order')} | getNexiro Store",
        'noindex': True,
        'breadcrumbs': [
            {'name': _('Home'), 'url': reverse('core:home')},
            {'name': _('Store'), 'url': reverse('core:store')},
            {'name': _('Track Order'), 'url': request.path},
        ],
    })
