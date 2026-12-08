"""Comparaison de deux relevés : qu'est-ce qui a changé ?"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass
class Change:
    kind: str  # price_drop | price_increase | out_of_stock | back_in_stock | promo_started | promo_ended
    old_value: str | None
    new_value: str | None
    pct_change: float | None
    message: str


@dataclass
class Reading:
    """Les champs comparés, quel que soit leur stockage (Snapshot ou Offer)."""
    price: Decimal | None
    currency: str | None
    in_stock: bool | None
    promo: str | None


def format_price(price: Decimal | None, currency: str | None) -> str:
    if price is None:
        return "?"
    amount = f"{price:,.2f}".replace(",", " ").replace(".", ",")
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get(currency or "", currency or "")
    return f"{amount} {symbol}".strip()


def compare(prev: Reading | None, cur: Reading, min_change_pct: float = 1.0) -> list[Change]:
    """Liste des changements entre le relevé précédent et le relevé actuel.

    Aucun changement au premier relevé (prev=None) : c'est la référence.
    Un champ inconnu (None) d'un côté ne déclenche rien, pour éviter les
    fausses alertes quand la page n'a été lue qu'en partie.
    """
    if prev is None:
        return []
    changes: list[Change] = []

    same_currency = not prev.currency or not cur.currency or prev.currency == cur.currency
    if prev.price is not None and cur.price is not None and same_currency and prev.price != cur.price:
        pct = float((cur.price - prev.price) / prev.price * 100) if prev.price else 0.0
        if abs(pct) >= min_change_pct:
            old = format_price(prev.price, prev.currency or cur.currency)
            new = format_price(cur.price, cur.currency or prev.currency)
            kind = "price_drop" if cur.price < prev.price else "price_increase"
            label = "Baisse de prix" if kind == "price_drop" else "Hausse de prix"
            changes.append(Change(kind, old, new, round(pct, 2),
                                  f"{label} : {old} → {new} ({pct:+.1f} %)".replace(".", ",")))

    if prev.in_stock is True and cur.in_stock is False:
        changes.append(Change("out_of_stock", "en stock", "rupture", None, "Passé en rupture de stock"))
    elif prev.in_stock is False and cur.in_stock is True:
        changes.append(Change("back_in_stock", "rupture", "en stock", None, "De nouveau en stock"))

    if not prev.promo and cur.promo:
        changes.append(Change("promo_started", None, cur.promo, None, f"Nouvelle promo : {cur.promo}"))
    elif prev.promo and not cur.promo and cur.price is not None:
        changes.append(Change("promo_ended", prev.promo, None, None, "Fin de la promo"))

    return changes
