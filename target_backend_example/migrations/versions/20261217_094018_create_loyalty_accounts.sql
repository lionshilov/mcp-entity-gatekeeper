-- Revision: 20261217_094018
-- Domain: loyalty
-- Entity: loyalty_accounts (Бонусные счета клиентов)
-- Requested-By: Аналитик программы лояльности (через локальную Llama + MCP Gatekeeper)
-- Generated-By: MCP Entity Gatekeeper (deterministic SQL template)
-- DOWNGRADE: DROP TABLE IF EXISTS loyalty_accounts;

BEGIN;

CREATE TABLE loyalty_accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_external_id VARCHAR(64) NOT NULL UNIQUE,
    card_number VARCHAR(32) NOT NULL UNIQUE,
    tier_code VARCHAR(32) NOT NULL DEFAULT 'bronze',
    points_balance BIGINT NOT NULL DEFAULT 0,
    total_spent_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    assigned_manager_id UUID REFERENCES employees(id) ON DELETE RESTRICT,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_loyalty_accounts_tier_code ON loyalty_accounts (tier_code);
CREATE INDEX idx_loyalty_accounts_assigned_manager_id ON loyalty_accounts (assigned_manager_id);

COMMENT ON TABLE loyalty_accounts IS 'Бонусные счета клиентов — Счета участников программы лояльности с текущим уровнем, балансом баллов, накопленной суммой покупок и ответственным менеджером.';
COMMENT ON COLUMN loyalty_accounts.id IS 'Уникальный системный идентификатор записи (ADR-004)';
COMMENT ON COLUMN loyalty_accounts.customer_external_id IS 'Внешний идентификатор клиента из изолированного контура CRM';
COMMENT ON COLUMN loyalty_accounts.card_number IS 'Публичный номер виртуальной карты лояльности';
COMMENT ON COLUMN loyalty_accounts.tier_code IS 'Текущий уровень участия в программе (bronze, silver, gold, platinum)';
COMMENT ON COLUMN loyalty_accounts.points_balance IS 'Текущий баланс бонусных баллов клиента (ADR-007)';
COMMENT ON COLUMN loyalty_accounts.total_spent_amount IS 'Накопленная сумма подтверждённых покупок в рублях (NUMERIC(14,2), ADR-007)';
COMMENT ON COLUMN loyalty_accounts.assigned_manager_id IS 'Персональный менеджер VIP-клиента (ссылка на employees.id)';
COMMENT ON COLUMN loyalty_accounts.is_active IS 'Признак активности бонусного счёта';
COMMENT ON COLUMN loyalty_accounts.created_at IS 'Время создания записи (UTC)';
COMMENT ON COLUMN loyalty_accounts.updated_at IS 'Время последнего обновления записи (UTC)';

COMMIT;
