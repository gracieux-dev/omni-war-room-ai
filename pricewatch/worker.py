"""Worker : vérifie les cibles arrivées à échéance et envoie les alertes.

Lancement : python -m pricewatch.worker          (boucle continue)
            python -m pricewatch.worker --once   (un passage, pour un cron)
"""
from __future__ import annotations

import argparse
import time

from dotenv import load_dotenv

load_dotenv()

from pricewatch import config  # noqa: E402
from pricewatch.db import init_db, session_scope  # noqa: E402
from pricewatch.models import Target  # noqa: E402
from pricewatch.monitor import (  # noqa: E402
    accounts_to_resync, check_target, due_targets, notify_pending, sync_plan,
)


def run_once() -> None:
    with session_scope() as s:
        for account in accounts_to_resync(s):
            if sync_plan(s, account):
                print(f"[billing] {account.email} → {account.plan}")

    with session_scope() as s:
        targets = due_targets(s, limit=config.WORKER_BATCH)
        ids = [t.id for t in targets]

    # Une transaction par cible : une page en erreur n'annule pas les autres.
    for tid in ids:
        try:
            with session_scope() as s:
                target = s.get(Target, tid)
                if target is None or not target.active:
                    continue
                events = check_target(s, target)
                status = target.last_error or f"{len(events)} changement(s)"
                print(f"[check] {target.url[:80]} → {status}")
        except Exception as e:
            print(f"[check] cible {tid} : {type(e).__name__}: {e}")

    with session_scope() as s:
        n = notify_pending(s)
        if n:
            print(f"[notify] {n} événement(s) envoyé(s)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="un seul passage puis sortie")
    args = parser.parse_args()
    init_db()
    if args.once:
        run_once()
        return
    print(f"PriceWatch worker démarré (passage toutes les {config.WORKER_TICK_SECONDS} s)")
    while True:
        try:
            run_once()
        except Exception as e:
            print(f"[worker] {type(e).__name__}: {e}")
        time.sleep(config.WORKER_TICK_SECONDS)


if __name__ == "__main__":
    main()
