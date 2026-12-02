# Distributed War Simulation Pipeline

A containerized asynchronous data-ingestion and parallel battle-simulation engine built with **Django**, **Celery**, **Redis**, and **PostgreSQL**. Designed to ingest paginated combat records, resolve soldier rankings, replay turn-by-turn fight events concurrently across worker processes, and serve live simulation results.

---

## Architecture Overview

```text
Remote API ──▶ Celery Ingestion Chain ──▶ PostgreSQL (Battle & BattleEvent)
                                                 ▲          │
Client (/simulate) ──▶ Django Web ──▶ Redis ────┴──▶ Celery Worker Pool (x8)
                         │        (Broker & Lock)
                         ▼
                   HTML Results UI
```

### Stack & Responsibilities
* **Django (`web`):** Exposes the `/simulate` endpoint, dispatches background fight replay tasks, prevents duplicate queue floods via atomic Redis cache locks, and renders simulation outcomes.
* **Celery (`celery`):** Executes paginated API ingestion chains with exponential retry backoff and fans out individual fight simulations across 8 concurrent worker processes.
* **Redis (`redis`):** Serves dual roles on isolated logical databases—broker/result backend (`DB 0`) for Celery task queues and shared cache (`DB 1`) for atomic view-level dispatch locking (`cache.add`).
* **PostgreSQL (`db`):** Replaces SQLite to eliminate database-level write contention under parallel worker load, enforcing referential integrity and uniqueness constraints across normalized fight tables.

---

## Data Model & Concurrency Design

* **`Person`:** Stores registered soldiers, drafted ranks, and access keys.
* **`Battle`:** Stores fight metadata (`fight_id`, `blue_soldier`, `red_soldier`) alongside isolated simulation state (`blue_health`, `red_health`, `winner`, `is_simulated`).
* **`BattleEvent`:** Stores normalized turn-by-turn combat actions (`turn_index`, `attacker`, `defender`, `damage`) with a composite `UniqueConstraint(fields=["battle", "turn_index"])` for idempotent writes.

### Concurrency Safeguards
1. **Isolated Fight State:** Soldier health points (`100` HP baseline) are tracked locally in worker memory and persisted per `Battle` row rather than on shared `Person` records, eliminating race conditions when the same soldier fights in parallel tasks.
2. **Atomic Ingestion & Bulk Writes:** Fight ingestion wraps `Battle` creation and `BattleEvent.objects.bulk_create(..., ignore_conflicts=True)` inside `transaction.atomic()` to prevent partial writes during retries.
3. **Cache-Backed Dispatch Guard:** `GET /simulate` acquires an atomic lock (`cache.add("simulate_dispatch_lock", ...)`) before enqueuing unsimulated battles, allowing the UI to auto-refresh progress without re-queuing active tasks.
4. **Query Optimization:** Uses `select_related("blue_soldier", "red_soldier", "winner")` and targeted `save(update_fields=[...])` calls to eliminate N+1 queries and minimize row lock duration.

---

## Pipeline Workflow

1. **Population & Drafting:** Recursive Celery tasks fetch paginated soldier batches (`next_batch`), bulk-create `Person` records, and apply drafted ranks via `bulk_update`.
2. **Event Ingestion (Fan-Out):** `fetch_fight_batch` traverses paginated `/fight/<batch_id>` endpoints and dispatches one `simulate_fight` task per fight to persist `Battle` and ordered `BattleEvent` rows.
3. **Parallel Replay (`/simulate`):** Visiting `/simulate` fans out `simulate_fight_from_db(battle_id)` across all 8 Celery workers. Each worker replays `BattleEvent` records in `turn_index` order, determines knockout or point-decision winners, and updates its own `Battle` row while the template auto-refreshes until completion.

---

## Local Setup

```bash
# 1. Build and start all services (Django, Celery, PostgreSQL, Redis)
docker compose up --build -d

# 2. Apply database migrations
docker compose exec web python manage.py migrate

# 3. Trigger initial data ingestion via Django shell
docker compose exec web python manage.py shell -c "
from test.tasks import register_people_and_find_key, download_draft_batch, fetch_fight_batch
# Enqueue ingestion tasks for your target host
"
```

Once ingestion completes, open `http://localhost:8000/simulate` to trigger parallel fight replay and view the results.
