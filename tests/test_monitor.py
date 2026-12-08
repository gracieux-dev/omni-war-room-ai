"""Parcours complet sur une base SQLite en mémoire, sans réseau."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pricewatch import monitor
from pricewatch.extract import Offer
from pricewatch.fetch import check_public_url
from pricewatch.models import Account, Base, Event, Snapshot, Target


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    yield s
    s.close()


def reader(*offers):
    it = iter(offers)
    return lambda url: (next(it), "direct", None)


def make_target(session, plan="free", n=1):
    acc = Account(email=f"{plan}@x.fr", plan=plan, min_change_pct=1.0)
    session.add(acc)
    session.flush()
    targets = [Target(account_id=acc.id, url=f"https://shop.fr/p{i}") for i in range(n)]
    session.add_all(targets)
    session.flush()
    return acc, targets


def test_check_records_snapshot_and_detects_drop(session):
    _, [t] = make_target(session)
    read = reader(
        Offer(title="Sac", price=Decimal("50"), currency="EUR", in_stock=True, method="jsonld"),
        Offer(title="Sac", price=Decimal("40"), currency="EUR", in_stock=False, method="jsonld"),
    )
    assert monitor.check_target(session, t, read) == []
    assert t.label == "Sac"
    events = monitor.check_target(session, t, read)
    assert sorted(e.kind for e in events) == ["out_of_stock", "price_drop"]
    assert session.query(Snapshot).count() == 2


def test_failed_read_keeps_error_and_no_snapshot(session):
    _, [t] = make_target(session)
    monitor.check_target(session, t, lambda url: (Offer(), "direct", "Prix introuvable"))
    assert t.last_error == "Prix introuvable"
    assert session.query(Snapshot).count() == 0


def test_due_targets_follow_plan_interval(session):
    _, [fresh, old] = make_target(session, plan="starter", n=2)  # 6 h
    now = datetime.now(timezone.utc)
    fresh.last_checked_at = now - timedelta(hours=1)
    old.last_checked_at = now - timedelta(hours=7)
    session.flush()
    assert [t.id for t in monitor.due_targets(session, now)] == [old.id]


def test_paused_targets_are_not_due(session):
    _, [t] = make_target(session)
    t.active = False
    session.flush()
    assert monitor.due_targets(session) == []


def test_downgrade_pauses_extra_targets(session):
    acc, targets = make_target(session, plan="starter", n=5)
    acc.plan = "free"  # 3 produits max
    monitor.enforce_plan_limit(session, acc)
    assert [t.active for t in targets] == [True, True, True, False, False]


def test_notify_marks_events_without_channels(session, monkeypatch):
    monkeypatch.delenv("MAIL_SENDER", raising=False)
    _, [t] = make_target(session)
    session.add(Event(target_id=t.id, kind="price_drop", message="Baisse"))
    session.flush()
    assert monitor.notify_pending(session) == 1
    assert session.query(Event).filter_by(notified=False).count() == 0


def test_notify_slack_digest(session, monkeypatch):
    monkeypatch.delenv("MAIL_SENDER", raising=False)
    sent = []
    monkeypatch.setattr(monitor.notify, "send_slack", lambda url, text: sent.append(text))
    acc, [t] = make_target(session)
    acc.slack_webhook = "https://hooks.slack.com/services/T/B/X"
    session.add_all([Event(target_id=t.id, kind="price_drop", message="Baisse"),
                     Event(target_id=t.id, kind="out_of_stock", message="Rupture")])
    session.flush()
    assert monitor.notify_pending(session) == 2
    assert len(sent) == 1 and "2 changements" in sent[0]


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/admin", "http://localhost:8501", "http://169.254.169.254/latest/meta-data",
    "http://10.0.0.5/", "file:///etc/passwd", "ftp://example.com",
])
def test_internal_urls_refused(url):
    assert check_public_url(url) is not None
