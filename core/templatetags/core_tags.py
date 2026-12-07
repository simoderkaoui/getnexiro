import re
import urllib.parse
from django import template
from django.conf import settings
from django.utils.translation import get_language, override
from django.urls import resolve, reverse, Resolver404, NoReverseMatch
from django.templatetags.static import static

register = template.Library()

PAGE_CANONICAL_KEYS = {
    'about': 'about', 'a-propos': 'about', 'من-نحن': 'about',
    'services': 'services', 'خدمات': 'services',
    'projects': 'projects', 'projets': 'projects', 'مشاريع': 'projects',
    'blog': 'blog', 'مدونة': 'blog',
    'contact': 'contact', 'تواصل': 'contact',
    'privacy-policy': 'privacy-policy',
    'terms-of-service': 'terms-of-service',
    'quote': 'quote',
    'packages': 'packages',
    'booking': 'booking',
    'checklist': 'checklist',
    'store': 'store',
}

CANONICAL_TARGET_SLUGS = {
    'en': {
        'about': 'about', 'services': 'services', 'projects': 'projects',
        'blog': 'blog', 'contact': 'contact', 'privacy-policy': 'privacy-policy',
        'terms-of-service': 'terms-of-service', 'quote': 'quote',
        'packages': 'packages', 'booking': 'booking', 'checklist': 'checklist', 'store': 'store',
    },
    'fr': {
        'about': 'about', 'services': 'services', 'projects': 'projects',
        'blog': 'blog', 'contact': 'contact', 'privacy-policy': 'privacy-policy',
        'terms-of-service': 'terms-of-service', 'quote': 'quote',
        'packages': 'packages', 'booking': 'booking', 'checklist': 'checklist', 'store': 'store',
    },
    'ar': {
        'about': 'about', 'services': 'services', 'projects': 'projects',
        'blog': 'blog', 'contact': 'contact', 'privacy-policy': 'privacy-policy',
        'terms-of-service': 'terms-of-service', 'quote': 'quote',
        'packages': 'packages', 'booking': 'booking', 'checklist': 'checklist', 'store': 'store',
    },
}


@register.filter(name='translate_url')
def translate_url(url, lang_code):
    """
    Given a URL path and a target language code, translate the URL
    to the target language route (e.g. /fr/a-propos/ -> /ar/من-نحن/).
    Cleans duplicate/trailing language codes and falls back gracefully.
    """
    if not url:
        return f'/{lang_code}/'
    try:
        from core.middleware import clean_language_path
        parsed = urllib.parse.urlsplit(str(url))
        cleaned_path = clean_language_path(parsed.path)
        raw_path = urllib.parse.unquote(cleaned_path)
        collapsed = re.sub(r'/+', '/', raw_path)
        parts = [p for p in collapsed.strip('/').split('/') if p]

        if not parts:
            return f'/{lang_code}/'

        known_langs = ('en', 'fr', 'ar')
        if parts[0] in known_langs:
            src_lang = parts[0]
            subparts = parts[1:]
        else:
            src_lang = get_language() or 'en'
            subparts = parts

        # Clean trailing or duplicate language tokens
        while len(subparts) >= 1 and subparts[-1] in known_langs:
            subparts.pop()
        while subparts and subparts[0] in known_langs:
            subparts.pop(0)

        if not subparts:
            qs = f"?{parsed.query}" if parsed.query else ""
            return f"/{lang_code}/{qs}"

        # 1. Try standard Django reverse first with src_lang resolution
        resolved_path = None
        try:
            with override(src_lang):
                test_path = f"/{src_lang}/" + "/".join(subparts) + ("/" if raw_path.endswith('/') else "")
                match = resolve(test_path)
                view_name = f"{match.namespace}:{match.url_name}" if match.namespace else match.url_name
                with override(lang_code):
                    resolved_path = reverse(view_name, args=match.args, kwargs=match.kwargs)
                    resolved_path = urllib.parse.unquote(resolved_path)
        except (Resolver404, NoReverseMatch, Exception):
            pass

        if resolved_path:
            qs = f"?{parsed.query}" if parsed.query else ""
            return f"{resolved_path}{qs}"

        # 2. Fallback to canonical slug table
        first_slug = subparts[0]
        canonical_key = PAGE_CANONICAL_KEYS.get(first_slug)
        if canonical_key:
            target_slug = CANONICAL_TARGET_SLUGS.get(lang_code, {}).get(canonical_key, canonical_key)
            rest = "/" + "/".join(subparts[1:]) if len(subparts) > 1 else ""
            trailing = "/" if raw_path.endswith('/') or not rest else ""
            qs = f"?{parsed.query}" if parsed.query else ""
            return f"/{lang_code}/{target_slug}{rest}{trailing}{qs}"

        return f'/{lang_code}/'
    except Exception:
        return f'/{lang_code}/'


