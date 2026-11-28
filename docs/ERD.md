# Entity Relationship Diagram and Normalization

![ERD](erd.png)

The same diagram as a vector file: [`erd.svg`](erd.svg). The Mermaid version below renders directly on GitHub.

```mermaid
erDiagram
    DEPARTMENT ||--o{ USER : "has members"
    BUILDING ||--o{ RESOURCE : "houses"
    RESOURCE_CATEGORY ||--o{ RESOURCE : "classifies"
    RESOURCE ||--o{ RESERVATION : "is booked in"
    USER ||--o{ RESERVATION : "requests"
    USER ||--o{ RESERVATION : "reviews"
    RESOURCE ||--o{ EQUIPMENT_CONDITION_LOG : "is checked in"
    RESERVATION ||--o| EQUIPMENT_CONDITION_LOG : "may have"
    USER ||--o{ EQUIPMENT_CONDITION_LOG : "logs"
    RESOURCE ||--o{ MAINTENANCE_REQUEST : "needs"
    USER ||--o{ MAINTENANCE_REQUEST : "reports / is assigned"
    USER ||--o{ AUDIT_LOG : "performs"

    USER { bigint id PK
           varchar username UK
           varchar email UK
           varchar password "PBKDF2 hash"
           varchar role
           bigint department_id FK
           varchar id_number UK }
    RESOURCE { bigint id PK
               varchar name
               bigint category_id FK
               bigint building_id FK
               int capacity
               varchar asset_tag UK
               varchar status }
    RESERVATION { bigint id PK
                  bigint resource_id FK
                  bigint requester_id FK
                  bigint reviewed_by_id FK
                  timestamptz start_time
                  timestamptz end_time
                  varchar status }
```

## Why the schema is in Third Normal Form

| Normal form | How it is met |
|---|---|
| 1NF | Every column holds one atomic value. No repeating groups: a reservation is one row per slot, not a list of slots. |
| 2NF | Every table has a single-column surrogate primary key (`id`), so no non-key column can depend on part of a key. |
| 3NF | No non-key column depends on another non-key column. Building names live only in `campus_building`, category kind (room or equipment) only in `campus_resource_category`, department names only in `campus_department`. A reservation stores `resource_id`, never a copy of the resource name or building. `reviewed_by` and `requester` are foreign keys, not name strings. |

`campus_audit_log.username` is a deliberate snapshot (the account may later be deleted or renamed, and the log must still say who acted). It is an audit record, not live data, so it does not violate 3NF.

## Keys, constraints and indexes

| Table | Constraints | Indexes |
|---|---|---|
| `campus_user` | PK `id`; UNIQUE `username`, `email`, `id_number`; FK `department_id` (SET NULL) | `role` |
| `campus_department` | PK; UNIQUE `name`, `code` | |
| `campus_building` | PK; UNIQUE `name`, `code` | |
| `campus_resource_category` | PK; UNIQUE `name` | |
| `campus_resource` | PK; FK `category_id` (PROTECT), `building_id` (PROTECT); UNIQUE (`name`, `building_id`); UNIQUE `asset_tag`; CHECK `capacity >= 1` | `status`, (`category_id`, `status`) |
| `campus_reservation` | PK; FK `resource_id` (PROTECT), `requester_id` (CASCADE), `reviewed_by_id` (SET NULL); CHECK `end_time > start_time`; CHECK `attendees >= 1`; **PostgreSQL EXCLUDE constraint** `no_overlapping_active_reservations` | (`resource_id`, `start_time`, `end_time`), (`status`, `start_time`), (`requester_id`, `start_time`) |
| `campus_condition_log` | PK; FK `resource_id` (CASCADE), `reservation_id` (SET NULL, one-to-one), `logged_by_id` (SET NULL) | (`resource_id`, `-created_at`) |
| `campus_maintenance_request` | PK; FK `resource_id` (CASCADE), `reported_by_id` (CASCADE), `assigned_to_id` (SET NULL) | (`status`, `priority`), (`resource_id`, `status`) |
| `campus_audit_log` | PK; FK `user_id` (SET NULL) | `created_at`, (`action`, `-created_at`) |

## Preventing double bookings (three layers)

1. **Table constraint.** `CHECK (end_time > start_time)` rejects impossible rows.
2. **ORM query inside a transaction.** `services.create_reservation()` locks the resource row with `SELECT ... FOR UPDATE`, then runs `Reservation.objects.overlapping(...)` (`start_time < new_end AND end_time > new_start`, active statuses only). Parallel requests for one resource queue behind the lock.
3. **PostgreSQL exclusion constraint** (migration `0002`). `EXCLUDE USING gist (resource_id WITH =, tstzrange(start_time, end_time) WITH &&) WHERE (status IN ('PENDING','APPROVED'))`. Even a bug or a manual SQL insert cannot create an overlap. On SQLite and MySQL this layer is skipped and layers 1 and 2 protect the data.

Back-to-back bookings (one ends at 11:00, the next starts at 11:00) are allowed because the range is half-open.
