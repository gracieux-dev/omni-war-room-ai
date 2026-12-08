from decimal import Decimal as D

from pricewatch.diff import Reading, compare, format_price


def r(price=None, stock=None, promo=None, cur="EUR"):
    return Reading(D(price) if price else None, cur, stock, promo)


def kinds(changes):
    return [c.kind for c in changes]


def test_first_reading_is_baseline():
    assert compare(None, r("10")) == []


def test_price_drop_message():
    [c] = compare(r("49.00"), r("39.00"))
    assert c.kind == "price_drop"
    assert c.pct_change == -20.41
    assert c.message == "Baisse de prix : 49,00 € → 39,00 € (-20,4 %)"


def test_price_increase():
    assert kinds(compare(r("10"), r("12"))) == ["price_increase"]


def test_small_change_ignored():
    assert compare(r("100"), r("100.50"), min_change_pct=1.0) == []
    assert kinds(compare(r("100"), r("100.50"), min_change_pct=0)) == ["price_increase"]


def test_currency_change_is_not_a_price_change():
    assert compare(r("100", cur="EUR"), r("80", cur="USD")) == []


def test_unknown_field_does_not_alert():
    assert compare(r("10", stock=True), r("10", stock=None)) == []
    assert compare(r("10"), Reading(None, "EUR", None, None)) == []


def test_stock_transitions():
    assert kinds(compare(r("10", stock=True), r("10", stock=False))) == ["out_of_stock"]
    assert kinds(compare(r("10", stock=False), r("10", stock=True))) == ["back_in_stock"]


def test_promo_transitions():
    assert kinds(compare(r("10"), r("10", promo="-20%"))) == ["promo_started"]
    assert kinds(compare(r("10", promo="-20%"), r("10"))) == ["promo_ended"]


def test_format_price_thousands():
    assert format_price(D("1299.99"), "EUR") == "1 299,99 €"
