"""Récupération du HTML d'une page.

On essaie d'abord une requête directe (gratuite). Bright Data Web Unlocker
(payant à la requête) ne sert que si la page bloque ou si l'extraction échoue.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from pricewatch.config import env

_BD_API = "https://api.brightdata.com/request"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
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
    via: str  # direct | brightdata
    error: str | None = None


def fetch_direct(url: str, timeout: float = 20.0, max_redirects: int = 5) -> Page:
    # Redirections suivies à la main pour revérifier chaque adresse intermédiaire.
    try:
        with httpx.Client(headers=_HEADERS, follow_redirects=False, timeout=timeout) as c:
            current = url
            for _ in range(max_redirects + 1):
                problem = check_public_url(current)
                if problem:
                    return Page(url, 0, "", "direct", problem)
                r = c.get(current)
                if r.is_redirect and "location" in r.headers:
                    current = str(r.next_request.url) if r.next_request else r.headers["location"]
                    continue
                return Page(url, r.status_code, r.text, "direct")
        return Page(url, 0, "", "direct", "Trop de redirections")
    except httpx.HTTPError as e:
        return Page(url, 0, "", "direct", f"{type(e).__name__}: {e}")


def brightdata_available() -> bool:
    return bool(env("BRIGHT_DATA_API_KEY"))


def fetch_brightdata(url: str, timeout: float = 60.0) -> Page:
    key = env("BRIGHT_DATA_API_KEY")
    zone = env("BRIGHT_DATA_UNLOCKER_ZONE", "cli_unlocker")
    if not key:
        return Page(url, 0, "", "brightdata", "BRIGHT_DATA_API_KEY non défini")
    try:
        with httpx.Client(timeout=timeout) as c:
            r = c.post(
                _BD_API,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"zone": zone, "url": url, "format": "raw"},
            )
        if r.status_code >= 400:
            return Page(url, r.status_code, "", "brightdata", f"Bright Data HTTP {r.status_code}")
        return Page(url, r.status_code, r.text, "brightdata")
    except httpx.HTTPError as e:
        return Page(url, 0, "", "brightdata", f"{type(e).__name__}: {e}")