def _format_seo_title(raw_title, default_brand=" | getNexiro"):
    """
    Format and trim title according to SEO rules:
    - Primary keyword first
    - Brand suffix last as ' | getNexiro'
    - Total length <= 60 characters
    - Clean word boundary truncation (never cuts words in half)
    """
    if not raw_title:
        return f"Web & App Development in Tangier{default_brand}"

    title = str(raw_title).strip()

    # Remove any existing legacy brand suffixes or redundant tags
    suffixes = [
        "— Web & App Development Agency in Tangier, Morocco",
        "- Web & App Development Agency in Tangier, Morocco",
        " — Web & App Development Agency",
        " | Tangier, Morocco",
        "— Tangier, Morocco",
        " | Tangier",
        "— Tangier",
        " | getNexiro",
        "— getNexiro",
        "- getNexiro",
    ]
    for suf in suffixes:
        if title.endswith(suf):
            title = title[:-len(suf)].strip()

    # Deduplicate repeated city names e.g. "Web Development in Tangier, Morocco in Tangier"
    title = re.sub(r'(\bin Tangier\b.*?)\bin Tangier\b', r'\1', title, flags=re.IGNORECASE).strip()
    title = re.sub(r'\s+', ' ', title).strip()

    max_len = 60
    brand_len = len(default_brand)
    avail_len = max_len - brand_len
    if len(title) > avail_len:
        trimmed = title[:avail_len].rsplit(' ', 1)[0].rstrip(' —-|,')
        if len(trimmed) >= 15:
            title = trimmed
        else:
            title = title[:avail_len].rstrip(' —-|,')
    return f"{title}{default_brand}"


def _format_seo_description(raw_desc, fallback_text=None, lang='en'):
    """
    Format description according to SEO rules:
    - Length strictly between 120 and 155 characters
    - Contains keyword and call to action
    - Never empty
    """
    cta_map = {
        'en': ' Request a free quote today.',
        'fr': ' Demandez votre devis gratuit.',
        'ar': ' اطلب عرض سعر مجاني لمشروعك.',
    }
    cta = cta_map.get(lang, cta_map['en'])

    desc = ''
    if raw_desc:
        desc = re.sub(r'<[^>]+>', ' ', str(raw_desc))
        desc = ' '.join(desc.split()).strip()

    if not desc and fallback_text:
        desc = re.sub(r'<[^>]+>', ' ', str(fallback_text))
        desc = ' '.join(desc.split()).strip()

    if not desc:
        default_descs = {
            'en': 'Premier web and mobile app development agency in Tangier, Morocco. We engineer high-performance platforms for SMBs. Request your free quote today.',
            'fr': 'Agence web et mobile à Tanger au Maroc. Nous concevons des applications performantes pour entreprises. Demandez votre devis gratuit dès aujourd\'hui.',
            'ar': 'وكالة رائدة في تطوير مواقع وتطبيقات الجوال بطنجة والمغرب. تصمم منصات رقمية عالية الأداء للشركات. اطلب عرض سعر مجاني لمشروعك الآن.',
        }
        return default_descs.get(lang, default_descs['en'])

    # Ensure length between 120 and 155 characters
    if len(desc) < 120:
        if not any(call in desc.lower() for call in ['quote', 'contact', 'devis', 'demandez', 'تواصل', 'اطلب']):
            desc = desc.rstrip('. ') + '.' + cta

    if len(desc) < 120:
        padding = {
            'en': ' Scalable software engineering and digital solutions in Tangier, Morocco.',
            'fr': ' Ingénierie logicielle et solutions numériques sur mesure à Tanger, Maroc.',
            'ar': ' حلول برمجية وهندسة رقمية مخصصة للشركات في طنجة، المغرب.',
        }
        desc = desc.rstrip('. ') + '.' + padding.get(lang, padding['en'])

    if len(desc) > 155:
        trimmed = desc[:154].rsplit(' ', 1)[0].rstrip('.,—;-') + '.'
        if len(trimmed) >= 120:
            desc = trimmed
        else:
            desc = desc[:154] + '.'

    return desc


