"""
getNexiro — Custom Middleware for Canonical Host, URL normalization, and SEO hygiene.
"""

import re
import urllib.parse
from django.http import HttpResponsePermanentRedirect
from django.conf import settings


def normalize_uri(path):
    """
    Decodes percent-encoded characters and repairs latin-1 decoded UTF-8 mojibake
    commonly introduced by WSGI servers like Apache mod_passenger.
    """
    if not path:
        return path
    if '%' in path:
        try:
            path = urllib.parse.unquote(path, encoding='utf-8')
        except Exception:
            pass
    try:
        path = path.encode('iso-8859-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return path


KNOWN_LANGS = {'en', 'fr', 'ar'}

# Canonical ASCII URL Slugs across all languages (EN, FR, AR)
# All legacy localized aliases (French / Arabic) permanently 301 redirect to these
CANONICAL_SLUGS = {
    'en': {
        'about': 'about', 'a-propos': 'about', 'من-نحن': 'about',
        'services': 'services', 'خدمات': 'services',
        'projects': 'projects', 'projets': 'projects', 'مشاريع': 'projects',
        'blog': 'blog', 'مدونة': 'blog',
        'contact': 'contact', 'تواصل': 'contact',
    },
    'fr': {
        'about': 'about', 'a-propos': 'about', 'من-نحن': 'about',
        'services': 'services', 'خدمات': 'services',
        'projects': 'projects', 'projets': 'projects', 'مشاريع': 'projects',
        'blog': 'blog', 'مدونة': 'blog',
        'contact': 'contact', 'تواصل': 'contact',
    },
    'ar': {
        'about': 'about', 'a-propos': 'about', 'من-نحن': 'about',
        'services': 'services', 'خدمات': 'services',
        'projects': 'projects', 'projets': 'projects', 'مشاريع': 'projects',
        'blog': 'blog', 'مدونة': 'blog',
        'contact': 'contact', 'تواصل': 'contact',
    },
}

NON_PREFIX_MAP = {
    # Arabic localized aliases
    'من-نحن': '/ar/about/',
    'خدمات': '/ar/services/',
    'مشاريع': '/ar/projects/',
    'مدونة': '/ar/blog/',
    'تواصل': '/ar/contact/',
    # French localized aliases
    'a-propos': '/fr/about/',
    'projets': '/fr/projects/',
    # English default sections (aligned with root /en/ canonicals)
    'about': '/en/about/',
    'services': '/en/services/',
    'projects': '/en/projects/',
    'blog': '/en/blog/',
    'contact': '/en/contact/',
    'packages': '/en/packages/',
    'client-dashboard-demo': '/en/client-dashboard-demo/',
    'quote': '/en/quote/',
    'store': '/en/store/',
    'privacy-policy': '/en/privacy-policy/',
    'terms-of-service': '/en/terms-of-service/',
}

ALL_KNOWN_SECTIONS = set()
for _lang_map in CANONICAL_SLUGS.values():
    ALL_KNOWN_SECTIONS.update(_lang_map.keys())
ALL_KNOWN_SECTIONS.update(NON_PREFIX_MAP.keys())


def clean_language_path(path):
    """
    Detects and cleans duplicate, nested, or chained language prefixes and sections.
    Examples:
      /ar/من-نحن/ar/خدمات/ -> /ar/خدمات/
      /ar/من-نحن/ar/services/ -> /ar/خدمات/
      /ar/من-نحن/خدمات/ -> /ar/خدمات/
      /ar/من-نحن/services/ -> /ar/خدمات/
      /ar/من-نحن/ar/ar/ -> /ar/من-نحن/
      /ar/من-نحن/ar/ -> /ar/من-نحن/
      /ar/ar/ -> /ar/
      /en/about/en/services/ -> /en/services/
      /fr/a-propos/fr/services/ -> /fr/services/
      /services/ -> /en/services/
      /من-نحن/ -> /ar/about/
      / -> /en/
    """
    if not path or path == '/':
        target_lang = getattr(settings, 'LANGUAGE_CODE', 'en') or 'en'
        return f"/{target_lang}/"

    # First normalize encoding & repair any latin-1 mojibake
    path = normalize_uri(path)

    # Collapse consecutive slashes
    collapsed = re.sub(r'/+', '/', path)
    parts = [p for p in collapsed.strip('/').split('/') if p]
    if not parts:
        return '/'

    # 1. Deduplicate adjacent language codes at start (e.g. ['en', 'ar', 'about'] -> ['en', 'about'])
    while len(parts) > 1 and parts[0] in KNOWN_LANGS and parts[1] in KNOWN_LANGS:
        parts.pop(1)

    # 2. Check if multiple language codes exist anywhere in parts
    lang_indices = [i for i, p in enumerate(parts) if p in KNOWN_LANGS]

    if len(lang_indices) > 1:
        last_idx = lang_indices[-1]
        if last_idx == len(parts) - 1:
            # Trailing language code (e.g. ['ar', 'من-نحن', 'ar']) -> strip trailing
            parts = parts[:last_idx]
            return clean_language_path('/' + '/'.join(parts) + '/')
        else:
            # Chained navigation (e.g. ['ar', 'من-نحن', 'ar', 'خدمات']) -> use last segment
            parts = parts[last_idx:]
            return clean_language_path('/' + '/'.join(parts) + '/')

    # 3. Extract single language code
    if parts[0] in KNOWN_LANGS:
        lang = parts[0]
        subparts = parts[1:]
    else:
        lang = None
        subparts = parts

    # Remove any trailing language codes in subparts
    while len(subparts) >= 1 and subparts[-1] in KNOWN_LANGS:
        subparts.pop()

    # 4. Check if multiple top-level sections are chained in subparts
    # e.g. /ar/من-نحن/خدمات/ or /ar/من-نحن/services/
    section_indices = [i for i, p in enumerate(subparts) if p in ALL_KNOWN_SECTIONS]
    if len(section_indices) > 1:
        last_sec_idx = section_indices[-1]
        subparts = subparts[last_sec_idx:]

    # If no language prefix was specified in URL, resolve via NON_PREFIX_MAP or fallback to default lang (en)
    if lang is None:
        if subparts and subparts[0] in NON_PREFIX_MAP:
            target_base = NON_PREFIX_MAP[subparts[0]].rstrip('/')
            rest = '/' + '/'.join(subparts[1:]) if len(subparts) > 1 else ''
            return f"{target_base}{rest}/"
        target_lang = getattr(settings, 'LANGUAGE_CODE', 'en') or 'en'
    else:
        target_lang = lang

    if subparts:
        # Canonicalize first section slug
        first_sec = subparts[0]
        if target_lang in CANONICAL_SLUGS and first_sec in CANONICAL_SLUGS[target_lang]:
            first_sec = CANONICAL_SLUGS[target_lang][first_sec]
            subparts[0] = first_sec
        return f"/{target_lang}/" + "/".join(subparts) + "/"
    else:
        return f"/{target_lang}/"


class CanonicalHostMiddleware:
    """
    Enforces canonical non-www and HTTPS host redirect (e.g. www.getnexiro.com -> getnexiro.com).
    Ensures a single 301 hop without duplicate redirects or redirect chains.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(':')[0].lower()
        is_www = host.startswith('www.')
        proto = request.META.get('HTTP_X_FORWARDED_PROTO', '')
        is_insecure = (not request.is_secure() and proto == 'http')

        if is_www or (is_insecure and 'getnexiro.com' in host and not settings.DEBUG):
            canonical_host = re.sub(r'^www\.', '', host)
            raw_path = request.path_info
            # Directly compute final canonical path so this is a 1-hop 301 redirect
            if raw_path.startswith(('/static/', '/media/', '/admin/', '/robots.txt', '/sitemap.xml', '/i18n/', '/favicon.ico', '/site.webmanifest')):
                target_path = raw_path
            else:
                target_path = clean_language_path(raw_path)
            
            qs = request.META.get('QUERY_STRING')
            target = f"https://{canonical_host}{target_path}"
            if qs:
                target += f"?{qs}"
            return HttpResponsePermanentRedirect(target)
        return self.get_response(request)


class UrlNormalizationMiddleware:
    """
    1. Unquotes non-ASCII / Arabic percent-encoded paths (e.g. /ar/%D9%85%D9%86-%D9%86%D8%AD%D9%86/ -> /ar/من-نحن/)
       so Django's URL resolver matches translated route patterns cleanly.
    2. Strips duplicate or trailing language codes (e.g. /ar/من-نحن/ar/ar/ -> /ar/من-نحن/)
       via 301 permanent redirect.
    3. Handles 301 redirects for language slug aliases (e.g. /ar/about/ -> /ar/من-نحن/, /fr/about/ -> /fr/a-propos/)
       ensuring 0 broken links across languages and perfect SEO parity.
    4. Handles 301 redirects for unprefixed translated routes (e.g. /من-نحن/ -> /ar/من-نحن/).
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 0. Enforce empty SCRIPT_NAME and root prefix for domain-root deployment.
        # This prevents Apache mod_passenger on cPanel from corrupting reverse()
        # and template link generation when serving non-ASCII / Arabic routes.
        request.META['SCRIPT_NAME'] = ''
        from django.urls import set_script_prefix
        set_script_prefix('/')

        # 1. Normalize path_info and path
        request.path_info = normalize_uri(request.path_info)
        request.path = normalize_uri(request.path)

        path = request.path_info

        # Skip static / media / admin / robots / sitemap / icons / manifest
        if path.startswith(('/static/', '/media/', '/admin/', '/robots.txt', '/sitemap.xml', '/i18n/', '/favicon.ico', '/site.webmanifest')):
            return self.get_response(request)

        # 2. Check for duplicate or trailing language codes (e.g. /ar/من-نحن/ar/ar/ -> /ar/من-نحن/)
        cleaned = clean_language_path(path)

        # Check if canonical slug redirect applies on the cleaned path
        parts = cleaned.strip('/').split('/')
        if parts and parts[0] in CANONICAL_SLUGS and len(parts) >= 2:
            lang = parts[0]
            section = parts[1]
            canonical = CANONICAL_SLUGS[lang].get(section)
            if canonical and canonical != section:
                rest = '/' + '/'.join(parts[2:]) if len(parts) > 2 else ''
                cleaned = f"/{lang}/{canonical}{rest}/"

        if cleaned != path:
            cleaned = re.sub(r'/+', '/', cleaned)
            qs = request.META.get('QUERY_STRING')
            target = f"{cleaned}?{qs}" if qs else cleaned
            return HttpResponsePermanentRedirect(target)

        # 3. Check for unprefixed localized slug (e.g. /من-نحن/ -> /ar/من-نحن/)
        if parts and parts[0] in NON_PREFIX_MAP:
            target_base = NON_PREFIX_MAP[parts[0]].rstrip('/')
            rest = '/' + '/'.join(parts[1:]) if len(parts) > 1 else ''
            target = f"{target_base}{rest}/"
            qs = request.META.get('QUERY_STRING')
            if qs:
                target += f"?{qs}"
            return HttpResponsePermanentRedirect(target)

        return self.get_response(request)


class SecurityHeadersMiddleware:
    """
    Adds additional security headers to all responses:
    - Permissions-Policy: restrict access to sensitive browser APIs
    - Content-Security-Policy: restrict resource loading to trusted origins
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Permissions-Policy — restrict sensitive APIs
        response['Permissions-Policy'] = (
            'camera=(), microphone=(), geolocation=(), '
            'payment=(), usb=(), magnetometer=(), gyroscope=()'
        )

        # Prevent indexing of utility, AJAX, cart, payment, and confirmation endpoints
        noindex_prefixes = (
            '/search/', '/newsletter/', '/store/cart/', '/store/checkout/',
            '/store/currency/', '/store/payment/', '/store/order/',
            '/confirm/', '/unsubscribe/',
        )
        req_path = request.path or '/'
        if any(seg in req_path for seg in noindex_prefixes):
            response.setdefault('X-Robots-Tag', 'noindex, nofollow')

        # Content-Security-Policy — allow only trusted origins
        # Relaxed enough for GTM, Google Fonts, YouTube embeds, PayPal, and inline styles
        if not request.path.startswith('/admin/'):
            response['Content-Security-Policy'] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' https://www.googletagmanager.com https://www.google-analytics.com https://ssl.google-analytics.com https://www.paypal.com https://www.sandbox.paypal.com; "
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com; "
                "img-src 'self' data: https: blob:; "
                "connect-src 'self' https://www.google-analytics.com https://analytics.google.com https://region1.google-analytics.com https://www.paypal.com https://www.sandbox.paypal.com; "
                "frame-src 'self' https://www.google.com https://www.youtube.com https://www.googletagmanager.com https://www.paypal.com https://www.sandbox.paypal.com; "
                "object-src 'none'; "
                "base-uri 'self'; "
                "form-action 'self' https://www.paypal.com https://www.sandbox.paypal.com"
            )

        return response
