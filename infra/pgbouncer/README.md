# PgBouncer (OWNER: M1)
Runs as the `pgbouncer` compose service (transaction pooling, port 6432 on the host, 5432 inside the network).
- The API uses it in prod (`docker-compose.prod.yml`). The app turns off asyncpg's prepared-statement cache
  automatically when the URL points at PgBouncer (`app/core/db.py`).
- Migrations, `REFRESH MATERIALIZED VIEW CONCURRENTLY`, advisory locks used by the ledger are all transaction-scoped,
  so they are safe in transaction pooling mode. Session-level features (LISTEN/NOTIFY, session advisory locks)
  must not be added without moving that client to a direct connection.
- Read replica: point read-only routes at a second URL when needed; every dashboard query is a SELECT on an MV.
