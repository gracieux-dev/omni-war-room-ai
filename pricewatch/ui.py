"""Briques visuelles de l'interface : feuille de style et fragments HTML.

Tout texte venu d'une page concurrente passe par html.escape avant d'être inséré.
Le motif central est l'étiquette de prix de rayon : partie entière haute et
condensée, centimes surélevés, ancien prix barré en rouge, promo sur fond jaune.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pricewatch.config import TIMEZONE

# Polices auto-hébergées (licence OFL) : aucune requête vers Google Fonts, donc pas
# de transfert de l'adresse IP des visiteurs à un tiers.
FONTS_URL = "./app/static/fonts"

CSS = """
<style>
@font-face { font-family: 'Big Shoulders Display'; font-weight: 600 800; font-display: swap;
  src: url('%(fonts)s/big-shoulders-display.woff2') format('woff2'); }
@font-face { font-family: 'Figtree'; font-weight: 400 700; font-display: swap;
  src: url('%(fonts)s/figtree.woff2') format('woff2'); }
:root {
  --ink: #16213A; --paper: #F6F7F9; --card: #FFFFFF; --rule: #D9DEE7;
  --mute: #5B6478; --down: #C8102E; --up: #1B7F5B; --tag: #FFE14D;
  --display: 'Big Shoulders Display', 'Arial Narrow', sans-serif;
  --text: 'Figtree', system-ui, sans-serif;
}
html, body, .stApp, .stMarkdown, p, li, label, input, textarea, button, select,
[data-testid="stWidgetLabel"], [data-baseweb="tab"] { font-family: var(--text); }
.stApp { background: var(--paper); color: var(--ink); }
#MainMenu, footer, header[data-testid="stHeader"], [data-testid="stToolbar"],
[data-testid="stDecoration"] { display: none !important; }
[data-testid="stMainBlockContainer"] { max-width: 1080px; padding: 2.5rem 2rem 5rem; }
h1, h2, h3 { font-family: var(--display) !important; color: var(--ink); letter-spacing: 0; }
a { color: var(--ink); text-underline-offset: 3px; }
a:focus-visible, button:focus-visible, input:focus-visible { outline: 3px solid var(--ink); outline-offset: 2px; }

/* Barre du haut */
.pw-bar { display: flex; align-items: baseline; justify-content: space-between;
  border-bottom: 2px solid var(--ink); padding-bottom: .75rem; margin-bottom: 1rem; gap: 1rem; flex-wrap: wrap; }
.pw-brand { font-family: var(--display); font-weight: 800; font-size: 2rem; line-height: 1; }
.pw-brand b { color: var(--down); }
.pw-who { color: var(--mute); font-size: .95rem; }
.pw-who strong { color: var(--ink); font-weight: 600; }
.pw-dev { background: var(--tag); color: var(--ink); padding: .5rem .9rem; border-radius: 4px;
  font-size: .9rem; margin-bottom: 1.25rem; }

/* Résumé */
.pw-summary { font-family: var(--display); font-weight: 600; font-size: clamp(1.9rem, 4vw, 2.9rem);
  line-height: 1.05; max-width: 22ch; margin: 1.5rem 0 .6rem; }
.pw-sub { color: var(--mute); font-size: 1.05rem; max-width: 60ch; margin-bottom: 1.75rem; line-height: 1.5; }

/* Étiquette de prix */
.pl { font-family: var(--display); font-weight: 800; line-height: .85; white-space: nowrap;
  display: inline-flex; align-items: flex-start; color: var(--ink); }
.pl .int { font-size: 1em; }
.pl .cur { font-size: .5em; margin: .08em .04em 0; }
.pl .cts { font-size: .45em; margin-top: .1em; border-bottom: .06em solid currentColor; }
.pl-was { font-family: var(--text); color: var(--down); text-decoration: line-through;
  text-decoration-thickness: 2px; font-size: .95rem; font-weight: 500; }

