"""Récupération des pages, de la source la moins chère à la plus chère.

1. Requête directe avec l'empreinte réseau d'un vrai Chrome (curl_cffi) : gratuite,
   et suffisante pour la plupart des boutiques, y compris derrière un anti-robot simple.
2. API de scraping payantes, seulement si la page bloque. Chaque fournisseur dont la
   clé est définie est essayé dans l'ordre de SCRAPER_ORDER (par défaut, du moins cher
   au plus cher). Si l'un refuse (quota épuisé, erreur), on passe au suivant : en
   cumulant les offres gratuites mensuelles, on relève des milliers de pages sans payer.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx

from pricewatch.config import env

try:
    from curl_cffi import requests as _cffi
except ImportError:  # dépendance facultative : repli sur httpx
    _cffi = None

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}


def check_public_url(url: str) -> str | None:
    """Renvoie un message d'erreur si l'URL ne doit pas être relevée, sinon None.

    Les URL sont saisies par les clients et relevées par le serveur : on refuse
    tout ce qui pointe vers le réseau interne (localhost, IP privées, métadonnées cloud).
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "L'adresse doit commencer par http:// ou https://"
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return "Nom de domaine introuvable"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return "Adresse interne refusée"
    return None


@dataclass
class Page:
    url: str
    status: int
    html: str
    via: str
    error: str | None = None


# ── 1. Requête directe ────────────────────────────────────────────────────────

def _get_once(url: str, timeout: float, accept_json: bool):
    headers = dict(_HEADERS)
    if accept_json:
        headers["Accept"] = "application/json"
    if _cffi is not None:
        r = _cffi.get(url, headers=headers, impersonate="chrome", timeout=timeout,
                      allow_redirects=False)
        return r.status_code, r.headers, r.text
    r = httpx.get(url, headers=headers, timeout=timeout, follow_redirects=False)
    return r.status_code, r.headers, r.text


def fetch_direct(url: str, timeout: float = 20.0, max_redirects: int = 5,
                 accept_json: bool = False) -> Page:
    """GET avec redirections suivies à la main, pour revérifier chaque adresse."""
    current = url
    try:
        for _ in range(max_redirects + 1):
            problem = check_public_url(current)
            if problem:
                return Page(url, 0, "", "direct", problem)
            status, headers, text = _get_once(current, timeout, accept_json)
            location = headers.get("location")
            if status in (301, 302, 303, 307, 308) and location:
                current = urljoin(current, location)
                continue
            return Page(url, status, text, "direct")
        return Page(url, 0, "", "direct", "Trop de redirections")
    except Exception as e:  # erreurs réseau httpx ou curl_cffi
        return Page(url, 0, "", "direct", f"{type(e).__name__}: {e}")


# ── 2. API de scraping ────────────────────────────────────────────────────────

def _scrapingant(url: str, key: str, timeout: float) -> httpx.Response:
    return httpx.get("https://api.scrapingant.com/v2/general", timeout=timeout,
                     params={"url": url, "x-api-key": key, "browser": "false"})


def _zenrows(url: str, key: str, timeout: float) -> httpx.Response:
    return httpx.get("https://api.zenrows.com/v1/", timeout=timeout,
                     params={"url": url, "apikey": key})


def _scraperapi(url: str, key: str, timeout: float) -> httpx.Response:
    return httpx.get("https://api.scraperapi.com/", timeout=timeout,
                     params={"url": url, "api_key": key})


def _scrapingbee(url: str, key: str, timeout: float) -> httpx.Response:
    return httpx.get("https://app.scrapingbee.com/api/v1/", timeout=timeout,
                     params={"url": url, "api_key": key, "render_js": "false"})


def _scrapfly(url: str, key: str, timeout: float) -> httpx.Response:
    r = httpx.get("https://api.scrapfly.io/scrape", timeout=timeout,
                  params={"url": url, "key": key, "asp": "true"})
    if r.status_code < 400:
        # Scrapfly renvoie du JSON : on le remplace par le HTML de la page.
        content = r.json().get("result", {}).get("content", "")
        return httpx.Response(200, text=content)
    return r


def _brightdata(url: str, key: str, timeout: float) -> httpx.Response:
    return httpx.post("https://api.brightdata.com/request", timeout=timeout,
                      headers={"Authorization": f"Bearer {key}"},
                      json={"zone": env("BRIGHT_DATA_UNLOCKER_ZONE", "cli_unlocker"),
                            "url": url, "format": "raw"})


@dataclass(frozen=True)
class Provider:
    name: str
    key_env: str
    call: Callable[[str, str, float], httpx.Response]


# Ordre par défaut : offres gratuites mensuelles les plus généreuses d'abord,
# puis coût à la requête croissant. Bright Data en dernier.
PROVIDERS: dict[str, Provider] = {p.name: p for p in [
    Provider("scrapingant", "SCRAPINGANT_API_KEY", _scrapingant),
    Provider("zenrows", "ZENROWS_API_KEY", _zenrows),
    Provider("scraperapi", "SCRAPERAPI_KEY", _scraperapi),
    Provider("scrapfly", "SCRAPFLY_API_KEY", _scrapfly),
    Provider("scrapingbee", "SCRAPINGBEE_API_KEY", _scrapingbee),
    Provider("brightdata", "BRIGHT_DATA_API_KEY", _brightdata),
]}


def configured_providers() -> list[Provider]:
    order = [n.strip().lower() for n in env("SCRAPER_ORDER").split(",") if n.strip()]
    names = order or list(PROVIDERS)
    return [PROVIDERS[n] for n in names if n in PROVIDERS and env(PROVIDERS[n].key_env)]


def fetch_via(provider: Provider, url: str, timeout: float = 60.0) -> Page:
    try:
        r = provider.call(url, env(provider.key_env), timeout)
    except (httpx.HTTPError, ValueError) as e:
        return Page(url, 0, "", provider.name, f"{provider.name} : {type(e).__name__}")
    if r.status_code >= 400:
        hint = " (quota épuisé ?)" if r.status_code in (401, 402, 403, 429) else ""
        return Page(url, r.status_code, "", provider.name,
                    f"{provider.name} HTTP {r.status_code}{hint}")
    return Page(url, r.status_code, r.text, provider.name)
