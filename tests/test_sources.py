"""Chaîne de sources : plateformes, direct, fournisseurs de scraping (réseau simulé)."""
import json
from decimal import Decimal

import httpx
import pytest

from pricewatch import fetch, monitor, platforms
from pricewatch.fetch import Page

PRODUCT_HTML = """<script type="application/ld+json">
{"@type":"Product","name":"Sac","offers":{"price":"59.00","priceCurrency":"EUR"}}</script>"""


def fake_direct(routes):
    """routes : {fragment d'URL: (status, texte)} ; renvoie 404 sinon."""
    def _fetch(url, accept_json=False, **_):
        for frag, (status, text) in routes.items():
            if frag in url:
                body = text if isinstance(text, str) else json.dumps(text)
                return Page(url, status, body, "direct")
        return Page(url, 404, "not found", "direct")
    return _fetch


def test_shopify_variant_price_and_compare_at(monkeypatch):
    product = {"title": "Sac en cuir", "variants": [
        {"id": 1, "price": 8900, "compare_at_price": None, "available": False},
        {"id": 2, "price": 7900, "compare_at_price": 9900, "available": True},
    ]}
    detail = {"product": {"variants": [
        {"id": 1, "price": "89.00", "compare_at_price": "", "price_currency": "EUR"},
        {"id": 2, "price": "79.00", "compare_at_price": "99.00", "price_currency": "EUR"},
    ]}}
    monkeypatch.setattr(platforms, "fetch_direct", fake_direct({
        "/products/sac.json": (200, detail), "/products/sac.js": (200, product),
    }))
    o = platforms.shopify_offer("https://shop.fr/products/sac")
    assert (o.price, o.currency, o.in_stock, o.method) == (Decimal("79.00"), "EUR", True, "shopify")
    assert o.promo == "-20 % (au lieu de 99,00 €)"
    # Une variante précise dans l'URL est respectée.
    o = platforms.shopify_offer("https://shop.fr/products/sac?variant=1")
    assert (o.price, o.in_stock) == (Decimal("89.00"), False)


def test_woocommerce_store_api(monkeypatch):
    data = [{"name": "Lampe", "is_in_stock": True, "prices": {
        "price": "4500", "regular_price": "6000", "currency_code": "EUR", "currency_minor_unit": 2}}]
    monkeypatch.setattr(platforms, "fetch_direct", fake_direct({"wc/store/v1/products?slug=lampe": (200, data)}))
    o = platforms.woocommerce_offer("https://deco.fr/produit/lampe/")
    assert (o.price, o.currency, o.method) == (Decimal("45.00"), "EUR", "woocommerce")
    assert o.promo.startswith("-25 %")


def test_unknown_platform_returns_none(monkeypatch):
    monkeypatch.setattr(platforms, "fetch_direct", fake_direct({}))
    assert platforms.platform_offer("https://shop.fr/products/x") is None
    assert platforms.platform_offer("https://shop.fr/p/123") is None


def test_provider_order_and_keys(monkeypatch):
    for p in fetch.PROVIDERS.values():
        monkeypatch.delenv(p.key_env, raising=False)
    monkeypatch.setenv("ZENROWS_API_KEY", "z")
    monkeypatch.setenv("SCRAPINGANT_API_KEY", "a")
    monkeypatch.delenv("SCRAPER_ORDER", raising=False)
    assert [p.name for p in fetch.configured_providers()] == ["scrapingant", "zenrows"]
    monkeypatch.setenv("SCRAPER_ORDER", "zenrows, scrapingant, inconnu")
    assert [p.name for p in fetch.configured_providers()] == ["zenrows", "scrapingant"]


def _no_platform(monkeypatch):
    monkeypatch.setattr(monitor, "platform_offer", lambda url: None)
    monkeypatch.setattr(monitor, "llm_available", lambda: False)


def test_blocked_page_falls_through_to_next_provider(monkeypatch):
    _no_platform(monkeypatch)
    monkeypatch.setattr(monitor, "fetch_direct", lambda url: Page(url, 403, "", "direct"))
    monkeypatch.setattr(monitor, "configured_providers", lambda: [
        fetch.Provider("a", "A", lambda u, k, t: httpx.Response(429)),
        fetch.Provider("b", "B", lambda u, k, t: httpx.Response(200, text=PRODUCT_HTML)),
    ])
    monkeypatch.setenv("A", "1")
    monkeypatch.setenv("B", "1")
    offer, via, err = monitor.read_page("https://shop.fr/p")
    assert (offer.price, via, err) == (Decimal("59.00"), "b", None)


def test_direct_success_never_calls_providers(monkeypatch):
    _no_platform(monkeypatch)
    monkeypatch.setattr(monitor, "fetch_direct", lambda url: Page(url, 200, PRODUCT_HTML, "direct"))
    monkeypatch.setattr(monitor, "configured_providers", lambda: pytest.fail("fournisseur appelé"))
    offer, via, _ = monitor.read_page("https://shop.fr/p")
    assert via == "direct" and offer.found


def test_all_sources_blocked_reports_last_error(monkeypatch):
    _no_platform(monkeypatch)
    monkeypatch.setattr(monitor, "fetch_direct", lambda url: Page(url, 403, "", "direct"))
    monkeypatch.setattr(monitor, "configured_providers", lambda: [
        fetch.Provider("a", "A", lambda u, k, t: httpx.Response(402)),
    ])
    monkeypatch.setenv("A", "1")
    _, via, err = monitor.read_page("https://shop.fr/p")
    assert via == "a" and "quota" in err


def test_shopify_without_json_keeps_js_price(monkeypatch):
    product = {"title": "Sac", "variants": [{"id": 1, "price": 5000, "available": True}]}
    monkeypatch.setattr(platforms, "fetch_direct", fake_direct({"/products/sac.js": (200, product)}))
    o = platforms.shopify_offer("https://shop.fr/products/sac")
    assert (o.price, o.currency) == (Decimal("50.00"), None)
