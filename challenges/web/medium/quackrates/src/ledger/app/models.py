"""SQLAlchemy 2.x mappings for the challenge database.

Mirrors the schema created by ``src/db/10-schema.sql``. Column names/types are
pinned — the service never runs DDL; the schema/seed are owned by ``src/db``.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Account(Base):
    # Customer and operator accounts. Currency is immutable per ADR-0001.
    __tablename__ = "accounts"
    __table_args__ = {"schema": "ledger"}

    account_id: Mapped[str] = mapped_column(Text, primary_key=True)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    is_bank: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    eligible_originator: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    display_name: Mapped[Optional[str]] = mapped_column(Text)


class Settlement(Base):
    # Submitted settlement files. status: ACCEPTED | REJECTED
    __tablename__ = "settlements"
    __table_args__ = {"schema": "ledger"}

    settlement_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True
    )
    originator: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    file_date: Mapped[Optional[str]] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)


class SettlementLineVerdict(Base):
    # GET /:id projection = NOT ground truth (verdict array per file line).
    __tablename__ = "settlement_line_verdicts"
    __table_args__ = {"schema": "ledger"}

    settlement_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("ledger.settlements.settlement_id"),
        primary_key=True,
    )
    line_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text)


class Movement(Base):
    # PUBLIC ground truth: the posted movements.
    __tablename__ = "movements"
    __table_args__ = {"schema": "ledger"}

    movement_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True
    )
    settlement_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    debit_account: Mapped[str] = mapped_column(Text, nullable=False)
    credit_account: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    memo: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FxAnnotationTemplate(Base):
    # Fixed, non-player-owned annotation texts (reserve path reads via the
    # raw SQLi sink, ADR-0006; ordinary path reads parameterized).
    __tablename__ = "fx_annotation_templates"
    __table_args__ = {"schema": "ledger"}

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    annotation: Mapped[str] = mapped_column(Text, nullable=False)


class FxOrdinaryAnnotation(Base):
    # Ordinary (safe, parameterized) annotator target. NEVER shared.
    __tablename__ = "fx_ordinary_annotations"
    __table_args__ = {"schema": "ledger"}

    annotation_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True
    )
    movement_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    annotation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RateAnnotation(Base):
    # shared.rate_annotations — downstream QuackRates feed (XSS sink).
    # Declared for completeness/reads; the ONLY ledger writer of this table
    # is the intentional raw-SQL reserve-annotation sink (app.annotate),
    # so there is deliberately no ORM insert path and NO FK on movement_id.
    __tablename__ = "rate_annotations"
    __table_args__ = {"schema": "shared"}

    annotation_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True
    )
    movement_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    annotation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