/* Lignes produit */
.pw-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 1.5rem; align-items: center;
  padding: 1.1rem 0; }
/* Le filet sépare des lignes entières (texte, prix et bouton Gérer). */
[data-testid="stHorizontalBlock"]:has(.pw-row) { border-top: 1px solid var(--rule); }
.pw-list-end { border-top: 1px solid var(--rule); }
.pw-name { font-weight: 600; font-size: 1.1rem; margin: 0 0 .3rem; overflow-wrap: anywhere; }
.pw-meta { color: var(--mute); font-size: .9rem; display: flex; flex-wrap: wrap; gap: .25rem 1rem; }
.pw-meta .bad { color: var(--down); font-weight: 600; }
.pw-price { display: flex; flex-direction: column; align-items: flex-end; gap: .35rem; font-size: 2.6rem; }
.pw-price-line { display: flex; align-items: center; gap: .6rem; font-size: 1rem; }
.chip { font-size: .85rem; font-weight: 700; padding: .15rem .5rem; border-radius: 3px; }
.chip.down { background: var(--down); color: #fff; }
.chip.up { background: var(--up); color: #fff; }
.chip.flat { color: var(--mute); padding-left: 0; padding-right: 0; }
.tag { background: var(--tag); color: var(--ink); font-size: .85rem; font-weight: 600;
  padding: .15rem .55rem; border-radius: 3px; max-width: 26ch; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; }
.pw-pending { font-family: var(--text); font-size: .95rem; color: var(--mute); }

/* Alertes */
.pw-day { font-family: var(--display); font-weight: 600; font-size: 1.35rem; margin: 1.75rem 0 .25rem; }
.pw-ev { display: grid; grid-template-columns: 7.5rem minmax(0, 1fr) auto; gap: 1rem; align-items: baseline;
  padding: .8rem 0; border-top: 1px solid var(--rule); }
.pw-ev .what { font-weight: 600; }
.pw-ev .msg { color: var(--ink); }
.pw-ev .msg small { display: block; color: var(--mute); font-size: .85rem; margin-top: .15rem; }
.pw-ev time { color: var(--mute); font-size: .85rem; white-space: nowrap; }
.k-price_drop { color: var(--down); } .k-price_increase { color: var(--up); }
.k-out_of_stock { color: var(--down); } .k-back_in_stock { color: var(--up); }
.k-promo_started, .k-promo_ended { color: var(--ink); }
.k-promo_started span { background: var(--tag); padding: 0 .35rem; border-radius: 3px; }

/* Page d'accueil */
.pw-hero { padding: 1.5rem 0 .5rem; }
.pw-hero h1 { font-weight: 800; font-size: clamp(2.6rem, 6vw, 4.6rem); line-height: .95; margin: 0 0 1.25rem; }
.pw-hero p { font-size: 1.15rem; line-height: 1.55; color: var(--mute); max-width: 46ch; }
.specimen { background: var(--card); border: 2px solid var(--ink); border-radius: 6px; padding: 1.5rem 1.75rem;
  box-shadow: 8px 8px 0 var(--ink); transform: rotate(-1.5deg); animation: pw-drop .9s ease-out .3s both; }
.specimen .shop { color: var(--mute); font-size: .9rem; }
.specimen .name { font-weight: 600; font-size: 1.15rem; margin: .2rem 0 1rem; }
.specimen .prices { display: flex; align-items: flex-end; gap: 1rem; font-size: 5rem; }
.specimen .note { border-top: 1px dashed var(--rule); margin-top: 1.25rem; padding-top: .8rem;
  font-size: .95rem; color: var(--ink); }
@keyframes pw-drop { from { opacity: 0; transform: rotate(-1.5deg) translateY(-14px); } }
@media (prefers-reduced-motion: reduce) { .specimen { animation: none; } }
.pw-steps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 2rem;
  border-top: 2px solid var(--ink); padding-top: 1.5rem; margin: 1rem 0 3rem; list-style: none; padding-left: 0; }
.pw-steps li { counter-increment: step; }
.pw-steps li::before { content: counter(step); font-family: var(--display); font-weight: 800;
  font-size: 2.2rem; display: block; line-height: 1; margin-bottom: .5rem; }
.pw-steps strong { display: block; margin-bottom: .3rem; }
.pw-steps span { color: var(--mute); line-height: 1.5; }
.pw-plans { width: 100%%; border-collapse: collapse; margin: .5rem 0 2rem; font-size: 1rem; }
.pw-plans th, .pw-plans td { text-align: left; padding: .85rem .75rem .85rem 0; border-bottom: 1px solid var(--rule); }
.pw-plans thead th { font-family: var(--display); font-size: 1.6rem; font-weight: 800; border-bottom: 2px solid var(--ink); }
.pw-plans tbody th { font-weight: 500; color: var(--mute); }
.pw-plans .now { background: var(--card); }

/* Widgets Streamlit */
.stButton > button, .stFormSubmitButton > button, .stLinkButton > a {
  border-radius: 4px; font-weight: 600; border: 2px solid var(--ink); }
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"],
.stLinkButton > a[kind="primary"] { background: var(--ink); color: #fff; }
[data-testid="stForm"] { border: none; padding: 0; }
[data-baseweb="input"] { border-radius: 4px; }
[data-baseweb="tab-list"] { gap: 1.75rem; border-bottom: 1px solid var(--rule); }
[data-baseweb="tab"] { font-weight: 600; font-size: 1rem; padding: .6rem 0; }
[data-baseweb="tab-highlight"] { background: var(--ink); height: 3px; }
[data-testid="stPopover"] button { white-space: nowrap; }
[data-testid="stExpander"] details { border: 1px solid var(--rule); border-radius: 4px; background: var(--card); }

@media (max-width: 760px) {
  [data-testid="stMainBlockContainer"] { padding: 1.5rem 1rem 4rem; }
  .pw-steps { grid-template-columns: 1fr; gap: 1.5rem; }
  .specimen { transform: none; margin-right: 8px; }
  .pw-row { grid-template-columns: 1fr; gap: .75rem; }
  .pw-price { align-items: flex-start; font-size: 2.2rem; }
  .pw-ev { grid-template-columns: 1fr; gap: .2rem; }
}
</style>
""" % {"fonts": FONTS_URL}


# ── Prix ──────────────────────────────────────────────────────────────────────

_SYMBOL = {"EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF"}


def price_html(price: Decimal | None, currency: str | None) -> str:
    """Prix façon étiquette de rayon : « 47€²⁰ » pour l'euro, « $47²⁰ » sinon."""
    if price is None:
        return '<span class="pw-pending">Prix en attente</span>'
    whole, cents = f"{price:.2f}".split(".")
    whole = f"{int(whole):,}".replace(",", " ")
    sym = escape(_SYMBOL.get(currency or "", currency or ""))
    if currency in (None, "", "EUR", "CHF"):
        inner = f'<span class="int">{whole}</span><span class="cur">{sym}</span><span class="cts">{cents}</span>'
    else:
        inner = f'<span class="cur">{sym}</span><span class="int">{whole}</span><span class="cts">{cents}</span>'
    label = f"{whole},{cents} {sym}".strip()
    return f'<span class="pl" role="img" aria-label="{label}">{inner}</span>'


def money_text(price: Decimal | None, currency: str | None) -> str:
    if price is None:
        return ""
    whole, cents = f"{price:.2f}".split(".")
    sym = _SYMBOL.get(currency or "", currency or "")
    return f"{int(whole):,}".replace(",", " ") + f",{cents} {sym}".rstrip()


# ── Fragments ─────────────────────────────────────────────────────────────────

def top_bar(email: str, plan_name: str) -> str:
    return (f'<div class="pw-bar"><div class="pw-brand">Price<b>Watch</b></div>'
            f'<div class="pw-who"><strong>{escape(email)}</strong>, formule {escape(plan_name)}</div></div>')


def dev_banner(email: str) -> str:
    return (f'<div class="pw-dev">Mode développement : connexion désactivée, '
            f'vous êtes {escape(email)}. Ne pas utiliser en production.</div>')


def domain(url: str) -> str:
    host = urlsplit(url).hostname or url
    return host[4:] if host.startswith("www.") else host


def ago(dt: datetime | None) -> str:
    if dt is None:
        return "jamais relevé"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    minutes = int((datetime.now(timezone.utc) - dt).total_seconds() // 60)
    if minutes < 1:
        return "relevé à l'instant"
    if minutes < 60:
        return f"relevé il y a {minutes} min"
    if minutes < 48 * 60:
        return f"relevé il y a {minutes // 60} h"
    return f"relevé il y a {minutes // 1440} j"


def product_row(*, name: str, url: str, price: Decimal | None, currency: str | None,
                prev_price: Decimal | None, in_stock: bool | None, promo: str | None,
                checked: datetime | None, error: str | None, active: bool) -> str:
    meta = [escape(domain(url)), escape(ago(checked))]
    if in_stock is False:
        meta.append('<span class="bad">En rupture</span>')
    elif in_stock is True:
        meta.append("En stock")
    if not active:
        meta.append("En pause")
    if error:
        meta.append(f'<span class="bad">{escape(error)}</span>')

    line = []
    if price is not None and prev_price and prev_price != price:
        pct = float((price - prev_price) / prev_price * 100)
        cls = "down" if pct < 0 else "up"
        line.append(f'<span class="pl-was">{escape(money_text(prev_price, currency))}</span>')
        line.append(f'<span class="chip {cls}">{pct:+.1f} %</span>'.replace(".", ","))
    elif price is not None and prev_price is not None:
        line.append('<span class="chip flat">Inchangé</span>')
    if promo:
        line.append(f'<span class="tag" title="{escape(promo)}">{escape(promo)}</span>')

    return (
        f'<div class="pw-row"><div><p class="pw-name"><a href="{escape(url)}" target="_blank" '
        f'rel="noopener noreferrer">{escape(name)}</a></p><div class="pw-meta">{"<span>" + "</span><span>".join(meta) + "</span>"}</div></div>'
        f'<div class="pw-price">{price_html(price, currency)}'
        f'<div class="pw-price-line">{"".join(line)}</div></div></div>'
    )


EVENT_LABELS = {
    "price_drop": "Baisse", "price_increase": "Hausse", "out_of_stock": "Rupture",
    "back_in_stock": "Retour en stock", "promo_started": "Promo", "promo_ended": "Fin de promo",
}


def local(dt: datetime) -> datetime:
    """Date stockée en UTC → heure locale du client (PRICEWATCH_TIMEZONE)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(TIMEZONE))


def event_row(kind: str, product: str, message: str, when: datetime) -> str:
    when = local(when)
    label = EVENT_LABELS.get(kind, kind)
    return (f'<div class="pw-ev"><div class="what k-{escape(kind)}"><span>{escape(label)}</span></div>'
            f'<div class="msg">{escape(message)}<small>{escape(product)}</small></div>'
            f'<time datetime="{when.isoformat()}">{when.strftime("%H:%M")}</time></div>')


_MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"]


def day_heading(day: datetime) -> str:
    today = local(datetime.now(timezone.utc)).date()
    d = local(day).date()
    if d == today:
        text = "Aujourd'hui"
    elif (today - d).days == 1:
        text = "Hier"
    else:
        text = f"{d.day} {_MONTHS[d.month - 1]}"
    return f'<h3 class="pw-day">{text}</h3>'


def summary_sentence(counts: dict[str, int], n_products: int) -> tuple[str, str]:
    """(titre, sous-titre) en haut du tableau de bord, à partir des changements des dernières 24 h."""
    total = sum(counts.values())
    if n_products == 0:
        return ("Commencez par un concurrent.",
                "Collez l'adresse d'une page produit. Le premier relevé prend quelques secondes "
                "et sert de point de départ pour repérer chaque changement.")
    if total == 0:
        return ("Rien n'a bougé depuis hier.",
                f"{n_products} produit{'s' if n_products > 1 else ''} suivi{'s' if n_products > 1 else ''}. "
                "Vous serez prévenu dès qu'un prix, un stock ou une promo change.")
    parts = []
    names = [("price_drop", "baisse de prix", "baisses de prix"),
             ("price_increase", "hausse", "hausses"),
             ("out_of_stock", "rupture", "ruptures"),
             ("back_in_stock", "retour en stock", "retours en stock"),
             ("promo_started", "nouvelle promo", "nouvelles promos")]
    for key, one, many in names:
        n = counts.get(key, 0)
        if n:
            parts.append(f"{n} {one if n == 1 else many}")
    detail = ", ".join(parts[:-1]) + (" et " if len(parts) > 1 else "") + parts[-1] if parts else ""
    title = f"{total} changement{'s' if total > 1 else ''} chez vos concurrents depuis hier."
    return title, (detail[:1].upper() + detail[1:] + ".") if detail else ""


def hero_text() -> str:
    return (
        '<div class="pw-hero"><h1>Sachez quand vos concurrents baissent leurs prix.</h1>'
        '<p>Collez les pages produit de vos concurrents. PriceWatch relève leurs prix, '
        'leurs stocks et leurs promos jusqu’à huit fois par jour, et vous prévient par e-mail '
        'ou sur Slack dès que quelque chose change.</p></div>'
    )


def specimen() -> str:
    """L'étiquette d'exemple de la page d'accueil : une alerte telle que le client la verra."""
    return (
        '<div class="specimen" role="img" aria-label="Exemple : sac cabas passé de 59 euros à 47,20 euros">'
        '<div class="shop">maroquinerie-rivale.fr</div>'
        '<div class="name">Sac cabas en cuir grainé</div>'
        '<div class="prices">' + price_html(Decimal("47.20"), "EUR") +
        '<div class="pw-price-line" style="flex-direction:column;align-items:flex-start;gap:.4rem">'
        '<span class="pl-was">59,00 €</span><span class="chip down">-20 %</span></div></div>'
        '<div class="note">Relevé à 7 h 30, alerte envoyée sur Slack dans la foulée.</div>'
        '</div>'
    )


def steps() -> str:
    items = [
        ("Collez une adresse", "La page d'un produit chez un concurrent, sur n'importe quelle boutique en ligne."),
        ("Laissez relever", "Prix, stock et promos sont relevés automatiquement, de une à huit fois par jour."),
        ("Recevez l'alerte", "Un seul message regroupe tous les changements, avec l'ancien et le nouveau prix."),
    ]
    lis = "".join(f"<li><strong>{a}</strong><span>{b}</span></li>" for a, b in items)
    return f'<ol class="pw-steps">{lis}</ol>'


def plans_table(plans, current: str | None = None) -> str:
    head = "".join(
        f'<th scope="col" class="{"now" if p.key == current else ""}">{escape(p.name)}</th>' for p in plans)
    def row(label, values):
        cells = "".join(f'<td class="{"now" if p.key == current else ""}">{v}</td>' for p, v in zip(plans, values))
        return f'<tr><th scope="row">{label}</th>{cells}</tr>'
    body = (
        row("Prix", [f"{p.price_eur} € par mois" if p.price_eur else "Gratuit" for p in plans])
        + row("Produits suivis", [str(p.max_targets) for p in plans])
        + row("Relevés", [p.interval_label.capitalize() for p in plans])
        + row("Alertes e-mail et Slack", ["Oui" for _ in plans])
    )
    return f'<table class="pw-plans"><thead><tr><td></td>{head}</tr></thead><tbody>{body}</tbody></table>'
