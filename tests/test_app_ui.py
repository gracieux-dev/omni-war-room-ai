"""Rendu de l'interface Streamlit en mode développement, sur une base temporaire."""
from decimal import Decimal

import pytest
from streamlit.testing.v1 import AppTest

APP = "pricewatch/app.py"


def html_of(at) -> str:
    """Contenu concaténé des blocs st.html de la page."""
    return "\n".join(e.proto.body for e in at.get("html"))


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    db_url = f"sqlite:///{(tmp_path / 'pw.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("PRICEWATCH_DEV_EMAIL", "test@boutique.fr")
    for key in ("STRIPE_SECRET_KEY", "BRIGHT_DATA_API_KEY", "GROQ_API_KEY", "MAIL_SENDER"):
        monkeypatch.setenv(key, "")
    # Les modules lisent DATABASE_URL à l'import : on repart de modules neufs.
    import sys
    for name in [m for m in sys.modules if m.startswith("pricewatch")]:
        monkeypatch.delitem(sys.modules, name)
    return db_url


def test_empty_dashboard_renders(app_env):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Vos concurrents", "Alertes", "Compte et abonnement"]
    assert "Commencez par un concurrent." in html_of(at)


def test_dashboard_with_history_and_events(app_env):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from pricewatch.models import Account, Base, Event, Snapshot, Target

    engine = create_engine(app_env)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        acc = Account(email="test@boutique.fr", plan="starter", min_change_pct=1.0)
        s.add(acc)
        s.flush()
        t = Target(account_id=acc.id, url="https://shop.fr/p/sac", label="Sac [promo](http://x)")
        s.add(t)
        s.flush()
        s.add_all([
            Snapshot(target_id=t.id, price=Decimal("49"), currency="EUR", in_stock=True, method="jsonld", via="direct"),
            Snapshot(target_id=t.id, price=Decimal("39"), currency="EUR", in_stock=True, method="jsonld", via="direct"),
            Event(target_id=t.id, kind="price_drop", message="Baisse de prix : 49,00 € → 39,00 € (-20,4 %)"),
        ])
        s.commit()

    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    page = html_of(at)
    assert 'aria-label="39,00 €"' in page                  # étiquette de prix
    assert '<span class="pl-was">49,00 €</span>' in page   # ancien prix barré
    assert "-20,4 %" in page
    assert "1 changement chez vos concurrents depuis hier." in page
    assert "Baisse de prix : 49,00 € → 39,00 €" in page
    # Texte venu du site affiché tel quel, sans balise interprétée.
    assert "Sac [promo](http://x)" in page


def test_scraped_html_is_escaped(app_env):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from pricewatch.models import Account, Base, Snapshot, Target

    engine = create_engine(app_env)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        acc = Account(email="test@boutique.fr", plan="free", min_change_pct=1.0)
        s.add(acc)
        s.flush()
        t = Target(account_id=acc.id, url="https://shop.fr/p", label='<img src=x onerror="alert(1)">')
        s.add(t)
        s.flush()
        s.add(Snapshot(target_id=t.id, price=Decimal("10"), currency="EUR",
                       promo="<b>-50%</b>", method="jsonld", via="direct"))
        s.commit()
    page = html_of(AppTest.from_file(APP, default_timeout=30).run())
    assert "<img src=x" not in page and "&lt;img src=x" in page
    assert "<b>-50%</b>" not in page


def test_settings_reject_bad_slack_webhook(app_env):
    at = AppTest.from_file(APP, default_timeout=30).run()
    [slack] = [w for w in at.text_input if w.label.startswith("Webhook Slack")]
    slack.input("https://evil.example.com/hook")
    [save] = [b for b in at.button if b.label == "Enregistrer"]
    save.click()
    at.run()
    errors = [e.value for e in at.error]
    assert any("hooks.slack.com" in e for e in errors)
