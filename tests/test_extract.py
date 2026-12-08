from decimal import Decimal

import pytest

from pricewatch.extract import extract_offer, looks_blocked, parse_availability, parse_price


@pytest.mark.parametrize("raw, expected", [
    ("29.90", "29.90"),
    ("29,90 €", "29.90"),
    ("1 299,99 €", "1299.99"),
    ("1 299,99 €", "1299.99"),
    ("1,299.99", "1299.99"),
    ("1.299,99", "1299.99"),
    ("$1,299", "1299.00"),
    (49, "49.00"),
    (19.9, "19.90"),
    ("1.234.567,89", "1234567.89"),
])
def test_parse_price(raw, expected):
    assert parse_price(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [None, "", "gratuit", True, -5])
def test_parse_price_invalid(raw):
    assert parse_price(raw) is None


def test_availability():
    assert parse_availability("https://schema.org/InStock") is True
    assert parse_availability("http://schema.org/OutOfStock") is False
    assert parse_availability("SoldOut") is False
    assert parse_availability("PreOrder") is True
    assert parse_availability(None) is None


SHOPIFY_LIKE = """
<html><head><title>Sac en cuir – Boutique</title>
<script type="application/ld+json">
{"@context":"http://schema.org/","@type":"Product","name":"Sac en cuir",
 "offers":[
   {"@type":"Offer","price":"89.00","priceCurrency":"EUR","availability":"http://schema.org/OutOfStock"},
   {"@type":"Offer","price":"79.00","priceCurrency":"EUR","availability":"http://schema.org/InStock"}
 ]}
</script></head><body><h1>Sac en cuir</h1></body></html>
"""


def test_jsonld_prefers_in_stock_offer():
    o = extract_offer(SHOPIFY_LIKE)
    assert o.method == "jsonld"
    assert o.title == "Sac en cuir"
    assert o.price == Decimal("79.00")
    assert o.currency == "EUR"
    assert o.in_stock is True


GRAPH = """
<script type="application/ld+json">
{"@context":"https://schema.org","@graph":[
  {"@type":"WebPage","name":"Page"},
  {"@type":["Product"],"name":"Casque",
   "offers":{"@type":"AggregateOffer","lowPrice":149.5,"priceCurrency":"EUR",
             "availability":"https://schema.org/InStock"}}
]}
</script>
"""


def test_jsonld_graph_and_aggregate_offer():
    o = extract_offer(GRAPH)
    assert (o.title, o.price, o.in_stock) == ("Casque", Decimal("149.50"), True)


LIST_PRICE = """
<script type="application/ld+json">
{"@type":"Product","name":"Montre","offers":{"@type":"Offer","price":"120",
 "priceCurrency":"EUR","priceSpecification":[
   {"@type":"UnitPriceSpecification","price":"120","priceCurrency":"EUR"},
   {"@type":"UnitPriceSpecification","priceType":"https://schema.org/ListPrice","price":"150"}]}}
</script>
"""


def test_jsonld_list_price_is_a_promo():
    o = extract_offer(LIST_PRICE)
    assert o.price == Decimal("120.00")
    assert o.promo and "150" in o.promo


META = """
<html><head>
<meta property="og:title" content="Lampe design">
<meta property="product:price:amount" content="45,00">
<meta property="product:price:currency" content="eur">
<meta property="product:availability" content="out of stock">
</head><body>Lampe</body></html>
"""


def test_meta_fallback():
    o = extract_offer(META)
    assert o.method == "meta"
    assert (o.title, o.price, o.currency, o.in_stock) == ("Lampe design", Decimal("45.00"), "EUR", False)


def test_promo_detected_in_text():
    html = META.replace("<body>Lampe</body>", "<body>Lampe - SOLDES -30% sur toute la collection</body>")
    assert "-30%" in (extract_offer(html).promo or "")


def test_broken_jsonld_falls_back_to_meta():
    html = '<script type="application/ld+json">{not json</script>' + META
    assert extract_offer(html).method == "meta"


def test_nothing_found():
    o = extract_offer("<html><title>Accueil</title><body>Bienvenue</body></html>")
    assert not o.found and o.title == "Accueil"


def test_blocked_detection():
    assert looks_blocked(403, "")
    assert looks_blocked(200, "<html>Please complete the CAPTCHA</html>")
    assert not looks_blocked(200, "<html>Produit</html>")


CLASS_PRICE = """
<html><head><title>Livre</title></head><body>
<div class="product">
  <span class="price-old">£60.00</span>
  <p class="price_color">£51.77</p>
  <p class="availability">In stock</p>
</div></body></html>
"""


def test_price_class_fallback_skips_old_price():
    o = extract_offer(CLASS_PRICE)
    assert o.method == "html"
    assert (o.price, o.currency) == (Decimal("51.77"), "GBP")


def test_price_class_nested_tags():
    html = '<div class="product-price"><span>À partir de</span> <b>1 249,00 €</b></div>'
    assert extract_offer(html).price == Decimal("1249.00")


def test_price_class_needs_a_currency():
    # Un nombre sans devise (quantité, note...) n'est pas pris pour un prix.
    assert not extract_offer('<span class="price-filter">12</span>').found
