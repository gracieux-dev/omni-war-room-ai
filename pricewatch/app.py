"""Interface client PriceWatch.

Lancement (depuis la racine du dépôt) :
    cd pricewatch && streamlit run app.py
Le thème est dans pricewatch/.streamlit/config.toml, séparé de celui de la démo.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from sqlalchemy import select  # noqa: E402

from pricewatch import billing, config, ui  # noqa: E402
from pricewatch.config import PLANS, env, plan_for  # noqa: E402
from pricewatch.db import init_db, session_scope  # noqa: E402
from pricewatch.fetch import check_public_url  # noqa: E402
from pricewatch.models import Account, Event, Snapshot, Target  # noqa: E402
from pricewatch.monitor import check_target, sync_plan  # noqa: E402
from pricewatch.textutil import md_escape  # noqa: E402

st.set_page_config(page_title="PriceWatch, les prix de vos concurrents", page_icon="🏷️",
                   layout="wide", initial_sidebar_state="collapsed")
st.html(ui.CSS)


@st.cache_resource
def _setup(database_url: str) -> bool:
    init_db()
    return True


_setup(config.DATABASE_URL)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _rerun(s) -> None:
    """st.rerun() interrompt le script : on enregistre d'abord les changements."""
    s.commit()
    st.rerun()


# ── Connexion ─────────────────────────────────────────────────────────────────

def _auth_configured() -> bool:
    try:
        return "auth" in st.secrets
    except Exception:
        return False


def current_email() -> str:
    dev = env("PRICEWATCH_DEV_EMAIL")
    if dev:
        st.html(ui.dev_banner(dev))
        return dev.lower()
    if not _auth_configured():
        st.error("La connexion n'est pas configurée. Ajoutez une section [auth] aux secrets "
                 "Streamlit (voir le README), ou définissez PRICEWATCH_DEV_EMAIL en local.")
        st.stop()
    if not st.user.is_logged_in:
        landing()
        st.stop()
    return str(st.user.email).lower()


def landing() -> None:
    st.html('<div class="pw-bar"><div class="pw-brand">Price<b>Watch</b></div></div>')
    left, right = st.columns([1.15, 1], gap="large", vertical_alignment="center")
    with left:
        st.html(ui.hero_text())
        st.button("Se connecter avec Google", type="primary", on_click=st.login)
    with right:
        st.html(ui.specimen())
    st.html('<h2 style="font-size:2rem;margin:3.5rem 0 0">Comment ça marche</h2>')
    st.html(ui.steps())
    st.html('<h2 style="font-size:2rem;margin:0">Formules</h2>')
    st.html(ui.plans_table(list(PLANS.values())))
    st.caption("Sans engagement. Le paiement se fait par Stripe et se résilie à tout moment.")


# ── Compte ────────────────────────────────────────────────────────────────────

def load_account(s, email: str) -> Account:
    acc = s.scalars(select(Account).where(Account.email == email)).first()
    if acc is None:
        acc = Account(email=email, plan="free", min_change_pct=config.DEFAULT_MIN_CHANGE_PCT)
        s.add(acc)
        s.flush()
    stale = acc.plan_synced_at is None or (
        datetime.now(timezone.utc) - _aware(acc.plan_synced_at) > timedelta(minutes=10)
    )
    if billing.stripe_configured() and stale:
        sync_plan(s, acc)
    return acc


# ── Vos concurrents ───────────────────────────────────────────────────────────

def _last_two(s, target_id: int) -> tuple[Snapshot | None, Snapshot | None]:
    snaps = s.scalars(select(Snapshot).where(Snapshot.target_id == target_id)
                      .order_by(Snapshot.fetched_at.desc(), Snapshot.id.desc()).limit(2)).all()
    return (snaps[0] if snaps else None), (snaps[1] if len(snaps) > 1 else None)


