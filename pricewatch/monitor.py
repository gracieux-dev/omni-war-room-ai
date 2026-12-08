"""Vérification d'une cible : relevé, comparaison, enregistrement des changements."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pricewatch import billing, config, notify
from pricewatch.diff import Reading, compare
from pricewatch.extract import Offer, extract_offer, looks_blocked, visible_text
from pricewatch.fetch import configured_providers, fetch_direct, fetch_via
from pricewatch.llm import extract_with_llm, llm_available
from pricewatch.models import Account, Event, Snapshot, Target, utcnow
from pricewatch.platforms import platform_offer


def _usable(page) -> bool:
    return page.error is None and bool(page.html) and not looks_blocked(page.status, page.html)


def read_page(url: str) -> tuple[Offer, str, str | None]:
    """Renvoie (offre, source, erreur), en essayant les sources de la moins chère à la plus chère.

    1. API publique Shopify / WooCommerce   (gratuit, exact)
    2. Page HTML en direct                    (gratuit)
    3. API de scraping configurées, dans l'ordre (offres gratuites puis payantes)
    4. LLM sur la dernière page lisible       (seulement si aucun prix n'a été trouvé)
    """
    offer = platform_offer(url)
    if offer:
        return offer, "direct", None

    pages = [fetch_direct(url)]
    if _usable(pages[0]):
        offer = extract_offer(pages[0].html)
        if offer.found:
            return offer, "direct", None

    if not _usable(pages[0]):
        for provider in configured_providers():
            page = fetch_via(provider, url)
            pages.append(page)
            if _usable(page):
                offer = extract_offer(page.html)
                if offer.found:
                    return offer, provider.name, None
                break  # page obtenue mais sans prix : inutile de payer un autre fournisseur

    readable = next((p for p in reversed(pages) if _usable(p)), None)
    if readable and llm_available():
        offer = extract_with_llm(visible_text(readable.html))
        if offer.found:
            return offer, readable.via, None

    last = pages[-1]
    if readable:
        return Offer(), readable.via, "Prix introuvable sur la page"
    if last.error:
        return Offer(), last.via, last.error
    return Offer(), last.via, "Page bloquée par le site (anti-robot)"


def _reading(s: Snapshot | Offer) -> Reading:
    return Reading(s.price, s.currency, s.in_stock, s.promo)


def last_snapshot(session: Session, target_id: int) -> Snapshot | None:
    return session.scalars(
        select(Snapshot).where(Snapshot.target_id == target_id)
        .order_by(Snapshot.fetched_at.desc(), Snapshot.id.desc()).limit(1)
    ).first()


def check_target(session: Session, target: Target, reader=read_page) -> list[Event]:
    """Relève la page, enregistre le relevé et renvoie les événements créés."""
    offer, via, error = reader(target.url)
    target.last_checked_at = utcnow()
    if not offer.found:
        target.last_error = error
        return []
    target.last_error = None
    if not target.label and offer.title:
        target.label = offer.title[:200]

    prev = last_snapshot(session, target.id)
    snap = Snapshot(
        target_id=target.id, title=(offer.title or "")[:500] or None, price=offer.price,
        currency=offer.currency, in_stock=offer.in_stock, promo=offer.promo,
        method=offer.method, via=via,
    )
    session.add(snap)

    threshold = target.account.min_change_pct if target.account else config.DEFAULT_MIN_CHANGE_PCT
    events = []
    for ch in compare(_reading(prev) if prev else None, _reading(offer), threshold):
        ev = Event(target_id=target.id, kind=ch.kind, old_value=ch.old_value,
                   new_value=ch.new_value, pct_change=ch.pct_change, message=ch.message)
        session.add(ev)
        events.append(ev)
    session.flush()
    return events


def due_targets(session: Session, now: datetime | None = None, limit: int = 50) -> list[Target]:
    """Cibles actives dont le dernier relevé est plus ancien que l'intervalle de leur formule."""
    now = now or datetime.now(timezone.utc)
    rows = session.scalars(
        select(Target).join(Account).where(Target.active.is_(True))
        .order_by(Target.last_checked_at.asc().nulls_first())
    ).all()
    due = []
    for t in rows:
        interval = timedelta(minutes=config.plan_for(t.account.plan).interval_minutes)
        last = t.last_checked_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)  # SQLite renvoie des dates naïves
        if last is None or now - last >= interval:
            due.append(t)
        if len(due) >= limit:
            break
    return due


def enforce_plan_limit(session: Session, account: Account) -> None:
    """Après une rétrogradation, ne garde actives que les plus anciennes cibles autorisées."""
    limit = config.plan_for(account.plan).max_targets
    active = [t for t in sorted(account.targets, key=lambda t: t.id) if t.active]
    for t in active[limit:]:
        t.active = False


def sync_plan(session: Session, account: Account) -> bool:
    """Met à jour la formule depuis Stripe. Renvoie True si elle a changé."""
    plan = billing.fetch_plan(account.email)
    account.plan_synced_at = utcnow()
    if plan is None or plan == account.plan:
        return False
    account.plan = plan
    enforce_plan_limit(session, account)
    return True


def notify_pending(session: Session) -> int:
    """Envoie, par compte, un seul message regroupant les événements non notifiés."""
    pending = session.scalars(
        select(Event).where(Event.notified.is_(False)).order_by(Event.created_at)
    ).all()
    by_account: dict[int, list[Event]] = {}
    for ev in pending:
        by_account.setdefault(ev.target.account_id, []).append(ev)

    sent = 0
    for events in by_account.values():
        account = events[0].target.account
        items = [(e.target.label or e.target.url, e.target.url, e.message) for e in events]
        subject, body = notify.build_digest(items)
        delivered = False
        try:
            if account.slack_webhook:
                notify.send_slack(account.slack_webhook, f"*{subject}*\n\n{body}")
                delivered = True
        except Exception as e:  # une erreur Slack ne doit pas bloquer l'e-mail
            print(f"[notify] Slack {account.email}: {e}")
        try:
            if notify.email_configured():
                notify.send_email(account.alert_email or account.email, subject, body)
                delivered = True
        except Exception as e:
            print(f"[notify] e-mail {account.email}: {e}")
        if delivered or not (account.slack_webhook or notify.email_configured()):
            # Sans canal configuré, l'événement reste visible dans l'interface.
            for e in events:
                e.notified = True
            sent += len(events)
    return sent


def accounts_to_resync(session: Session, max_age: timedelta = timedelta(hours=6)) -> list[Account]:
    if not billing.stripe_configured():
        return []
    cutoff = datetime.now(timezone.utc) - max_age
    return session.scalars(
        select(Account).where(Account.plan != "free").where(
            or_(Account.plan_synced_at.is_(None), Account.plan_synced_at < cutoff)
        )
    ).all()
