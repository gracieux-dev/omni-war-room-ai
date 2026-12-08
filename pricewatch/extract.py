"""Extraction du prix, du stock et des promos d'une page produit.

Ordre d'essai, du moins cher au plus cher :
1. JSON-LD schema.org (Product / Offer), présent sur la plupart des boutiques
   (Shopify, WooCommerce, PrestaShop, Magento...).
2. Balises meta (product:price:amount, og:price:amount, itemprop="price").
3. Texte d'un élément dont la classe contient « price » (avec une devise).
4. Un LLM, seulement si les trois premiers échouent et si GROQ_API_KEY est défini.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

_CURRENCY_SYMBOLS = {"€": "EUR", "$": "USD", "£": "GBP", "CHF": "CHF", "¥": "JPY"}


@dataclass
class Offer:
    title: str | None = None
    price: Decimal | None = None
    currency: str | None = None
    in_stock: bool | None = None
    promo: str | None = None
    method: str = "none"

    @property
    def found(self) -> bool:
        return self.price is not None


# ── Prix ──────────────────────────────────────────────────────────────────────

def parse_price(value) -> Decimal | None:
    """Convertit '1 299,99 €', '1,299.99', 29.9 ou '29' en Decimal(2 décimales)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            d = Decimal(str(value))
        except InvalidOperation:
            return None
        return d.quantize(Decimal("0.01")) if d >= 0 else None

    s = re.sub(r"[^\d,.\-]", "", str(value).replace(" ", " "))
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        # Le dernier séparateur rencontré est le séparateur décimal.
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        tail = s.rpartition(",")[2]
        # Plusieurs virgules, ou exactement 3 chiffres après : séparateur de milliers
        # ('1,299' ou '1,299,000'). Sinon c'est la virgule décimale ('12,99').
        if s.count(",") > 1 or len(tail) == 3:
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    elif s.count(".") > 1:
        whole, _, dec = s.rpartition(".")
        s = whole.replace(".", "") + "." + dec
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return d.quantize(Decimal("0.01")) if d >= 0 else None


def _currency_from_text(text: str) -> str | None:
    for sym, code in _CURRENCY_SYMBOLS.items():
        if sym in text:
            return code
    m = re.search(r"\b(EUR|USD|GBP|CHF|CAD|JPY)\b", text)
    return m.group(1) if m else None


# ── Disponibilité ─────────────────────────────────────────────────────────────

_IN_STOCK = ("instock", "in_stock", "limitedavailability", "onlineonly", "instoreonly", "preorder", "presale")
_OUT_OF_STOCK = ("outofstock", "out_of_stock", "soldout", "discontinued")


def parse_availability(value) -> bool | None:
    if value is None:
        return None
    v = str(value).lower().rsplit("/", 1)[-1].replace(" ", "")
    if any(k in v for k in _OUT_OF_STOCK):
        return False
    if any(k in v for k in _IN_STOCK):
        return True
    return None


# ── Lecture du HTML ───────────────────────────────────────────────────────────

# Classes qui désignent un ancien prix ou un prix secondaire, pas le prix payé.
_NOT_CURRENT_PRICE = ("old", "was", "compare", "regular", "strike", "before", "original",
                      "crossed", "list", "msrp", "unit", "per-", "range", "filter", "slider")

_MONEY_RE = re.compile(
    r"(?:[€$£]\s?\d[\d\s.,  ]*|\d[\d\s.,  ]*\s?(?:€|\$|£|EUR|USD|GBP|CHF))"
)


