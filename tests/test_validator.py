"""Юнит-тесты валидатора архитектуры, безопасности и конфликтов с движением проекта."""

from __future__ import annotations

from pathlib import Path

import pytest

from mcp_entity_gatekeeper.config import GatekeeperConfig
from mcp_entity_gatekeeper.models import EntityDraftSpec, FieldSpec
from mcp_entity_gatekeeper.providers.sandbox import SandboxRepoProvider
from mcp_entity_gatekeeper.validator import validate_entity_spec


@pytest.fixture
async def project_state(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    cfg = GatekeeperConfig(
        mode="sandbox",
        project_root_dir=repo_root / "target_backend_example",
        sandbox_output_dir=tmp_path / "sandbox",
        expose_pr_url=False,
        github_token="",
        github_repo="",
        github_base_branch="main",
        target_base_path="",
        gitlab_token="",
        gitlab_url="",
        gitlab_project_id="",
        gitlab_base_branch="main",
    )
    provider = SandboxRepoProvider(cfg)
    return await provider.load_project_state()


def _valid_spec(**overrides) -> EntityDraftSpec:
    base = {
        "entity_name": "storage_zones",
        "domain": "warehouse",
        "title_ru": "Зоны адресного хранения",
        "description_ru": "Логические зоны внутри склада для разделения товаров по условиям хранения.",
        "fields": [
            FieldSpec(
                name="warehouse_id",
                field_type="uuid",
                foreign_key="warehouses.id",
                description="Ссылка на склад",
            ),
            FieldSpec(
                name="zone_code",
                field_type="string",
                max_length=32,
                unique=True,
                description="Код зоны внутри склада",
            ),
            FieldSpec(
                name="is_refrigerated",
                field_type="boolean",
                default_sql="false",
                description="Признак холодильной зоны",
            ),
        ],
    }
    base.update(overrides)
    return EntityDraftSpec(**base)


async def test_valid_spec_passes_with_zero_errors(project_state):
    issues = validate_entity_spec(
        _valid_spec(),
        project_state.architecture,
        project_state.entities,
        project_state.open_prs,
    )
    errors = [i for i in issues if i.severity == "error"]
    assert errors == []


async def test_rejects_path_traversal_and_reserved_words(project_state):
    spec = _valid_spec(entity_name="../evil_table")
    issues = validate_entity_spec(
        spec, project_state.architecture, project_state.entities, project_state.open_prs
    )
    assert any(i.code == "INVALID_ENTITY_NAME" for i in issues)

    reserved_spec = _valid_spec(entity_name="select")
    reserved_issues = validate_entity_spec(
        reserved_spec, project_state.architecture, project_state.entities, project_state.open_prs
    )
    assert any(i.code == "SQL_RESERVED_ENTITY_NAME" for i in reserved_issues)


async def test_rejects_manual_system_audit_fields(project_state):
    spec = _valid_spec(
        fields=[
            FieldSpec(name="id", field_type="uuid", description="Идентификатор"),
            FieldSpec(name="created_at", field_type="timestamptz", description="Дата создания"),
        ]
    )
    issues = validate_entity_spec(
        spec, project_state.architecture, project_state.entities, project_state.open_prs
    )
    codes = [i.code for i in issues]
    assert codes.count("SYSTEM_FIELD_RESERVED") == 2


async def test_rejects_float_adr_007_and_sql_injection_default(project_state):
    spec = _valid_spec(
        fields=[
            FieldSpec(
                name="total_amount",
                field_type="float",
                description="Сумма в рублях",
            ),
            FieldSpec(
                name="status_code",
                field_type="string",
                default_sql="'; DROP TABLE employees; --",
                description="Статус записи",
            ),
        ]
    )
    issues = validate_entity_spec(
        spec, project_state.architecture, project_state.entities, project_state.open_prs
    )
    codes = {i.code for i in issues}
    assert "ADR_007_FORBIDDEN_FLOAT" in codes
    assert "UNSAFE_DEFAULT_SQL" in codes


async def test_rejects_duplicate_existing_entity_and_open_pr_conflict(project_state):
    dup_existing = _valid_spec(entity_name="warehouses")
    issues_existing = validate_entity_spec(
        dup_existing, project_state.architecture, project_state.entities, project_state.open_prs
    )
    assert any(i.code == "DUPLICATE_EXISTING_ENTITY" for i in issues_existing)

    conflict_pr = _valid_spec(entity_name="return_requests", domain="orders")
    issues_pr = validate_entity_spec(
        conflict_pr, project_state.architecture, project_state.entities, project_state.open_prs
    )
    assert any(i.code == "CONFLICT_OPEN_PR" for i in issues_pr)


async def test_rejects_bad_fk_target_and_non_uuid_fk(project_state):
    spec = _valid_spec(
        fields=[
            FieldSpec(
                name="ghost_id",
                field_type="integer",
                foreign_key="nonexistent_table.id",
                description="Ссылка на несуществующую таблицу",
            ),
            FieldSpec(
                name="return_id",
                field_type="uuid",
                foreign_key="return_requests.id",
                description="Ссылка на таблицу из открытого PR",
            ),
        ]
    )
    issues = validate_entity_spec(
        spec, project_state.architecture, project_state.entities, project_state.open_prs
    )
    codes = {i.code for i in issues}
    assert "ADR_004_FK_MUST_BE_UUID" in codes
    assert "FK_TARGET_NOT_FOUND" in codes
    assert "FK_TARGET_IN_OPEN_PR" in codes
