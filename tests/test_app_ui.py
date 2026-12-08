"""Rendu de l'interface Streamlit en mode développement, sur une base temporaire."""
from decimal import Decimal

import pytest
from streamlit.testing.v1 import AppTest

APP = "pricewatch/app.py"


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
    assert [t.label for t in at.tabs] == ["Produits suivis", "Alertes", "Réglages & abonnement"]
    assert any("Aucun produit suivi" in i.value for i in at.info)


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
    table = at.dataframe[0].value
    assert table.iloc[0]["Prix"] == "39,00 €"
    assert table.iloc[0]["Variation"] == "-20,4 %"
    alerts = " ".join(m.value for m in at.markdown)
    assert "Baisse de prix" in alerts
    assert "\\[promo\\]" in alerts  # le texte venu du site est échappé


def test_settings_reject_bad_slack_webhook(app_env):
    at = AppTest.from_file(APP, default_timeout=30).run()
    [slack] = [w for w in at.text_input if w.label.startswith("Webhook Slack")]
    slack.input("https://evil.example.com/hook")
    [save] = [b for b in at.button if b.label == "Enregistrer"]
    save.click()
    at.run()
    errors = [e.value for e in at.error]
    assert any("hooks.slack.com" in e for e in errors)
