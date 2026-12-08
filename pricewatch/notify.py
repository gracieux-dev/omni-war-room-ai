"""Envoi des alertes par e-mail (SMTP) et Slack (webhook entrant)."""
from __future__ import annotations

import smtplib
from email.message import EmailMessage

import httpx

from pricewatch.config import env

_SMTP_MAP = {
    "gmail.com": ("smtp.gmail.com", 587),
    "googlemail.com": ("smtp.gmail.com", 587),
    "mail.fr": ("smtp.mail.fr", 587),
    "laposte.net": ("smtp.laposte.net", 587),
    "orange.fr": ("smtp.orange.fr", 587),
    "free.fr": ("smtp.free.fr", 587),
    "outlook.com": ("smtp.office365.com", 587),
    "hotmail.com": ("smtp.office365.com", 587),
    "icloud.com": ("smtp.mail.me.com", 587),
}


def _smtp_target(sender: str) -> tuple[str, int]:
    if env("MAIL_SMTP_SERVER"):
        return env("MAIL_SMTP_SERVER"), int(env("MAIL_SMTP_PORT", "587"))
    domain = sender.rsplit("@", 1)[-1].lower()
    return _SMTP_MAP.get(domain, (f"smtp.{domain}", 587))


def email_configured() -> bool:
    return bool(env("MAIL_SENDER") and env("MAIL_PASSWORD"))


def send_email(to: str, subject: str, body: str) -> None:
    sender, password = env("MAIL_SENDER"), env("MAIL_PASSWORD")
    if not (sender and password):
        raise RuntimeError("MAIL_SENDER / MAIL_PASSWORD non définis")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    msg.set_content(body)
    host, port = _smtp_target(sender)
    with smtplib.SMTP(host, port, timeout=20) as s:
        s.starttls()
        s.login(sender, password)
        s.send_message(msg)


def send_slack(webhook_url: str, text: str) -> None:
    if not webhook_url.startswith("https://hooks.slack.com/"):
        raise ValueError("URL de webhook Slack invalide")
    r = httpx.post(webhook_url, json={"text": text}, timeout=15)
    r.raise_for_status()


def build_digest(items: list[tuple[str, str, str]]) -> tuple[str, str]:
    """items = [(nom du produit, url, message)] → (objet, corps)."""
    n = len(items)
    subject = f"PriceWatch : {n} changement{'s' if n > 1 else ''} chez vos concurrents"
    lines = [f"• {name} — {message}\n  {url}" for name, url, message in items]
    body = "\n\n".join(lines) + "\n\n— PriceWatch"
    return subject, body
