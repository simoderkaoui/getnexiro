"""
Core app URL configuration.

Maps all main pages: Home, About, Services, Projects, Blog, Contact, Legal, Quote, Booking, Packages.
URL path segments are translated for SEO (e.g. /fr/services/ vs /ar/خدمات/).
"""

from django.urls import path, include
from django.views.generic import RedirectView
from . import views
from . import store_views

app_name = 'core'

# Canonical ASCII URL patterns across all languages (en, fr, ar)
# Prevents Apache / Passenger WSGI non-ASCII path mangling
# All legacy localized aliases (e.g. /ar/من-نحن/, /ar/خدمات/, /fr/a-propos/)
# 301 permanently redirect to these canonical routes via UrlNormalizationMiddleware.
urlpatterns = [
    path('', views.home, name='home'),
    path('about/', views.about, name='about'),
    path('city/', RedirectView.as_view(pattern_name='core:services', permanent=True)),
    path('services/', include([
        path('', views.services, name='services'),
        path('city/', RedirectView.as_view(pattern_name='core:services', permanent=True)),
        path('<slug:slug>/', views.service_detail, name='service_detail'),
        path('<slug:service_slug>/<slug:city_slug>/', views.city_service_page, name='city_service_page'),
    ])),
    path('projects/', include([
        path('', views.projects, name='projects'),
        path('<slug:slug>/', views.project_detail, name='project_detail'),
    ])),
    path('blog/', include([
        path('', views.blog, name='blog'),
        path('feed/', views.blog_rss_feed, name='blog_rss_feed'),
        path('author/<slug:slug>/', views.author_detail, name='author_detail'),
        path('category/', RedirectView.as_view(pattern_name='core:blog', permanent=True)),
        path('category/<slug:slug>/', views.blog_category_archive, name='blog_category_archive'),
        path('tag/', RedirectView.as_view(pattern_name='core:blog', permanent=True)),
        path('tag/<path:tag>/', views.blog_tag_archive, name='blog_tag_archive'),
        path('<slug:slug>/', views.blog_detail, name='blog_detail'),
    ])),
    path('contact/', views.contact, name='contact'),

    # Legal pages
    path('privacy-policy/', views.legal_page, {'slug': 'privacy-policy'}, name='privacy_policy'),
    path('terms-of-service/', views.legal_page, {'slug': 'terms-of-service'}, name='terms_of_service'),

    # Lead Generation, Booking & Interactive Features
    path('quote/', views.quote_wizard, name='quote_wizard'),
    path('quote/success/', views.quote_success, name='quote_success'),
    path('packages/', views.packages, name='packages'),
    path('booking/', views.booking, name='booking'),
    path('checklist/', views.lead_magnet, name='lead_magnet'),
    path('store/', include([
        path('', store_views.store_catalog, name='store'),
        path('currency/', store_views.store_set_currency, name='store_currency'),
        path('cart/', store_views.store_cart, name='store_cart'),
        path('cart/add/', store_views.store_cart_add, name='store_cart_add'),
        path('cart/update/', store_views.store_cart_update, name='store_cart_update'),
        path('checkout/', store_views.store_checkout, name='store_checkout'),
        path('track/', store_views.store_order_track, name='store_track'),
        path('order/<str:order_number>/', store_views.store_order_detail, name='store_order_detail'),
        path('payment/card/start/<str:order_number>/', store_views.store_card_start, name='store_card_start'),
        path('payment/card/sandbox/<str:order_number>/', store_views.store_card_sandbox_complete, name='store_card_sandbox'),
        path('payment/card/return/', store_views.store_card_return, name='store_card_return'),
        path('payment/card/cancel/', store_views.store_card_cancel, name='store_card_cancel'),
        path('payment/card/webhook/', store_views.store_card_webhook, name='store_card_webhook'),
        path('payment/paypal/start/<str:order_number>/', store_views.store_paypal_start, name='store_paypal_start'),
        path('payment/paypal/sandbox/<str:order_number>/', store_views.store_paypal_sandbox_complete, name='store_paypal_sandbox'),
        path('payment/paypal/return/', store_views.store_paypal_return, name='store_paypal_return'),
        path('payment/paypal/cancel/', store_views.store_paypal_cancel, name='store_paypal_cancel'),
        path('product/<slug:slug>/', store_views.store_product_detail, name='store_product'),
    ])),
    path('unsubscribe/', views.unsubscribe, name='unsubscribe'),
    path('confirm/<str:token>/', views.confirm_subscription, name='confirm_subscription'),

    # Features: Search API, Newsletter & Client Dashboard Demo
    path('search/', views.search_api, name='search_api'),
    path('newsletter/subscribe/', views.newsletter_subscribe, name='newsletter_subscribe'),
    path('client-dashboard-demo/', views.client_dashboard_demo, name='client_dashboard_demo'),
]
