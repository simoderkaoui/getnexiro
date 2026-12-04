"""
getNexiro Store — Dropshipping & Supplier Fulfillment Engine.

Supports:
- Automated margin & profit calculations per product and per order
- CJ Dropshipping / Printful / AliExpress / Digital Vault supplier mapping
- Structured supplier dispatch payload & CSV export for 1-click fulfillment
- Optional live API hooks when CJ_API_KEY / PRINTFUL_API_KEY are configured
- URL metadata importer helper for quickly onboarding new dev products from the web
"""

import csv
import html
import io
import json
import logging
import re
import urllib.request
from decimal import Decimal
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


def build_supplier_dispatch_payload(order):
    """
    Build a structured dropshipping fulfillment payload grouped by supplier,
    ready for CJ Dropshipping / Printful / AliExpress manual or API placement.
    """
    grouped = {}
    for item in order.items.select_related('product', 'product__supplier').all():
        if item.product_type == 'digital_tool':
            continue
        supplier_key = item.supplier_name or 'Direct Supplier'
        grouped.setdefault(supplier_key, {
            'supplier': supplier_key,
            'platform': item.product.supplier.platform if item.product and item.product.supplier else 'manual',
            'order_number': order.order_number,
            'ship_to': {
                'name': order.customer_name,
                'phone': order.customer_phone,
                'email': order.customer_email,
                'address': order.address_line,
                'city': order.city,
                'postal_code': order.postal_code,
                'country': order.country,
                'notes': order.shipping_notes,
            },
            'items': [],
        })
        grouped[supplier_key]['items'].append({
            'product_title': item.product_title,
            'store_sku': item.product_sku,
            'supplier_sku': item.supplier_sku,
            'supplier_product_url': item.supplier_product_url,
            'variant': item.selected_variant,
            'quantity': item.quantity,
            'unit_cost_usd': str(item.unit_cost_usd),
        })
    return list(grouped.values())


def dispatch_order_to_suppliers(order):
    """
    Attempt automated API dispatch where supplier API keys are configured
    (e.g. Printful / CJ Dropshipping), and otherwise mark as awaiting manual
    supplier placement with complete dispatch notes attached.
    """
    batches = build_supplier_dispatch_payload(order)
    if not batches:
        # Pure digital order — mark delivered immediately once paid
        if order.payment_status == 'paid':
            order.fulfillment_status = 'delivered'
            order.save(update_fields=['fulfillment_status'])
        return {'dispatched': 0, 'manual': 0, 'message': 'Digital-only order fulfilled automatically.'}

    dispatched_count = 0
    manual_count = 0
    notes = []

    printful_key = getattr(settings, 'PRINTFUL_API_KEY', '').strip()

    for batch in batches:
        platform = batch.get('platform', 'manual')
        if platform == 'printful' and printful_key:
            try:
                ok, ext_id = _submit_printful_order(batch, printful_key)
                if ok:
                    dispatched_count += 1
                    notes.append(f"[Printful] Order submitted: {ext_id}")
                    if not order.supplier_order_ref:
                        order.supplier_order_ref = ext_id
                    continue
            except Exception as exc:
                logger.warning("Printful dispatch failed for %s: %s", order.order_number, exc)
                notes.append(f"[Printful API fallback -> manual]: {exc}")

        manual_count += 1
        skus = ', '.join(
            f"{i['quantity']}x {i['supplier_sku'] or i['store_sku']}" for i in batch['items']
        )
        notes.append(f"[{batch['supplier']}] Ready for placement: {skus}")

    if order.fulfillment_status == 'pending':
        order.fulfillment_status = 'ordered_from_supplier' if dispatched_count and not manual_count else 'awaiting_supplier'

    stamp = timezone.now().strftime('%Y-%m-%d %H:%M UTC')
    addition = f"\n--- Dispatch ({stamp}) ---\n" + "\n".join(notes)
    order.admin_notes = (order.admin_notes + addition).strip()
    order.save(update_fields=['fulfillment_status', 'supplier_order_ref', 'admin_notes'])
    return {
        'dispatched': dispatched_count,
        'manual': manual_count,
        'message': '; '.join(notes),
    }