class _PageParser(HTMLParser):
    """Récupère les blocs JSON-LD, les balises meta, le <title> et le texte visible."""

    _SKIP = {"script", "style", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.jsonld: list[str] = []
        self.meta: dict[str, str] = {}
        self.itemprops: dict[str, str] = {}
        self.title = ""
        self.text: list[str] = []
        self.price_texts: list[str] = []
        self._in_jsonld = False
        self._in_title = False
        self._skip = 0
        self._buf: list[str] = []
        # Élément dont la classe/l'id contient "price" : (nom de balise, profondeur, texte)
        self._price_el: tuple[str, int, list[str]] | None = None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._in_jsonld, self._buf = True, []
            return
        if self._price_el and tag == self._price_el[0]:
            name, depth, buf = self._price_el
            self._price_el = (name, depth + 1, buf)
        elif self._price_el is None and len(self.price_texts) < 10 and tag not in self._SKIP:
            marker = f"{a.get('class', '')} {a.get('id', '')}".lower()
            if "price" in marker and not any(w in marker for w in _NOT_CURRENT_PRICE):
                self._price_el = (tag, 1, [])
        if tag in self._SKIP:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and "content" in a:
                self.meta.setdefault(key, a["content"])
        if "itemprop" in a:
            prop = a["itemprop"].lower()
            val = a.get("content") or a.get("href")
            if val:
                self.itemprops.setdefault(prop, val)

    def handle_endtag(self, tag):
        if tag == "script" and self._in_jsonld:
            self.jsonld.append("".join(self._buf))
            self._in_jsonld = False
            return
        if self._price_el and tag == self._price_el[0]:
            name, depth, buf = self._price_el
            if depth > 1:
                self._price_el = (name, depth - 1, buf)
            else:
                text = " ".join(buf).strip()
                if text:
                    self.price_texts.append(text)
                self._price_el = None
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_jsonld:
            self._buf.append(data)
        elif self._in_title:
            self.title += data
        elif not self._skip and data.strip():
            self.text.append(data.strip())
            if self._price_el:
                self._price_el[2].append(data.strip())


def parse_page(html: str) -> _PageParser:
    p = _PageParser()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass
    return p


# ── 1. JSON-LD ────────────────────────────────────────────────────────────────

def _walk(node):
    """Parcourt récursivement un document JSON-LD (listes, @graph, objets imbriqués)."""
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "mainEntity", "itemListElement", "hasVariant"):
            if key in node:
                yield from _walk(node[key])


def _types(node: dict) -> set[str]:
    t = node.get("@type", [])
    return {x.lower() for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)}


def _offer_from_offers(offers) -> tuple[Decimal | None, str | None, bool | None, Decimal | None]:
    """Renvoie (prix, devise, en_stock, prix_barré) à partir du champ 'offers'."""
    candidates = offers if isinstance(offers, list) else [offers]
    best = (None, None, None, None)
    for off in candidates:
        if not isinstance(off, dict):
            continue
        kinds = _types(off)
        price = parse_price(off.get("price"))
        if price is None and "aggregateoffer" in kinds:
            price = parse_price(off.get("lowPrice"))
        spec = off.get("priceSpecification")
        if price is None and isinstance(spec, (dict, list)):
            for s in spec if isinstance(spec, list) else [spec]:
                if isinstance(s, dict) and parse_price(s.get("price")) is not None:
                    price = parse_price(s.get("price"))
                    break
        if price is None:
            continue
        currency = off.get("priceCurrency") or (spec.get("priceCurrency") if isinstance(spec, dict) else None)
        stock = parse_availability(off.get("availability"))
        # Prix barré : certaines boutiques le mettent dans un priceSpecification "ListPrice".
        list_price = None
        if isinstance(spec, list):
            for s in spec:
                if isinstance(s, dict) and "listprice" in str(s.get("priceType", "")).lower():
                    list_price = parse_price(s.get("price"))
        # On garde l'offre en stock la moins chère, sinon la moins chère.
        cur_best_price, _, cur_best_stock, _ = best
        better = (
            cur_best_price is None
            or (stock is True and cur_best_stock is not True)
            or (stock == cur_best_stock and price < cur_best_price)
        )
        if better:
            best = (price, currency, stock, list_price)
    return best


def extract_jsonld(page: _PageParser) -> Offer | None:
    for raw in page.jsonld:
        try:
            data = json.loads(raw.strip())
        except (json.JSONDecodeError, ValueError):
            # JSON-LD mal formé : on tente en retirant les retours à la ligne cassés.
            try:
                data = json.loads(re.sub(r"[\r\n\t]+", " ", raw.strip()))
            except (json.JSONDecodeError, ValueError):
                continue
        for node in _walk(data):
            kinds = _types(node)
            if not kinds & {"product", "productgroup", "individualproduct", "productmodel"}:
                continue
            offers = node.get("offers")
            if offers is None and "hasVariant" in node:
                offers = [v.get("offers") for v in node["hasVariant"] if isinstance(v, dict)]
                offers = [o for sub in offers for o in (sub if isinstance(sub, list) else [sub])]
            price, currency, stock, list_price = _offer_from_offers(offers or [])
            if price is None:
                continue
            promo = None
            if list_price and list_price > price:
                promo = f"Prix barré {list_price} → {price}"
            name = node.get("name")
            return Offer(
                title=str(name).strip() if name else None,
                price=price,
                currency=(str(currency).upper() if currency else None),
                in_stock=stock,
                promo=promo,
                method="jsonld",
            )
    return None


