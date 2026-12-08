"""Interface client PriceWatch.

Lancement : streamlit run pricewatch/app.py
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from sqlalchemy import select  # noqa: E402

from pricewatch import billing, config  # noqa: E402
from pricewatch.config import PLANS, env, plan_for  # noqa: E402
from pricewatch.db import init_db, session_scope  # noqa: E402
from pricewatch.diff import format_price  # noqa: E402
from pricewatch.fetch import check_public_url  # noqa: E402
from pricewatch.models import Account, Event, Snapshot, Target  # noqa: E402
from pricewatch.monitor import check_target, sync_plan  # noqa: E402
from pricewatch.textutil import md_escape as _md  # noqa: E402

st.set_page_config(page_title="PriceWatch — prix des concurrents", page_icon="📉", layout="wide")


@st.cache_resource
def _setup(database_url: str) -> bool:
    init_db()
    return True


_setup(config.DATABASE_URL)


# ── Authentification ──────────────────────────────────────────────────────────

def _auth_configured() -> bool:
    try:
        return "auth" in st.secrets
    except Exception:
        return False


def current_email() -> str:
    dev = env("PRICEWATCH_DEV_EMAIL")
    if dev:
        st.sidebar.warning(f"Mode développement : connecté en tant que {dev}")
        return dev.lower()
    if not _auth_configured():
        st.error("Connexion non configurée : ajoutez une section [auth] dans "
                 ".streamlit/secrets.toml (voir README), ou PRICEWATCH_DEV_EMAIL en local.")
        st.stop()
    if not st.user.is_logged_in:
        landing()
        st.stop()
    return str(st.user.email).lower()


def landing() -> None:
    st.title("📉 PriceWatch")
    st.subheader("Soyez prévenu dès qu'un concurrent change son prix ou tombe en rupture.")
    st.write(
        "Collez l'adresse des pages produit de vos concurrents. PriceWatch relève le prix, "
        "le stock et les promos à intervalle régulier, et vous alerte par e-mail ou Slack "
        "quand quelque chose change."
    )
    cols = st.columns(len(PLANS))
    for col, plan in zip(cols, PLANS.values()):
        with col:
            st.markdown(f"### {plan.name}")
            st.markdown(f"**{plan.price_eur} € / mois**" if plan.price_eur else "**Gratuit**")
            st.markdown(f"- {plan.max_targets} produits suivis\n- Relevé {plan.interval_label}")
    st.button("Se connecter avec Google", type="primary", on_click=st.login)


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


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _ago(dt: datetime | None) -> str:
    if dt is None:
        return "jamais"
    delta = datetime.now(timezone.utc) - _aware(dt)
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "à l'instant"
    if minutes < 60:
        return f"il y a {minutes} min"
    if minutes < 48 * 60:
        return f"il y a {minutes // 60} h"
    return f"il y a {minutes // 1440} j"


def _rerun(s) -> None:
    """st.rerun() interrompt le script : on enregistre d'abord les changements."""
    s.commit()
    st.rerun()


def _stock_label(v: bool | None) -> str:
    return {True: "✅ En stock", False: "❌ Rupture"}.get(v, "—")


# ── Onglet : produits suivis ──────────────────────────────────────────────────