def _submit_printful_order(batch, api_key):
    """Submit a POD order to Printful REST API v1."""
    ship_to = batch['ship_to']
    payload = {
        'external_id': batch['order_number'],
        'recipient': {
            'name': ship_to['name'],
            'address1': ship_to['address'],
            'city': ship_to['city'],
            'country_code': (ship_to['country'] or 'MA')[:2].upper(),
            'zip': ship_to['postal_code'] or '90000',
            'phone': ship_to['phone'],
            'email': ship_to['email'],
        },
        'items': [
            {
                'sync_variant_id': item['supplier_sku'],
                'quantity': item['quantity'],
            }
            for item in batch['items']
            if str(item['supplier_sku']).isdigit()
        ],
    }
    if not payload['items']:
        return False, 'No numeric Printful sync_variant_id found on items'

    req = urllib.request.Request(
        'https://api.printful.com/orders',
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        ext_id = str(data.get('result', {}).get('id', ''))
        return bool(ext_id), ext_id


def export_supplier_orders_csv(queryset):
    """Generate a clean CSV file for bulk uploading orders into DSers / AliExpress / CJ Dropshipping."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        'Order Number', 'Created At', 'Payment Status', 'Customer Name', 'Phone', 'Email',
        'Street Address', 'City', 'Postal Code', 'Country',
        'Supplier', 'Product Title', 'Variant', 'Supplier SKU', 'Quantity',
        'Unit Supplier Cost (USD)', 'Supplier Product URL',
    ])
    for order in queryset.prefetch_related('items'):
        for item in order.items.all():
            if item.product_type == 'digital_tool':
                continue
            writer.writerow([
                order.order_number,
                order.created_at.strftime('%Y-%m-%d %H:%M'),
                order.get_payment_status_display(),
                order.customer_name,
                order.customer_phone,
                order.customer_email,
                order.address_line,
                order.city,
                order.postal_code,
                order.country,
                item.supplier_name,
                item.product_title,
                item.selected_variant,
                item.supplier_sku or item.product_sku,
                item.quantity,
                str(item.unit_cost_usd),
                item.supplier_product_url,
            ])
    return buf.getvalue()


def fetch_supplier_product_preview(url, timeout=8):
    """
    Lightweight OpenGraph metadata fetcher for onboarding a dropship product URL
    (AliExpress, CJ Dropshipping, Amazon, Printful, Gumroad, GitHub, etc.).
    Never bypasses anti-bot walls; falls back cleanly on any block/timeout.
    """
    result = {'title': '', 'description': '', 'image': '', 'url': url, 'ok': False, 'error': ''}
    if not url or not url.startswith(('http://', 'https://')):
        result['error'] = 'Invalid URL'
        return result
    try:
        req = urllib.request.Request(
            url,
            headers={'User-Agent': 'Mozilla/5.0 (compatible; getNexiroStoreImporter/1.0)'},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(250_000).decode('utf-8', errors='ignore')

        def _meta(prop):
            m = re.search(
                rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']+)["\']',
                raw,
                re.IGNORECASE,
            )
            if not m:
                m = re.search(
                    rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(prop)}["\']',
                    raw,
                    re.IGNORECASE,
                )
            return html.unescape(m.group(1)).strip() if m else ''

        title = _meta('og:title')
        if not title:
            tm = re.search(r'<title[^>]*>(.*?)</title>', raw, re.IGNORECASE | re.DOTALL)
            title = html.unescape(tm.group(1)).strip() if tm else ''
        result['title'] = title[:160]
        result['description'] = (_meta('og:description') or _meta('description'))[:500]
        result['image'] = _meta('og:image')[:500]
        result['ok'] = bool(result['title'])
    except Exception as exc:
        result['error'] = str(exc)
    return result