def _history_chart(s, target: Target) -> None:
    history = s.scalars(select(Snapshot).where(Snapshot.target_id == target.id)
                        .order_by(Snapshot.fetched_at)).all()
    points = [(_aware(h.fetched_at), float(h.price)) for h in history if h.price is not None]
    if len(points) < 2:
        st.caption("La courbe des prix apparaîtra après le deuxième relevé.")
        return
    df = pd.DataFrame(points, columns=["date", "prix"])
    # Un prix reste valable jusqu'au relevé suivant : courbe en escalier.
    chart = alt.Chart(df).mark_line(interpolate="step-after", color="#16213A", strokeWidth=2.5).encode(
        x=alt.X("date:T", title=None, axis=alt.Axis(format="%d/%m", labelColor="#5B6478", grid=False)),
        y=alt.Y("prix:Q", title=None, scale=alt.Scale(zero=False),
                axis=alt.Axis(labelColor="#5B6478", gridColor="#D9DEE7", tickCount=4)),
        tooltip=[alt.Tooltip("date:T", title="Relevé", format="%d/%m %H:%M"),
                 alt.Tooltip("prix:Q", title="Prix", format=".2f")],
    ).properties(height=200).configure_view(strokeWidth=0).configure(font="Figtree")
    st.altair_chart(chart, use_container_width=True)


def _manage(s, t: Target, can_resume: bool) -> None:
    st.markdown(f"**{md_escape(t.label or ui.domain(t.url))}**")
    _history_chart(s, t)
    st.link_button("Ouvrir la page", t.url)
    new_name = st.text_input("Nom affiché", value=t.label or "", key=f"name{t.id}")
    c1, c2, c3 = st.columns(3)
    if c1.button("Renommer", key=f"ren{t.id}"):
        t.label = new_name.strip()[:200] or None
        _rerun(s)
    if t.active:
        if c2.button("Mettre en pause", key=f"pause{t.id}"):
            t.active = False
            _rerun(s)
    elif can_resume and c2.button("Reprendre", key=f"resume{t.id}"):
        t.active = True
        _rerun(s)
    if c3.button("Ne plus suivre", key=f"del{t.id}"):
        s.delete(t)
        _rerun(s)


def tab_competitors(s, acc: Account) -> None:
    plan = plan_for(acc.plan)
    targets = sorted(acc.targets, key=lambda t: t.id)
    active = [t for t in targets if t.active]

    since = datetime.now(timezone.utc) - timedelta(hours=24)
    recent = s.scalars(select(Event).join(Target).where(Target.account_id == acc.id)
                       .where(Event.created_at >= since)).all()
    counts: dict[str, int] = {}
    for e in recent:
        counts[e.kind] = counts.get(e.kind, 0) + 1
    title, sub = ui.summary_sentence(counts, len(targets))
    st.html(f'<p class="pw-summary">{ui.escape(title)}</p><p class="pw-sub">{ui.escape(sub)}</p>')

    with st.form("add", clear_on_submit=True, border=False):
        c1, c2 = st.columns([5, 1.3], vertical_alignment="bottom")
        url = c1.text_input("Page produit d'un concurrent",
                            placeholder="https://boutique-concurrente.fr/products/...")
        submitted = c2.form_submit_button("Suivre ce produit", type="primary", use_container_width=True)
    st.caption(f"{len(active)} sur {plan.max_targets} produits suivis avec la formule {plan.name}, "
               f"{plan.interval_label}.")
    if submitted:
        url = url.strip()
        problem = check_public_url(url) if url else "Collez l'adresse d'une page produit."
        if problem:
            st.error(problem)
        elif len(active) >= plan.max_targets:
            st.error(f"Vous suivez déjà {plan.max_targets} produits, le maximum de la formule "
                     f"{plan.name}. Changez de formule dans l'onglet Compte et abonnement.")
        elif any(t.url == url for t in targets):
            st.warning("Vous suivez déjà ce produit.")
        else:
            t = Target(account_id=acc.id, url=url)
            s.add(t)
            s.flush()
            s.refresh(t)
            with st.spinner("Premier relevé en cours"):
                check_target(s, t)
            _rerun(s)

    if not targets:
        return

    st.html('<div style="height:1rem"></div>')
    for t in targets:
        last, prev = _last_two(s, t.id)
        row = ui.product_row(
            name=t.label or (last.title if last and last.title else ui.domain(t.url)),
            url=t.url,
            price=last.price if last else None,
            currency=last.currency if last else None,
            prev_price=prev.price if prev else None,
            in_stock=last.in_stock if last else None,
            promo=last.promo if last else None,
            checked=t.last_checked_at,
            error=t.last_error,
            active=t.active,
        )
        c1, c2 = st.columns([9, 1.4], vertical_alignment="center")
        with c1:
            st.html(row)
        with c2:
            with st.popover("Gérer", use_container_width=True):
                _manage(s, t, can_resume=len(active) < plan.max_targets)
    st.html('<div class="pw-list-end"></div>')


