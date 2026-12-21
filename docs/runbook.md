# Runbook (OWNER: M1)

## Start / stop
`cp .env.example .env` → `make up` → `make seed` → API at :8000/docs, tiles at :3100, MinIO console at :9001.
Prod: `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d` (API goes through PgBouncer).

## Health
- `/healthz` and `/metrics` (Prometheus; Grafana dashboard in `infra/grafana`, start it with `--profile obs`).
- Consumer lag: `redis-cli XINFO GROUPS ct.events`. The DLQ is `ct.events.dlq` (an event lands there after 5 failures).
- Outbox backlog: `SELECT count(*) FROM outbox WHERE published_at IS NULL;` (should be ~0). The m1 consumer process relays it.

## Common incidents
| Symptom | Action |
|---|---|
| Redis down | API keeps accepting writes (they wait in the outbox). After Redis returns, the relay drains the backlog in order. Nothing is lost. |
| Event in DLQ | Fix the handler, then `XADD ct.events * ...` it back. Handlers are idempotent (`processed_events`). |
| Ledger verify fails | `GET /v1/ledger/verify` gives `first_bad_seq`. Freeze writes, restore from backup, compare. The DB trigger blocks UPDATE/DELETE, so a failure means someone with superuser access changed it. |
| SLA scan not running | Check `beat` and `worker` logs. Tasks are named `ticketing.sla_scan_job` etc. |
| Photos stuck `pending` | Check the worker. `channels.process_media_job` must be able to reach MinIO. |
| Kannada text missing in stickers | The image needs `fonts-noto-core` (in the Dockerfile). |

## Backups
`make backup` (pg_dump + MinIO mirror, 14 days). Restore: see the `infra/backup/backup.sh` header. Test a restore monthly.

## Migrations
`make migrate` (`alembic upgrade heads`; each member has its own branch label). CI runs upgrade → downgrade → upgrade on PostGIS.

## Load
`make seed-scale && make load`. Targets: 200 rps ingest, p95 < 400 ms.
