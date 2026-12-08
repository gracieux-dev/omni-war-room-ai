"""Formules d'abonnement et réglages lus dans l'environnement."""
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    price_eur: int
    max_targets: int
    interval_minutes: int

    @property
    def interval_label(self) -> str:
        hours = self.interval_minutes // 60
        return "toutes les 24 h" if hours == 24 else f"toutes les {hours} h"


# Les intervalles sont choisis pour que le coût Bright Data reste sous le prix
# de la formule même si chaque relevé passe par Bright Data (voir README).
PLANS: dict[str, Plan] = {
    "free":    Plan("free",    "Gratuit", 0,  max_targets=3,   interval_minutes=24 * 60),
    "starter": Plan("starter", "Starter", 29, max_targets=25,  interval_minutes=6 * 60),
    "pro":     Plan("pro",     "Pro",     79, max_targets=100, interval_minutes=3 * 60),
}


def plan_for(key: str | None) -> Plan:
    return PLANS.get(key or "free", PLANS["free"])


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


_ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = env("DATABASE_URL", f"sqlite:///{(_ROOT / 'data' / 'pricewatch.db').as_posix()}")

# Fuseau horaire d'affichage des dates (les dates sont stockées en UTC).
TIMEZONE = env("PRICEWATCH_TIMEZONE", "Europe/Paris")

# Seuil par défaut, en %, sous lequel une variation de prix ne déclenche pas d'alerte.
DEFAULT_MIN_CHANGE_PCT = 1.0

# Nombre maximum de cibles vérifiées par passage du worker.
WORKER_BATCH = int(env("PRICEWATCH_WORKER_BATCH", "50"))
WORKER_TICK_SECONDS = int(env("PRICEWATCH_WORKER_TICK", "60"))
