from pricewatch.textutil import md_escape


def test_markdown_escape_neutralises_links():
    assert md_escape("[clic](http://x)") == r"\[clic\]\(http://x\)"
    assert md_escape("**gras** 1.5") == r"\*\*gras\*\* 1\.5"


def test_alert_times_use_local_timezone():
    from datetime import datetime, timezone

    from pricewatch import ui

    html = ui.event_row("price_drop", "Sac", "Baisse", datetime(2026, 12, 8, 13, 54, tzinfo=timezone.utc))
    assert ">14:54</time>" in html  # Europe/Paris, UTC+1 en hiver


def test_price_label_formats():
    from decimal import Decimal

    from pricewatch import ui

    assert 'aria-label="1 249,00 €"' in ui.price_html(Decimal("1249"), "EUR")
    usd = ui.price_html(Decimal("39"), "USD")
    assert usd.index('class="cur"') < usd.index('class="int"')  # $ avant le montant