from django.template.loader import render_to_string
from django.utils.safestring import mark_safe


@register.simple_tag(takes_context=True)
def render_seo(context, obj=None, title=None, description=None, image=None, noindex=None, og_type=None):
    """
    Unified SEO inclusion tag:
    - Generates unique <title> <= 60 chars ending in ' | getNexiro'
    - Generates <meta name="description"> between 120-155 chars
    - Generates self-referencing canonical URL (clean without tracking parameters)
    - Generates reciprocal hreflang alternate links + x-default
    - Generates Open Graph & Twitter Card tags with accurate 1200x630 image dimensions
    - Emits robots meta (index/noindex)
    """
    request = context.get('request')
    lang = get_language() or 'en'
    site_url = getattr(settings, 'SITE_URL', 'https://getnexiro.com').rstrip('/')

    # 1. Resolve Object
    if obj is None:
        obj = (
            context.get('page') or
            context.get('post') or
            context.get('project') or
            context.get('service') or
            context.get('product') or
            context.get('author')
        )

    # 2. Determine Title
    raw_title = title or context.get('page_seo_title')
    if not raw_title and obj:
        if hasattr(obj, 'seo_title') and obj.seo_title:
            raw_title = obj.seo_title
        elif hasattr(obj, 'title') and obj.title:
            raw_title = obj.title
        elif hasattr(obj, 'h1') and obj.h1:
            raw_title = obj.h1

    if not raw_title:
        # Fallback by URL name if available
        resolver_match = getattr(request, 'resolver_match', None)
        url_name = getattr(resolver_match, 'url_name', '') if resolver_match else ''
        default_titles = {
            'home': {
                'en': 'Web & App Development Agency in Tangier',
                'fr': 'Agence Web à Tanger — Sites & Applications',
                'ar': 'وكالة تطوير مواقع وتطبيقات بطنجة',
            },
            'about': {
                'en': 'About Our Software Agency in Tangier',
                'fr': 'À Propos de Notre Agence Web à Tanger',
                'ar': 'من نحن — وكالة برمجيات في طنجة',
            },
            'services': {
                'en': 'Custom Software & Web Services',
                'fr': 'Services de Développement Web & Mobile',
                'ar': 'خدمات تطوير البرمجيات والويب',
            },
            'projects': {
                'en': 'Software & Web Development Portfolio',
                'fr': 'Nos Réalisations Web & Applications',
                'ar': 'معرض مشاريعنا وتطبيقاتنا',
            },
            'blog': {
                'en': 'Tech & Engineering Blog',
                'fr': 'Blog Tech & Ingénierie',
                'ar': 'مدونة التكنولوجيا والهندسة',
            },
            'contact': {
                'en': 'Contact Our Studio in Tangier, Morocco',
                'fr': 'Contactez Notre Agence Web à Tanger',
                'ar': 'تواصل معنا — استشارة تقنية بطنجة',
            },
            'packages': {
                'en': 'Transparent Development Packages',
                'fr': 'Packs de Développement Web Transparents',
                'ar': 'باقات تطوير شفافة للشركات',
            },
            'store': {
                'en': 'Developer Hardware, Tools & Merch Store',
                'fr': 'Boutique Matériel Développeur & Outils SaaS',
                'ar': 'متجر أدوات ومعدات المطورين',
            },
            'booking': {
                'en': 'Book a Free Engineering Discovery Call',
                'fr': 'Réserver un Appel Découverte Gratuit',
                'ar': 'احجز مكالمة استكشافية مجانية',
            },
            'quote_wizard': {
                'en': 'Interactive Project Cost & Scope Estimator',
                'fr': 'Estimateur Interactif de Devis & Projet',
                'ar': 'حاسبة تقدير تكلفة المشروع البرمجي',
            },
            'lead_magnet': {
                'en': 'Free Enterprise Website Launch Checklist',
                'fr': 'Checklist Gratuite Lancement Site Web',
                'ar': 'قائمة مراجعة مجانية لإطلاق موقعك',
            },
            'client_dashboard_demo': {
                'en': 'Live Client Portal & Project Tracking Demo',
                'fr': 'Démo Portail Client & Suivi de Projet',
                'ar': 'عرض مباشر لبوابة متابعة مشاريع العملاء',
            },
        }
        if url_name in default_titles:
            raw_title = default_titles[url_name].get(lang, default_titles[url_name]['en'])
        else:
            raw_title = 'Web & App Development Agency in Tangier'

    final_title = _format_seo_title(raw_title)

    # 3. Determine Description
    raw_desc = description or context.get('page_seo_description')
    fallback_text = None
    if not raw_desc and obj:
        if hasattr(obj, 'seo_description') and obj.seo_description:
            raw_desc = obj.seo_description
        elif hasattr(obj, 'meta_description') and obj.meta_description:
            raw_desc = obj.meta_description
        elif hasattr(obj, 'intro') and obj.intro:
            fallback_text = obj.intro
        elif hasattr(obj, 'excerpt') and obj.excerpt:
            fallback_text = obj.excerpt
        elif hasattr(obj, 'body') and obj.body:
            fallback_text = obj.body[:300]
        elif hasattr(obj, 'description') and obj.description:
            fallback_text = obj.description

    final_description = _format_seo_description(raw_desc, fallback_text=fallback_text, lang=lang)

    # 4. Canonical URL (Strip tracking & non-canonical parameters, auto-clean chained paths)
    from core.middleware import clean_language_path
    clean_path = clean_language_path(request.path) if request else f"/{lang}/"
    page_suffix = ''
    if request and 'page' in request.GET:
        page_val = request.GET.get('page')
        if page_val and page_val.isdigit() and int(page_val) > 1:
            if not any(k in request.GET for k in ('category', 'search', 'q', 'type', 'sort')):
                page_suffix = f"?page={page_val}"
                clean_path = f"{clean_path}{page_suffix}"

    # Always ensure canonical URL is RFC 3986 compliant (properly percent-encoded, never unescaped spaces)
    clean_path = urllib.parse.quote(clean_path, safe='/:?=&')
    canonical_url = f"{site_url}{clean_path}"

    # 5. Hreflang Reciprocal Links
    hreflang_alternates = []
    base_request_path = clean_language_path(request.path) if request else '/'
    for alt_lang in ['en', 'fr', 'ar']:
        alt_path = translate_url(base_request_path, alt_lang) or f"/{alt_lang}/"
        if page_suffix:
            alt_path = f"{alt_path}{page_suffix}"
        alt_path = urllib.parse.quote(alt_path, safe='/:?=&')
        hreflang_alternates.append({
            'lang': alt_lang,
            'url': f"{site_url}{alt_path}",
        })
    en_path = translate_url(base_request_path, 'en') or '/en/'
    if page_suffix:
        en_path = f"{en_path}{page_suffix}"
    en_path = urllib.parse.quote(en_path, safe='/:?=&')
    x_default_url = f"{site_url}{en_path}"

    # 6. Open Graph & Twitter Image (Accurate dimensions: 1200x630 for default OG, real dimensions or omitted for uploads)
    og_image_url = None
    og_image_width = None
    og_image_height = None

    if image:
        og_image_url = request.build_absolute_uri(image) if request else image
    elif obj:
        img_field = getattr(obj, 'og_image', None) or getattr(obj, 'image', None) or getattr(obj, 'featured_image', None)
        if img_field and hasattr(img_field, 'url'):
            og_image_url = request.build_absolute_uri(img_field.url) if request else img_field.url
            if hasattr(img_field, 'width') and hasattr(img_field, 'height'):
                try:
                    og_image_width = img_field.width
                    og_image_height = img_field.height
                except Exception:
                    pass
        elif getattr(obj, 'display_image_url', None):
            disp = obj.display_image_url
            og_image_url = request.build_absolute_uri(disp) if (request and str(disp).startswith('/')) else disp

    config = context.get('config')
    if not og_image_url and config and getattr(config, 'default_og_image', None):
        og_image_url = request.build_absolute_uri(config.default_og_image.url) if request else config.default_og_image.url
        if hasattr(config.default_og_image, 'width') and hasattr(config.default_og_image, 'height'):
            try:
                og_image_width = config.default_og_image.width
                og_image_height = config.default_og_image.height
            except Exception:
                pass

    if not og_image_url:
        og_image_url = f"{site_url}{static('images/og-image.png')}"
        og_image_width = 1200
        og_image_height = 630
    elif 'og-image.png' in str(og_image_url):
        og_image_width = 1200
        og_image_height = 630

    # Ensure logo.png is never declared with 1200x630 dimensions
    if 'logo.png' in str(og_image_url):
        og_image_width = None
        og_image_height = None

    # 7. Locales
    locale_map = {
        'en': 'en_US',
        'fr': 'fr_FR',
        'ar': 'ar_MA',
    }
    og_locale = locale_map.get(lang, 'en_US')
    og_alternate_locales = [v for k, v in locale_map.items() if k != lang]

    # 8. Type & Product Meta
    is_article = False
    is_product = False
    product_price = ''
    product_currency = context.get('currency') or 'USD'
    if og_type:
        resolved_og_type = og_type
        if og_type == 'product':
            is_product = True
    elif obj and obj.__class__.__name__ == 'BlogPost':
        resolved_og_type = 'article'
        is_article = True
    elif obj and obj.__class__.__name__ == 'StoreItem':
        resolved_og_type = 'product'
        is_product = True
    else:
        resolved_og_type = 'website'

    if is_product and obj:
        product_price = context.get('product_price_curr') or getattr(obj, 'price_usd', '')

    article_published_time = ''
    article_modified_time = ''
    article_author = ''
    if is_article and obj:
        pub = getattr(obj, 'published_at', None)
        if pub:
            article_published_time = pub.isoformat()
        upd = getattr(obj, 'updated_at', None)
        if upd:
            article_modified_time = upd.isoformat()
        author_obj = getattr(obj, 'author', None)
        if author_obj:
            article_author = author_obj.name
        else:
            article_author = getattr(obj, 'author_name', '') or 'getNexiro'

    # 8b. Rich Localized SEO Keywords & Author
    kw_parts = []
    explicit_kw = context.get('page_seo_keywords')
    if explicit_kw:
        kw_parts.append(str(explicit_kw))
    if obj:
        for attr in ('meta_keywords', 'tags', 'title', 'name'):
            val = getattr(obj, attr, None)
            if val:
                kw_parts.append(str(val))
                if attr in ('title', 'name'):
                    break
        if getattr(obj, 'meta_keywords', None):
            kw_parts.append(str(obj.meta_keywords))
        if getattr(obj, 'tags', None):
            kw_parts.append(str(obj.tags))
        if hasattr(obj, 'tech_list') and obj.tech_list:
            kw_parts.extend([str(t) for t in obj.tech_list[:6]])
        cat = getattr(obj, 'category', None)
        if cat:
            kw_parts.append(str(getattr(cat, 'name', cat)))
        if getattr(obj, 'city', None):
            kw_parts.append(f"{obj.city} software development")

    resolver_match = getattr(request, 'resolver_match', None)
    url_name = getattr(resolver_match, 'url_name', '') if resolver_match else ''
    route_keywords = {
        'home': {
            'en': 'getNexiro, web development agency Tangier, software engineering Morocco, custom SaaS development, mobile app studio Morocco, Django React experts, nearshore software Tangier, developer gear store Morocco',
            'fr': 'getNexiro, agence développement web Tanger, studio logiciel Maroc, création application mobile, SaaS sur mesure, ingénierie Django React, boutique développeurs Maroc',
            'ar': 'جيت نكسيرو, شركة تطوير مواقع طنجة, وكالة برمجيات المغرب, تصميم تطبيقات الجوال, تطوير منصات SaaS, متجر أدوات المطورين المغرب',
        },
        'about': {
            'en': 'about getNexiro, Tangier software engineering team, nearshore tech studio Morocco, custom digital systems studio',
            'fr': 'à propos getNexiro, équipe ingénierie logicielle Tanger, agence tech nearshore Maroc, studio développement web',
            'ar': 'عن getNexiro, فريق هندسة البرمجيات طنجة, وكالة برمجة المغرب, استوديو تطوير الأنظمة الرقمية',
        },
        'services': {
            'en': 'custom web development Morocco, iOS Android mobile apps Tangier, UI UX design systems, API microservices, Cloud DevOps CI/CD engineering',
            'fr': 'développement web sur mesure Maroc, applications mobiles Tanger, design UI UX, microservices API, Cloud DevOps CI/CD',
            'ar': 'تطوير مواقع مخصصة المغرب, تطبيقات الجوال طنجة, تصميم واجهات UI UX, هندسة APIs, الحوسبة السحابية DevOps',
        },
        'projects': {
            'en': 'getNexiro portfolio, software case studies Morocco, FinTech dashboard, enterprise SaaS architecture, e-commerce engineering projects',
            'fr': 'portfolio getNexiro, études de cas web Maroc, plateforme FinTech, architecture SaaS, réalisations e-commerce',
            'ar': 'أعمال getNexiro, دراسات حالة برمجية المغرب, مشاريع تطبيقات الويب, منصات SaaS, متاجر إلكترونية احترافية',
        },
        'blog': {
            'en': 'software engineering blog, Django architecture tutorials, technical SEO Morocco, SaaS product engineering, AI developer tools',
            'fr': 'blog ingénierie logicielle, tutoriels architecture Django, SEO technique Maroc, développement SaaS, outils IA développeurs',
            'ar': 'مدونة هندسة البرمجيات, مقالات تطوير الويب والسيو, معمارية SaaS, أدوات الذكاء الاصطناعي للمطورين',
        },
        'packages': {
            'en': 'website development pricing Morocco, custom SaaS packages Tangier, enterprise app development cost, transparent software agency pricing',
            'fr': 'tarifs création site web Maroc, packs développement SaaS Tanger, devis application web entreprise',
            'ar': 'أسعار تصميم المواقع المغرب, باقات تطوير البرمجيات طنجة, تكلفة بناء تطبيق ومتجر إلكتروني',
        },
        'store': {
            'en': 'getNexiro Dev Store, mechanical keyboards Morocco, USB-C hub developer gear, ESP32 IoT dev kit, SaaS Django boilerplate, dropshipping Morocco Cash on Delivery PayPal',
            'fr': 'boutique développeurs getNexiro Maroc, clavier mécanique, hub USB-C, kit IoT ESP32, paiement à la livraison COD Maroc, PayPal international',
            'ar': 'متجر المطورين getNexiro المغرب, لوحات مفاتيح ميكانيكية, أدوات المطورين, الدفع عند الاستلام المغرب, بايبال دولي',
        },
        'store_product': {
            'en': 'developer hardware Morocco, cash on delivery dropshipping, PayPal checkout, getNexiro Dev Store',
            'fr': 'matériel développeur Maroc, paiement à la livraison, paiement PayPal, boutique getNexiro',
            'ar': 'أدوات ومعدات المطورين المغرب, الدفع عند الاستلام, بايبال, متجر getNexiro',
        },
        'contact': {
            'en': 'contact getNexiro Tangier, hire software developers Morocco, request web development quote Tangier Free Zone',
            'fr': 'contacter getNexiro Tanger, embaucher développeurs Maroc, devis projet web Tanger',
            'ar': 'تواصل مع getNexiro طنجة, طلب عرض سعر مشروع برمجي, شركة برمجة طنجة المغرب',
        },
        'quote_wizard': {
            'en': 'software project cost estimator, web app quote calculator Morocco, custom SaaS pricing wizard',
            'fr': 'estimateur coût projet logiciel, calculateur devis application web Maroc',
            'ar': 'حاسبة تكلفة المشروع البرمجي, طلب عرض سعر تطبيق أو موقع إلكتروني المغرب',
        },
        'booking': {
            'en': 'book technical discovery call, Tangier software architecture consultation, getNexiro meeting scheduler',
            'fr': 'réserver appel découverte technique, consultation architecture logicielle Tanger',
            'ar': 'حجز مكالمة استشارة تقنية مجانية, استشارة هندسة البرمجيات طنجة',
        },
    }
    base_kw_str = route_keywords.get(url_name, route_keywords['home']).get(lang, route_keywords['home']['en'])
    kw_parts.append(base_kw_str)
    # Deduplicate while preserving order
    seen_kw = set()
    final_kw_list = []
    for chunk in kw_parts:
        for item in str(chunk).split(','):
            clean_item = ' '.join(item.split()).strip()
            low = clean_item.lower()
            if clean_item and low not in seen_kw and len(final_kw_list) < 16:
                seen_kw.add(low)
                final_kw_list.append(clean_item)
    seo_keywords = ', '.join(final_kw_list)
    seo_author = article_author or 'getNexiro Engineering Team'

    # 9. Noindex
    is_noindex = False
    if noindex is not None:
        is_noindex = bool(noindex)
    elif context.get('noindex') is not None:
        is_noindex = bool(context.get('noindex'))
    elif obj and hasattr(obj, 'noindex'):
        is_noindex = bool(obj.noindex)

    seo_data = {
        'seo_title': final_title,
        'seo_description': final_description,
        'seo_keywords': seo_keywords,
        'seo_author': seo_author,
        'canonical_url': canonical_url,
        'hreflang_alternates': hreflang_alternates,
        'x_default_url': x_default_url,
        'og_type': resolved_og_type,
        'og_locale': og_locale,
        'og_alternate_locales': og_alternate_locales,
        'og_image_url': og_image_url,
        'og_image_width': og_image_width,
        'og_image_height': og_image_height,
        'noindex': is_noindex,
        'article_published_time': article_published_time,
        'article_modified_time': article_modified_time,
        'article_author': article_author,
        'product_price': product_price,
        'product_currency': product_currency,
    }

    rendered_html = render_to_string('core/includes/seo_meta.html', seo_data, request=request)
    return mark_safe(rendered_html)



@register.simple_tag
def store_item_price(item, currency='USD'):
    """Format a StoreItem selling price in MAD, USD, or EUR."""
    from core.payments import format_price
    amount = item.get_price_for_currency(currency)
    return format_price(amount, currency)


@register.simple_tag
def store_item_compare_price(item, currency='USD'):
    """Format optional compare-at price in MAD, USD, or EUR."""
    from core.payments import format_price
    curr = (currency or 'USD').upper()
    if curr == 'MAD':
        amt = item.compare_at_price_mad
    elif curr == 'EUR':
        amt = item.compare_at_price_eur
    else:
        amt = item.compare_at_price_usd
    if not amt:
        return ''
    return format_price(amt, curr)


@register.simple_tag
def format_currency(amount, currency='USD'):
    """Format a numeric amount in the selected store currency."""
    from core.payments import format_price
    return format_price(amount, currency)