# ── Alertes ───────────────────────────────────────────────────────────────────

def tab_alerts(s, acc: Account) -> None:
    events = s.scalars(
        select(Event).join(Target).where(Target.account_id == acc.id)
        .order_by(Event.created_at.desc()).limit(200)
    ).all()
    if not events:
        st.html('<p class="pw-sub" style="margin-top:1.5rem">Aucun changement pour l\'instant. '
                "Chaque baisse, hausse, rupture ou promo détectée s'affichera ici, "
                "et vous sera envoyée par e-mail ou sur Slack.</p>")
        return
    parts, current_day = [], None
    for e in events:
        when = ui.local(e.created_at)
        if when.date() != current_day:
            current_day = when.date()
            parts.append(ui.day_heading(when))
        product = e.target.label or ui.domain(e.target.url)
        parts.append(ui.event_row(e.kind, product, e.message, when))
    st.html("".join(parts))


# ── Compte et abonnement ──────────────────────────────────────────────────────

def tab_account(s, acc: Account) -> None:
    left, right = st.columns([1, 1.2], gap="large")
    with left:
        st.html('<h3 style="font-size:1.6rem;margin:.5rem 0 0">Où envoyer les alertes</h3>')
        with st.form("settings", border=False):
            alert_email = st.text_input("Adresse e-mail", value=acc.alert_email or acc.email)
            slack = st.text_input("Webhook Slack, facultatif", value=acc.slack_webhook or "",
                                  placeholder="https://hooks.slack.com/services/...",
                                  help="Dans Slack : Applications, Webhooks entrants, puis choisissez le canal.")
            pct = st.number_input("Ignorer les variations de prix de moins de (%)",
                                  min_value=0.0, max_value=50.0, step=0.5, value=float(acc.min_change_pct))
            if st.form_submit_button("Enregistrer", type="primary"):
                slack = slack.strip()
                if slack and not slack.startswith("https://hooks.slack.com/"):
                    st.error("Le webhook Slack doit commencer par https://hooks.slack.com/")
                else:
                    acc.alert_email = alert_email.strip() or None
                    acc.slack_webhook = slack or None
                    acc.min_change_pct = pct
                    st.success("Enregistré.")
        if not env("PRICEWATCH_DEV_EMAIL"):
            st.button("Se déconnecter", on_click=st.logout)

    with right:
        current = plan_for(acc.plan)
        st.html(f'<h3 style="font-size:1.6rem;margin:.5rem 0 0">Formule {ui.escape(current.name)}</h3>')
        st.html(ui.plans_table(list(PLANS.values()), current=current.key))
        upgrades = [p for p in PLANS.values() if p.price_eur > current.price_eur]
        cols = st.columns(max(len(upgrades), 1))
        for col, plan in zip(cols, upgrades):
            link = billing.checkout_link(plan.key, acc.email)
            with col:
                if link:
                    st.link_button(f"Passer à {plan.name}", link, type="primary", use_container_width=True)
                else:
                    st.caption(f"{plan.name} : paiement pas encore configuré.")
        if acc.plan != "free" and billing.portal_link():
            st.link_button("Gérer ou résilier l'abonnement", billing.portal_link())
        if billing.stripe_configured() and st.button("J'ai payé, actualiser ma formule"):
            if sync_plan(s, acc):
                _rerun(s)
            else:
                st.info("Aucun paiement trouvé pour cette adresse. Il peut mettre une minute à apparaître ; "
                        "vérifiez aussi que vous avez payé avec la même adresse e-mail.")


# ── Page ──────────────────────────────────────────────────────────────────────

def main() -> None:
    email = current_email()
    with session_scope() as s:
        acc = load_account(s, email)
        st.html(ui.top_bar(email, plan_for(acc.plan).name))
        t1, t2, t3 = st.tabs(["Vos concurrents", "Alertes", "Compte et abonnement"])
        with t1:
            tab_competitors(s, acc)
        with t2:
            tab_alerts(s, acc)
        with t3:
            tab_account(s, acc)


main()