# ── 2. Balises meta ───────────────────────────────────────────────────────────

def extract_meta(page: _PageParser) -> Offer | None:
    m, ip = page.meta, page.itemprops
    price = parse_price(
        m.get("product:price:amount") or m.get("og:price:amount")
        or m.get("product:sale_price:amount") or ip.get("price")
    )
    if price is None:
        return None
    currency = (
        m.get("product:price:currency") or m.get("og:price:currency") or ip.get("pricecurrency")
    )
    stock = parse_availability(
        m.get("product:availability") or m.get("og:availability") or ip.get("availability")
    )
    title = m.get("og:title") or page.title.strip() or None
    return Offer(
        title=title,
        price=price,
        currency=currency.upper() if currency else None,
        in_stock=stock,
        method="meta",
    )


# ── 3. Élément HTML dont la classe contient "price" ───────────────────────────

def extract_price_class(page: _PageParser) -> Offer | None:
    """Premier montant avec devise trouvé dans un élément class/id « price ».

    Moins fiable que le JSON-LD (le premier prix de la page peut être celui d'un
    autre produit), d'où son rang après les données structurées.
    """
    for text in page.price_texts:
        m = _MONEY_RE.search(text)
        if not m:
            continue
        price = parse_price(m.group(0))
        if price is None or price == 0:
            continue
        stock = None
        body = " ".join(page.text[:600]).lower()
        if re.search(r"\b(rupture de stock|épuisé|out of stock|sold out|indisponible)\b", body):
            stock = False
        return Offer(
            title=(page.meta.get("og:title") or page.title.strip() or None),
            price=price,
            currency=_currency_from_text(m.group(0)),
            in_stock=stock,
            method="html",
        )
    return None


# ── Promo visible dans le texte ───────────────────────────────────────────────

_PROMO_RE = re.compile(
    r"(-\s?\d{1,2}\s?%|\d{1,2}\s?%\s?(?:de réduction|off|offerts?)|soldes?|promo(?:tion)?\b|"
    r"code promo|black friday|vente flash|livraison offerte|free shipping)",
    re.IGNORECASE,
)


def detect_promo(page: _PageParser) -> str | None:
    text = " ".join(page.text[:400])
    m = _PROMO_RE.search(text)
    if not m:
        return None
    start = max(0, m.start() - 40)
    return re.sub(r"\s+", " ", text[start:m.end() + 40]).strip()[:200]


# ── Point d'entrée déterministe ───────────────────────────────────────────────

def extract_offer(html: str) -> Offer:
    """Extraction sans LLM. Renvoie une Offer avec method='none' si rien n'est trouvé."""
    page = parse_page(html)
    offer = extract_jsonld(page) or extract_meta(page) or extract_price_class(page) or Offer()
    if not offer.title:
        offer.title = page.title.strip() or None
    if offer.found and not offer.currency:
        offer.currency = _currency_from_text(" ".join(page.text[:200]))
    if offer.found and not offer.promo:
        offer.promo = detect_promo(page)
    return offer


def visible_text(html: str, max_chars: int = 6000) -> str:
    page = parse_page(html)
    return re.sub(r"\s+", " ", " ".join(page.text))[:max_chars]


_BLOCK_MARKERS = (
    "captcha", "cf-challenge", "are you a robot", "access denied",
    "verify you are human", "unusual traffic", "datadome", "perimeterx",
)


def looks_blocked(status: int, html: str) -> bool:
    if status in (401, 403, 429, 503):
        return True
    head = html[:5000].lower()
    return any(m in head for m in _BLOCK_MARKERS)
