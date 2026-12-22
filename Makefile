# OWNER: M1. Needs: docker compose, uv, pnpm (Windows: run from Git Bash or WSL).
.PHONY: setup up down logs migrate migrate-down bootstrap seed seed-scale dev-token test test-m1 lint openapi ts-types \
        verify-m1 verify-m2 verify-m3 verify-m4 verify-all load backup psql
ROLE ?= dispatcher
setup:        ; cp -n .env.example .env || true; uv sync --all-packages; pnpm install
up:           ; docker compose up -d --build db pgbouncer redis minio migrate api consumers-m1 consumers-m2 consumers-m3 worker beat tiles
down:         ; docker compose down
logs:         ; docker compose logs -f --tail=100 api consumers-m1 worker
migrate:      ; docker compose run --rm migrate alembic upgrade heads
migrate-down: ; docker compose run --rm migrate alembic downgrade base
bootstrap:    ; docker compose exec api python /workspace/scripts/bootstrap_region.py   # real region, admin login, no data
seed:         ; docker compose exec api python /workspace/scripts/seed_synthetic.py --seed 42 --generate 2000   # uses M2 bundle when present
seed-scale:   ; docker compose exec api python /workspace/scripts/seed_synthetic.py --seed 7 --generate 10000 --evidence 300000
dev-token:    ; @uv run python scripts/dev_token.py $(ROLE)
test:         ; uv run pytest -m "not integration"
test-m1:      ; uv run pytest -m m1
lint:         ; uv run ruff check . && pnpm -r lint
openapi:      ; uv run python scripts/export_openapi.py
ts-types:     ; pnpm --filter @civictrack/contracts-ts gen
load:         ; uv run locust -f tests/load/locustfile.py --headless -u 200 -r 50 -t 2m --host http://localhost:8000
backup:       ; ./infra/backup/backup.sh
psql:         ; docker compose exec db psql -U ct civictrack
verify-m1:    ; ./scripts/verify_member.sh m1
verify-m2:    ; ./scripts/verify_member.sh m2
verify-m3:    ; ./scripts/verify_member.sh m3
verify-m4:    ; ./scripts/verify_member.sh m4
verify-all:   ; uv run pytest -m integration
