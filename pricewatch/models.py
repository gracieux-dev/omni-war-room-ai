"""Schéma de la base : comptes, cibles surveillées, relevés et événements."""
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(20), default="free")
    alert_email: Mapped[str | None] = mapped_column(String(320))
    slack_webhook: Mapped[str | None] = mapped_column(String(500))
    min_change_pct: Mapped[float] = mapped_column(Float, default=1.0)
    plan_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    targets: Mapped[list["Target"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class Target(Base):
    __tablename__ = "targets"
    __table_args__ = (UniqueConstraint("account_id", "url"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    url: Mapped[str] = mapped_column(String(2000))
    label: Mapped[str | None] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped[Account] = relationship(back_populates="targets")
    snapshots: Mapped[list["Snapshot"]] = relationship(
        back_populates="target", cascade="all, delete-orphan", order_by="Snapshot.fetched_at"
    )
    events: Mapped[list["Event"]] = relationship(
        back_populates="target", cascade="all, delete-orphan", order_by="Event.created_at"
    )


class Snapshot(Base):
    """Un relevé : ce que la page affichait à un instant donné."""
    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("targets.id"), index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    title: Mapped[str | None] = mapped_column(String(500))
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None] = mapped_column(String(8))
    in_stock: Mapped[bool | None] = mapped_column(Boolean)
    promo: Mapped[str | None] = mapped_column(String(500))
    method: Mapped[str] = mapped_column(String(20))  # jsonld | meta | llm
    via: Mapped[str] = mapped_column(String(20))     # direct | brightdata

    target: Mapped[Target] = relationship(back_populates="snapshots")


class Event(Base):
    """Un changement détecté entre deux relevés."""
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("targets.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    old_value: Mapped[str | None] = mapped_column(String(200))
    new_value: Mapped[str | None] = mapped_column(String(200))
    pct_change: Mapped[float | None] = mapped_column(Float)
    message: Mapped[str] = mapped_column(Text)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)

    target: Mapped[Target] = relationship(back_populates="events")
