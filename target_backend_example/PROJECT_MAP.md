# Карта проекта: НеоМаркет Логистика (ERP / WMS Core) (`neomarket-core`)

> **Автогенерируемый безопасный слепок проекта** (`scripts/sync_project_map.py`).  
> Карта проекта содержит ТОЛЬКО безопасные метаданные схемы БД, доменов и текущих задач (0 строк секретов, токенов, персональных данных клиентов и бизнес-логики сервисов).

## 1. Паспорт и стек

Внутренняя операционная платформа ритейл-компании для управления каталогом товаров, складскими остатками, заказами, возвратами, доставкой и программой лояльности.

- **СУБД:** PostgreSQL 16
- **Бэкенд / ORM:** Python 3.12 + SQLAlchemy 2.0 (async)
- **Миграции:** SQL / Alembic (транзакционные миграции)

## 2. Домены проекта (Bounded Contexts)

| Код домена | Название | Зона ответственности |
| :--- | :--- | :--- |
| `users` | Сотрудники и оргструктура | Сотрудники компании, роли доступа, ответственные менеджеры. |
| `catalog` | Каталог товаров | Товарная матрица, категории, артикулы SKU и базовые цены. |
| `warehouse` | Складской учёт (WMS) | Склады, зоны и ячейки хранения, остатки, резервы, инвентаризации. |
| `orders` | Заказы и возвраты | Заказы клиентов, статусы исполнения, претензии и заявки на возврат. |
| `loyalty` | Программа лояльности | Бонусные счета, уровни клиентов, начисления и списания баллов, промокоды. |
| `logistics` | Логистика и доставка | Маршрутные листы, курьерские смены, отгрузки и трекинг доставок. |

## 3. Архитектурные правила (ADR) и системные поля

Каждая таблица автоматически получает системные поля (указывать их вручную **не нужно**):

- `id` (`UUID PRIMARY KEY DEFAULT gen_random_uuid()`) — Уникальный системный идентификатор записи (добавляется автоматически)
- `created_at` (`TIMESTAMPTZ NOT NULL DEFAULT NOW()`) — Время создания записи в UTC (добавляется автоматически)
- `updated_at` (`TIMESTAMPTZ NOT NULL DEFAULT NOW()`) — Время последнего обновления записи в UTC (добавляется автоматически)

- **ADR-001 — Именование таблиц и колонок:** Имена таблиц — английский snake_case во множественном числе (например, loyalty_accounts, storage_zones). Имена колонок — строгий snake_case без зарезервированных слов SQL.
- **ADR-004 — Единый стандарт первичных и внешних ключей:** Первичный ключ всех сущностей — UUID (поле id добавляется автоматически). Все внешние ключи (foreign_key) должны иметь тип uuid и ссылаться на <table_name>.id.
- **ADR-007 — Запрет float для денег и балансов:** Денежные суммы, цены, скидки, возвраты и балансы (price, amount, balance, cost, total, sum, fee, refund) строго запрещено хранить в float/double. Используйте decimal (NUMERIC(14,2)) или bigint (в копейках/баллах).
- **ADR-011 — Обязательная русская документация и декларативный PR:** Каждая новая сущность создаётся исключительно через декларативный PR с бизнес-описанием таблицы и каждого поля на русском языке (попадает в SQL COMMENT ON и в Карту проекта).

## 4. Текущее движение проекта (Project Pulse)

- **Текущий спринт:** Спринт 18 (15.12.2026 — 29.12.2026)
- **Фокус команды:** Запуск модуля программы лояльности (loyalty), автоматизация возвратов и адресного хранения на складах
- **Ограничения / Freeze:** Изменение существующих таблиц домена catalog заморожено до релиза 29.12.2026; создание новых таблиц в доменах loyalty, warehouse, orders и logistics открыто.

### Открытые PR на сущности (In-Flight)

| Заявка | Сущность | Домен | Статус | Описание |
| :--- | :--- | :--- | :--- | :--- |
| `ENTITY-PR-44` | `return_requests` | `orders` | `in_review` | Заявки клиентов на возврат товаров (ожидает аппрува тимлида БД) |

### Ближайший Roadmap сущностей

- `loyalty.loyalty_accounts` — Бонусные счета клиентов с уровнем, балансом баллов и ответственным менеджером
- `loyalty.loyalty_transactions` — Журнал начислений и списаний бонусных баллов по заказам
- `warehouse.storage_zones` — Зоны адресного хранения внутри склада (холодильник, крупногабарит, быстрая сборка)
- `logistics.delivery_routes` — Маршрутные листы доставки заказов со склада клиентам

## 5. Реестр существующих сущностей БД

| Таблица | Домен | Название | Связи (FK) |
| :--- | :--- | :--- | :--- |
| `categories` | `catalog` | Категории товаров | `parent_category_id -> categories.id` |
| `products` | `catalog` | Товары (SKU) | `category_id -> categories.id` |
| `customer_orders` | `orders` | Заказы клиентов | `warehouse_id -> warehouses.id` |
| `employees` | `users` | Сотрудники компании | — |
| `inventory_stocks` | `warehouse` | Складские остатки | `warehouse_id -> warehouses.id`, `product_id -> products.id` |
| `warehouses` | `warehouse` | Склады | `manager_id -> employees.id` |

## 6. Актуальная ER-диаграмма

```mermaid
erDiagram
    categories {
        uuid id PK
        string slug UK
        string title
        uuid parent_category_id FK
    }
    customer_orders {
        uuid id PK
        string order_number UK
        string customer_external_id
        uuid warehouse_id FK
        decimal total_amount
        string status_code
    }
    employees {
        uuid id PK
        string email UK
        string full_name
        string role_code
        boolean is_active
    }
    inventory_stocks {
        uuid id PK
        uuid warehouse_id FK
        uuid product_id FK
        integer quantity
        integer reserved_quantity
    }
    products {
        uuid id PK
        string sku UK
        string title
        uuid category_id FK
        decimal unit_price
        boolean is_archived
    }
    warehouses {
        uuid id PK
        string code UK
        string title
        string city
        uuid manager_id FK
        boolean is_active
    }
    categories ||--o{ categories : "parent_category_id"
    warehouses ||--o{ customer_orders : "warehouse_id"
    warehouses ||--o{ inventory_stocks : "warehouse_id"
    products ||--o{ inventory_stocks : "product_id"
    categories ||--o{ products : "category_id"
    employees ||--o{ warehouses : "manager_id"
```
