"""Lecture directe des API publiques des plateformes e-commerce.

Shopify et WooCommerce exposent les données produit en JSON, sans clé. C'est
gratuit, exact (prix, stock, prix barré) et rarement bloqué : on l'essaie en premier.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from urllib.parse import urlsplit

from pricewatch.diff import format_price
from pricewatch.extract import Offer, parse_price
from pricewatch.fetch import fetch_direct

_SHOPIFY_PATH = re.compile(r"/products/([^/?#]+)")
_WOO_PATH = re.compile(r"/(?:product|produit)/([^/?#]+)")


def _json(url: str):
    page = fetch_direct(url, accept_json=True)
    if page.error or page.status != 200:
        return None
    try:
        return json.loads(page.html)
    except (json.JSONDecodeError, ValueError):
        return None


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def _variant_id(url: str) -> str | None:
    m = re.search(r"[?&]variant=(\d+)", url)
    return m.group(1) if m else None


def _promo(price: Decimal, list_price: Decimal | None, currency: str | None) -> str | None:
    if list_price and list_price > price:
        pct = round((1 - price / list_price) * 100)
        return f"-{pct} % (au lieu de {format_price(list_price, currency)})"
    return None


def shopify_offer(url: str) -> Offer | None:
    m = _SHOPIFY_PATH.search(urlsplit(url).path)
    if not m:
        return None
    origin = _origin(url)
    data = _json(f"{origin}/products/{m.group(1)}.js")
    if not isinstance(data, dict) or "variants" not in data:
        return None
    variants = data["variants"] or []
    wanted = _variant_id(url)
    chosen = next((v for v in variants if str(v.get("id")) == wanted), None)
    if chosen is None:
        # Sans variante précisée : la moins chère des variantes disponibles.
        available = [v for v in variants if v.get("available")] or variants
        chosen = min(available, key=lambda v: v.get("price") or 0, default=None)
    if not chosen or chosen.get("price") is None:
        return None
    # Le .js donne le stock et des prix en centimes, mais pas la devise. Le .json
    # donne prix et devise ensemble (même marché) : on le préfère pour le prix.
    price = parse_price(Decimal(chosen["price"]) / 100)
    list_raw = chosen.get("compare_at_price")
    list_price = parse_price(Decimal(list_raw) / 100) if list_raw else None
    currency = None
    detail = _json(f"{origin}/products/{m.group(1)}.json")
    if isinstance(detail, dict):
        twin = next((v for v in detail.get("product", {}).get("variants", [])
                     if v.get("id") == chosen.get("id")), None)
        if twin and parse_price(twin.get("price")) is not None:
            price = parse_price(twin["price"])
            list_price = parse_price(twin.get("compare_at_price")) or None
            currency = twin.get("price_currency")
    return Offer(
        title=data.get("title"),
        price=price,
        currency=currency,
        in_stock=bool(chosen.get("available")),
        promo=_promo(price, list_price, currency),
        method="shopify",
    )


def woocommerce_offer(url: str) -> Offer | None:
    m = _WOO_PATH.search(urlsplit(url).path)
    if not m:
        return None
    data = _json(f"{_origin(url)}/wp-json/wc/store/v1/products?slug={m.group(1)}")
    if not isinstance(data, list) or not data:
        return None
    prod = data[0]
    prices = prod.get("prices") or {}
    minor = int(prices.get("currency_minor_unit", 2))
    scale = Decimal(10) ** minor

    def amount(key):
        raw = prices.get(key)
        return parse_price(Decimal(raw) / scale) if raw not in (None, "") else None

    price = amount("price")
    if price is None:
        return None
    currency = prices.get("currency_code")
    return Offer(
        title=prod.get("name"),
        price=price,
        currency=currency,
        in_stock=prod.get("is_in_stock"),
        promo=_promo(price, amount("regular_price"), currency),
        method="woocommerce",
    )


def platform_offer(url: str) -> Offer | None:
    for reader in (shopify_offer, woocommerce_offer):
        try:
            offer = reader(url)
        except (ValueError, TypeError, ArithmeticError):
            offer = None
        if offer and offer.found:
            return offer
    return None
