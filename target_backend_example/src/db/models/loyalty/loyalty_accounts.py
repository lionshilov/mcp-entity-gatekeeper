"""SQLAlchemy 2.0 модель сущности `loyalty.loyalty_accounts` (Бонусные счета клиентов).

Сгенерировано детерминированным генератором MCP Entity Gatekeeper.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Базовый класс ORM (в реальном проекте импортируется из `src.db.base`)."""


class LoyaltyAccount(Base):
    'Счета участников программы лояльности с текущим уровнем, балансом баллов, накопленной суммой покупок и ответственным менеджером.'

    __tablename__ = 'loyalty_accounts'
    __table_args__ = {
        'comment': 'Бонусные счета клиентов',
    }

    # Системные поля аудита (ADR-004)
    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        comment='Уникальный системный идентификатор записи',
    )

    # Бизнес-поля сущности
    customer_external_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        comment='Внешний идентификатор клиента из изолированного контура CRM',
    )
    card_number: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        unique=True,
        index=True,
        comment='Публичный номер виртуальной карты лояльности',
    )
    tier_code: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
        server_default=text("'bronze'"),
        comment='Текущий уровень участия в программе (bronze, silver, gold, platinum)',
    )
    points_balance: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=text('0'),
        comment='Текущий баланс бонусных баллов клиента (ADR-007)',
    )
    total_spent_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        nullable=False,
        server_default=text('0.00'),
        comment='Накопленная сумма подтверждённых покупок в рублях (NUMERIC(14,2), ADR-007)',
    )
    assigned_manager_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey('employees.id', ondelete='RESTRICT'),
        nullable=True,
        index=True,
        comment='Персональный менеджер VIP-клиента (ссылка на employees.id)',
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text('true'),
        comment='Признак активности бонусного счёта',
    )

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment='Время создания записи (UTC)',
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        comment='Время последнего обновления записи (UTC)',
    )
