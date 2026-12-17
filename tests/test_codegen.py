"""Юнит-тесты детерминированной кодогенерации (SQLAlchemy 2.0, PostgreSQL SQL, YAML-паспорт, Mermaid ER)."""

from __future__ import annotations

import ast

import yaml

from mcp_entity_gatekeeper.codegen import (
    build_pr_artifacts,
    render_entity_passport_yaml,
    render_mermaid_er,
    render_pr_body,
    render_sql_migration,
    render_sqlalchemy_model,
)
from mcp_entity_gatekeeper.models import EntityDraftSpec, FieldSpec


def _sample_spec() -> EntityDraftSpec:
    return EntityDraftSpec(
        entity_name="loyalty_accounts",
        domain="loyalty",
        title_ru="Бонусные счета клиентов",
        description_ru="Счета участников программы лояльности с балансом баллов и куратором.",
        requested_by="Аналитик отдела лояльности",
        business_justification="Задача Спринта 18",
        fields=[
            FieldSpec(
                name="customer_external_id",
                field_type="string",
                max_length=64,
                unique=True,
                indexed=True,
                description="Идентификатор клиента в CRM ('внешний')",
            ),
            FieldSpec(
                name="points_balance",
                field_type="bigint",
                default_sql="0",
                description="Баланс бонусных баллов",
            ),
            FieldSpec(
                name="total_spent_amount",
                field_type="decimal",
                default_sql="0.00",
                description="Общая сумма покупок",
            ),
            FieldSpec(
                name="assigned_manager_id",
                field_type="uuid",
                nullable=True,
                foreign_key="employees.id",
                description="Ответственный менеджер",
            ),
        ],
    )


def test_sqlalchemy_model_is_valid_python_ast():
    code = render_sqlalchemy_model(_sample_spec())
    tree = ast.parse(code)
    class_names = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
    assert "LoyaltyAccount" in class_names
    assert "__tablename__ = 'loyalty_accounts'" in code
    assert "ForeignKey('employees.id', ondelete='RESTRICT')" in code
    assert "Numeric(14, 2)" in code


def test_sql_migration_has_constraints_and_escaped_comments():
    sql = render_sql_migration(_sample_spec(), revision_id="20261217_120000")
    assert "BEGIN;" in sql and "COMMIT;" in sql
    assert "CREATE TABLE loyalty_accounts (" in sql
    assert "REFERENCES employees(id) ON DELETE RESTRICT" in sql
    assert "points_balance BIGINT NOT NULL DEFAULT 0" in sql
    assert "''внешний''" in sql  # проверка экранирования одинарных кавычек в SQL COMMENT


def test_passport_yaml_and_mermaid_and_pr_artifacts():
    spec = _sample_spec()
    passport_raw = render_entity_passport_yaml(spec)
    parsed = yaml.safe_load(passport_raw)
    assert parsed["entity_name"] == "loyalty_accounts"
    assert parsed["domain"] == "loyalty"
    assert len(parsed["fields"]) == 4

    er = render_mermaid_er(spec, {"employees": {"fields": [{"name": "email", "field_type": "string"}]}})
    assert "erDiagram" in er
    assert 'employees ||--o{ loyalty_accounts : "assigned_manager_id"' in er

    artifacts = build_pr_artifacts(spec, base_path="target_backend_example", timestamp_slug="20261217_120000")
    assert set(artifacts.keys()) == {
        "target_backend_example/src/db/models/loyalty/loyalty_accounts.py",
        "target_backend_example/migrations/versions/20261217_120000_create_loyalty_accounts.sql",
        "target_backend_example/project_map/entities/loyalty_accounts.yaml",
    }

    body = render_pr_body(spec, artifacts, er, [])
    assert "loyalty.loyalty_accounts" in body
    assert "```mermaid" in body