def tab_products(s, acc: Account) -> None:
    plan = plan_for(acc.plan)
    targets = sorted(acc.targets, key=lambda t: t.id)
    active = [t for t in targets if t.active]

    st.caption(f"Formule **{plan.name}** : {len(active)}/{plan.max_targets} produits actifs, "
               f"relevé {plan.interval_label}.")

    with st.form("add", clear_on_submit=True):
        c1, c2 = st.columns([3, 1])
        url = c1.text_input("Adresse de la page produit du concurrent",
                            placeholder="https://boutique-concurrente.fr/produits/...")
        label = c2.text_input("Nom (facultatif)")
        submitted = st.form_submit_button("Suivre ce produit", type="primary")
    if submitted:
        url = url.strip()
        problem = check_public_url(url) if url else "Adresse vide"
        if problem:
            st.error(problem)
        elif len(active) >= plan.max_targets:
            st.error(f"Limite de {plan.max_targets} produits atteinte. "
                     "Passez à la formule supérieure dans l'onglet Abonnement.")
        elif any(t.url == url for t in targets):
            st.warning("Ce produit est déjà suivi.")
        else:
            t = Target(account_id=acc.id, url=url, label=label.strip() or None)
            s.add(t)
            s.flush()
            s.refresh(t)
            with st.spinner("Premier relevé en cours…"):
                check_target(s, t)
            if t.last_error:
                st.warning(f"Produit ajouté, mais le premier relevé a échoué : {t.last_error}. "
                           "Il sera retenté automatiquement.")
            else:
                st.success("Produit ajouté. Ce premier relevé sert de référence.")
            _rerun(s)

    if not targets:
        st.info("Aucun produit suivi pour l'instant. Collez l'adresse d'une page produit ci-dessus.")
        return

    rows = []
    for t in targets:
        snaps = s.scalars(select(Snapshot).where(Snapshot.target_id == t.id)
                          .order_by(Snapshot.fetched_at.desc(), Snapshot.id.desc()).limit(2)).all()
        last = snaps[0] if snaps else None
        prev = snaps[1] if len(snaps) > 1 else None
        change = ""
        if last and prev and last.price is not None and prev.price:
            pct = float((last.price - prev.price) / prev.price * 100)
            change = f"{pct:+.1f} %".replace(".", ",") if abs(pct) >= 0.05 else "="
        rows.append({
            "Produit": t.label or t.url,
            "Prix": format_price(last.price, last.currency) if last else "—",
            "Variation": change,
            "Stock": _stock_label(last.in_stock) if last else "—",
            "Promo": (last.promo or "") if last else "",
            "Dernier relevé": _ago(t.last_checked_at),
            "État": ("⏸ En pause" if not t.active else f"⚠️ {t.last_error}" if t.last_error else "OK"),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

    st.markdown("#### Détail par produit")
    for t in targets:
        with st.expander(_md(t.label or t.url)):
            st.markdown(f"[{t.url}]({t.url})")
            history = s.scalars(select(Snapshot).where(Snapshot.target_id == t.id)
                                .order_by(Snapshot.fetched_at)).all()
            points = [(_aware(h.fetched_at), float(h.price)) for h in history if h.price is not None]
            if len(points) >= 2:
                df = pd.DataFrame(points, columns=["Date", "Prix"]).set_index("Date")
                st.line_chart(df, height=220)
            elif points:
                st.caption("L'historique s'affichera après le deuxième relevé.")
            c1, c2 = st.columns(2)
            if t.active:
                if c1.button("Mettre en pause", key=f"pause{t.id}"):
                    t.active = False
                    _rerun(s)
            elif len(active) < plan.max_targets:
                if c1.button("Réactiver", key=f"resume{t.id}"):
                    t.active = True
                    _rerun(s)
            if c2.button("Supprimer", key=f"del{t.id}"):
                s.delete(t)
                _rerun(s)


# ── Onglet : alertes ──────────────────────────────────────────────────────────

def tab_events(s, acc: Account) -> None:
    events = s.scalars(
        select(Event).join(Target).where(Target.account_id == acc.id)
        .order_by(Event.created_at.desc()).limit(200)
    ).all()
    if not events:
        st.info("Aucun changement détecté pour l'instant. Les alertes apparaîtront ici.")
        return
    icons = {"price_drop": "🔻", "price_increase": "🔺", "out_of_stock": "❌",
             "back_in_stock": "✅", "promo_started": "🏷️", "promo_ended": "🏁"}
    for e in events:
        st.markdown(f"{icons.get(e.kind, '•')} **{_md(e.target.label or e.target.url)}** — "
                    f"{_md(e.message)}  \n_{_ago(e.created_at)}_")


# ── Onglet : réglages et abonnement ───────────────────────────────────────────

def tab_settings(s, acc: Account) -> None:
    st.markdown("#### Alertes")
    with st.form("settings"):
        alert_email = st.text_input("E-mail qui reçoit les alertes", value=acc.alert_email or acc.email)
        slack = st.text_input("Webhook Slack (facultatif)", value=acc.slack_webhook or "",
                              placeholder="https://hooks.slack.com/services/...")
        pct = st.number_input("Ignorer les variations de prix inférieures à (%)",
                              min_value=0.0, max_value=50.0, step=0.5, value=float(acc.min_change_pct))
        if st.form_submit_button("Enregistrer"):
            slack = slack.strip()
            if slack and not slack.startswith("https://hooks.slack.com/"):
                st.error("Le webhook Slack doit commencer par https://hooks.slack.com/")
            else:
                acc.alert_email = alert_email.strip() or None
                acc.slack_webhook = slack or None
                acc.min_change_pct = pct
                st.success("Réglages enregistrés.")

    st.markdown("#### Abonnement")
    current = plan_for(acc.plan)
    st.write(f"Formule actuelle : **{current.name}**")
    cols = st.columns(len(PLANS))
    for col, plan in zip(cols, PLANS.values()):
        with col:
            st.markdown(f"**{plan.name}** — {plan.price_eur} €/mois")
            st.caption(f"{plan.max_targets} produits, relevé {plan.interval_label}")
            if plan.key == current.key:
                st.markdown("✔️ Formule actuelle")
            elif plan.price_eur > current.price_eur:
                link = billing.checkout_link(plan.key, acc.email)
                if link:
                    st.link_button(f"Passer à {plan.name}", link, type="primary")
                else:
                    st.caption("Paiement pas encore configuré.")
    if acc.plan != "free" and billing.portal_link():
        st.link_button("Gérer ou résilier mon abonnement", billing.portal_link())
    if billing.stripe_configured() and st.button("J'ai payé : actualiser ma formule"):
        if sync_plan(s, acc):
            st.success(f"Formule mise à jour : {plan_for(acc.plan).name}")
            _rerun(s)
        else:
            st.info("Aucun changement trouvé. Le paiement peut prendre une minute à apparaître.")


# ── Page ──────────────────────────────────────────────────────────────────────

def main() -> None:
    email = current_email()
    with session_scope() as s:
        acc = load_account(s, email)
        st.sidebar.markdown(f"**{email}**")
        st.sidebar.caption(f"Formule {plan_for(acc.plan).name}")
        if not env("PRICEWATCH_DEV_EMAIL"):
            st.sidebar.button("Se déconnecter", on_click=st.logout)

        st.title("📉 PriceWatch")
        t1, t2, t3 = st.tabs(["Produits suivis", "Alertes", "Réglages & abonnement"])
        with t1:
            tab_products(s, acc)
        with t2:
            tab_events(s, acc)
        with t3:
            tab_settings(s, acc)


main()
