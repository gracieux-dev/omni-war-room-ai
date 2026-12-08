"""Dernier recours : demander à un LLM de lire le prix dans le texte de la page.

Utilisé seulement quand ni le JSON-LD ni les balises meta ne donnent de prix.
"""
from __future__ import annotations

import json

import httpx

from pricewatch.config import env
from pricewatch.extract import Offer, parse_price

_GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
_MODEL = "llama-3.1-8b-instant"

_PROMPT = """Tu lis le texte d'une page produit d'une boutique en ligne.
Renvoie UNIQUEMENT un objet JSON avec ces clés :
- "title": nom du produit (string ou null)
- "price": prix actuel payé par le client, nombre décimal, sans symbole (ou null si absent)
- "currency": code ISO 4217, par ex. "EUR" (ou null)
- "in_stock": true, false, ou null si la page ne le dit pas
- "promo": texte court de la promotion en cours (ou null)
N'invente rien : si une information n'est pas dans le texte, mets null."""


def llm_available() -> bool:
    return bool(env("GROQ_API_KEY"))


def extract_with_llm(text: str) -> Offer:
    key = env("GROQ_API_KEY")
    if not key or not text.strip():
        return Offer()
    try:
        with httpx.Client(timeout=30.0) as c:
            r = c.post(
                _GROQ_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": env("PRICEWATCH_LLM_MODEL", _MODEL),
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": _PROMPT},
                        {"role": "user", "content": text[:6000]},
                    ],
                },
            )
        r.raise_for_status()
        data = json.loads(r.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, KeyError, ValueError, json.JSONDecodeError):
        return Offer()

    price = parse_price(data.get("price"))
    if price is None:
        return Offer()
    stock = data.get("in_stock")
    currency = data.get("currency")
    return Offer(
        title=(data.get("title") or None),
        price=price,
        currency=str(currency).upper()[:8] if currency else None,
        in_stock=stock if isinstance(stock, bool) else None,
        promo=(str(data["promo"])[:200] if data.get("promo") else None),
        method="llm",
    )
