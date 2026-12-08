"""Abonnements Stripe, sans serveur de webhooks.

Le client paie via un Payment Link Stripe (STRIPE_LINK_STARTER / STRIPE_LINK_PRO).
La formule active est ensuite lue dans l'API Stripe à partir de son e-mail :
à la connexion, sur demande dans l'interface, et périodiquement par le worker
(pour appliquer les résiliations).
"""
from __future__ import annotations

from urllib.parse import quote

import httpx

from pricewatch.config import env

_API = "https://api.stripe.com/v1"


def stripe_configured() -> bool:
    return bool(env("STRIPE_SECRET_KEY"))


def checkout_link(plan_key: str, email: str) -> str | None:
    link = env(f"STRIPE_LINK_{plan_key.upper()}")
    if not link:
        return None
    sep = "&" if "?" in link else "?"
    return f"{link}{sep}prefilled_email={quote(email)}"


def portal_link() -> str | None:
    return env("STRIPE_PORTAL_URL") or None


def _price_to_plan() -> dict[str, str]:
    mapping = {}
    for plan in ("starter", "pro"):
        pid = env(f"STRIPE_PRICE_{plan.upper()}")
        if pid:
            mapping[pid] = plan
    return mapping


def fetch_plan(email: str) -> str | None:
    """Formule payée par cet e-mail, 'free' s'il n'a pas d'abonnement actif.

    Renvoie None si Stripe n'est pas configuré ou ne répond pas : dans ce cas
    l'appelant garde la formule déjà enregistrée.
    """
    key = env("STRIPE_SECRET_KEY")
    if not key or not email:
        return None
    prices = _price_to_plan()
    rank = {"free": 0, "starter": 1, "pro": 2}
    best = "free"
    try:
        with httpx.Client(auth=(key, ""), timeout=20) as c:
            customers = c.get(f"{_API}/customers", params={"email": email, "limit": 10})
            customers.raise_for_status()
            for cust in customers.json().get("data", []):
                subs = c.get(f"{_API}/subscriptions",
                             params={"customer": cust["id"], "status": "all", "limit": 20})
                subs.raise_for_status()
                for sub in subs.json().get("data", []):
                    if sub.get("status") not in ("active", "trialing", "past_due"):
                        continue
                    for item in sub.get("items", {}).get("data", []):
                        plan = prices.get(item.get("price", {}).get("id", ""))
                        if plan and rank[plan] > rank[best]:
                            best = plan
    except (httpx.HTTPError, KeyError, ValueError):
        return None
    return best
