"""
Django settings for getNexiro project.
Luxury B2B Software Development Agency — Tangier, Morocco
"""

import os
import sys
from pathlib import Path
from django.utils.translation import gettext_lazy as _

# ──────────────────────────────────────────────
# Paths
# ──────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env file if present
_env_file = BASE_DIR / '.env'
if _env_file.exists():
    try:
        with open(_env_file, 'r', encoding='utf-8') as _f:
            for _line in _f:
                _line = _line.strip()
                if _line and not _line.startswith('#') and '=' in _line:
                    _k, _v = _line.split('=', 1)
                    os.environ.setdefault(_k.strip(), _v.strip().strip('\'"'))
    except Exception:
        pass

# ──────────────────────────────────────────────
# Security
# ──────────────────────────────────────────────
SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-change-me-in-production-getnexiro-2025')
DEBUG = os.environ.get('DEBUG', 'True').lower() in ('true', '1', 't')
ALLOWED_HOSTS = ['*', 'getnexiro.com', 'www.getnexiro.com', 'getnexiro.pythonanywhere.com']
CSRF_TRUSTED_ORIGINS = [
    'https://getnexiro.com',
    'http://getnexiro.com',
    'https://www.getnexiro.com',
    'http://www.getnexiro.com',
    'https://getnexiro.pythonanywhere.com',
    'http://getnexiro.pythonanywhere.com',
    'https://*.pythonanywhere.com',
]

# Canonical site URL (no trailing slash) -- used for hreflang, og:url, sitemap
SITE_URL = os.environ.get('SITE_URL', 'https://getnexiro.com')

# Enforce root script prefix for domain-root deployment (prevents Passenger/Apache WSGI
# on cPanel from mangling non-ASCII / Arabic URLs into SCRIPT_NAME and breaking reverse())
FORCE_SCRIPT_NAME = ''

# Analytics & Google Tag Manager
GTM_ID = os.environ.get('GTM_ID', 'GTM-PB4N5P47')
ANALYTICS_PROVIDER = os.environ.get('ANALYTICS_PROVIDER', 'gtm')  # 'gtm', 'ga4', or 'plausible'
ANALYTICS_ID = os.environ.get('ANALYTICS_ID', 'GTM-PB4N5P47')

# ──────────────────────────────────────────────
# Installed Apps
# ──────────────────────────────────────────────
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Local apps
    'core',
]

# ──────────────────────────────────────────────
# Middleware
# ──────────────────────────────────────────────
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'core.middleware.CanonicalHostMiddleware',
    'core.middleware.UrlNormalizationMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    # i18n: LocaleMiddleware must come after SessionMiddleware and before CommonMiddleware
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.middleware.SecurityHeadersMiddleware',
]

ROOT_URLCONF = 'getnexiro.urls'

# ──────────────────────────────────────────────
# Templates
# ──────────────────────────────────────────────
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.template.context_processors.i18n',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.site_settings',
            ],
            'builtins': [
                'core.templatetags.core_tags',
            ],
        },
    },
]

WSGI_APPLICATION = 'getnexiro.wsgi.application'

# ──────────────────────────────────────────────
# Database (SQLite for development)
# ──────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

# ──────────────────────────────────────────────
# Password validation
# ──────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ──────────────────────────────────────────────
# Internationalization (i18n)
# ──────────────────────────────────────────────
LANGUAGE_CODE = 'en'
TIME_ZONE = 'Africa/Casablanca'
USE_I18N = True
USE_TZ = True

# Supported languages: English, French, Arabic
LANGUAGES = [
    ('en', _('English')),
    ('fr', _('Français')),
    ('ar', _('العربية')),
]

# Path to locale files
LOCALE_PATHS = [
    BASE_DIR / 'locale',
]

# ──────────────────────────────────────────────
# Static files (CSS, JavaScript, Images)
# ──────────────────────────────────────────────
STATIC_URL = '/static/'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedStaticFilesStorage'
WHITENOISE_MAX_AGE = 31536000  # 1 year cache for static files (hashed names)

# ──────────────────────────────────────────────
# Media files (User uploads)
# ──────────────────────────────────────────────
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
DATA_UPLOAD_MAX_MEMORY_SIZE = 52428800  # 50 MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 52428800  # 50 MB
DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000

# ──────────────────────────────────────────────
# Default primary key field type
# ──────────────────────────────────────────────
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ──────────────────────────────────────────────
# Email Configuration (SMTP & Anti-Spam Deliverability)
# ──────────────────────────────────────────────
# In local development without credentials, console backend safely displays emails in terminal.
# When EMAIL_HOST_USER is provided (or in production), SMTP backend delivers live emails.
EMAIL_BACKEND = os.environ.get(
    'EMAIL_BACKEND',
    'django.core.mail.backends.smtp.EmailBackend' if os.environ.get('EMAIL_HOST_USER')
    else 'django.core.mail.backends.console.EmailBackend'
)
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com')
# Automatically resolve common cPanel hostname mismatch:
# The server's SSL certificate is issued for getnexiro.com, not mail.getnexiro.com.
if EMAIL_HOST in ('mail.getnexiro.com', 'mail.getnexiro.ma'):
    EMAIL_HOST = 'getnexiro.com'

EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
if EMAIL_PORT == 465:
    EMAIL_USE_SSL = True
    EMAIL_USE_TLS = False
else:
    EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').lower() in ('true', '1', 't')
    EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False').lower() in ('true', '1', 't')

EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'getNexiro <contact@getnexiro.com>')
SERVER_EMAIL = os.environ.get('SERVER_EMAIL', DEFAULT_FROM_EMAIL)
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT', '10'))

# Detect if running under manage.py test
TESTING = 'test' in sys.argv or any('test' in arg for arg in sys.argv)

# ──────────────────────────────────────────────
# Production Security Settings (enabled when DEBUG=False)
# ──────────────────────────────────────────────
if not DEBUG:
    # HTTPS / SSL
    SECURE_SSL_REDIRECT = (
        not TESTING and
        os.environ.get('SECURE_SSL_REDIRECT', 'True').lower() in ('true', '1', 't')
    )
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

    # HSTS (1 year — standard production value)
    SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '31536000'))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

    # Cookie security
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

    # Content security
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_BROWSER_XSS_FILTER = True
    X_FRAME_OPTIONS = 'DENY'

    # Referrer policy
    SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# ──────────────────────────────────────────────
# Caching (file-based for cPanel / SQLite sites)
# ──────────────────────────────────────────────
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
        'LOCATION': BASE_DIR / 'cache',
        'TIMEOUT': 600,  # 10 minutes default
        'OPTIONS': {
            'MAX_ENTRIES': 1000,
        },
    }
}

# ──────────────────────────────────────────────
# Logging (production error tracking)
# ──────────────────────────────────────────────
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{asctime}] {levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'file': {
            'level': 'WARNING',
            'class': 'logging.FileHandler',
            'filename': BASE_DIR / 'logs' / 'django.log',
            'formatter': 'verbose',
        },
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['file', 'console'],
            'level': 'WARNING',
            'propagate': True,
        },
        'core': {
            'handlers': ['file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

# ──────────────────────────────────────────────
# Store, Dropshipping & Payment Gateways
# ──────────────────────────────────────────────
STORE_USD_TO_MAD = float(os.environ.get('STORE_USD_TO_MAD', '10.00'))
STORE_USD_TO_EUR = float(os.environ.get('STORE_USD_TO_EUR', '0.92'))
STORE_FREE_SHIPPING_THRESHOLD_USD = float(os.environ.get('STORE_FREE_SHIPPING_THRESHOLD_USD', '50.00'))
STORE_SHIPPING_FEE_MA_USD = float(os.environ.get('STORE_SHIPPING_FEE_MA_USD', '3.50'))      # ~35 MAD
STORE_SHIPPING_FEE_INTL_USD = float(os.environ.get('STORE_SHIPPING_FEE_INTL_USD', '8.00'))  # $8 flat intl shipping

# Moroccan Gateway: CMI (Centre Monétique Interbancaire)
CMI_CLIENT_ID = os.environ.get('CMI_CLIENT_ID', '')
CMI_STORE_KEY = os.environ.get('CMI_STORE_KEY', '')
CMI_SANDBOX = os.environ.get('CMI_SANDBOX', 'True').lower() in ('true', '1', 't')
CMI_GATEWAY_URL = os.environ.get(
    'CMI_GATEWAY_URL',
    'https://testpayment.cmi.co.ma/fim/est3Dgate' if CMI_SANDBOX else 'https://payment.cmi.co.ma/fim/est3Dgate'
)

# International Gateway: PayPal REST Orders v2
PAYPAL_MODE = os.environ.get('PAYPAL_MODE', 'sandbox').lower()  # 'sandbox' or 'live'
PAYPAL_CLIENT_ID = os.environ.get('PAYPAL_CLIENT_ID', '')
PAYPAL_CLIENT_SECRET = os.environ.get('PAYPAL_CLIENT_SECRET', '')
PAYPAL_API_BASE = (
    'https://api-m.paypal.com' if PAYPAL_MODE == 'live' else 'https://api-m.sandbox.paypal.com'
)

# Dropshipping Supplier API Keys (optional — manual 1-click links & CSV always work)
CJ_API_KEY = os.environ.get('CJ_API_KEY', '')
PRINTFUL_API_KEY = os.environ.get('PRINTFUL_API_KEY', '')
