.PHONY: setup up down seed test verify-m1 verify-m2 verify-m3 verify-m4 verify-all openapi ts-types lint
setup:      ; cp -n .env.example .env; uv sync --all-packages; pnpm install
up:         ; docker compose up -d db redis minio api tiles
down:       ; docker compose down
seed:       ; uv run python scripts/seed_synthetic.py --seed 42     # OWNER M1 (loader), data from M2 (ct_synth)
test:       ; uv run pytest -m "not integration"
lint:       ; uv run ruff check . && pnpm -r lint
openapi:    ; uv run python scripts/export_openapi.py
ts-types:   ; pnpm --filter @civictrack/contracts-ts gen
verify-m1:  ; ./scripts/verify_member.sh m1
verify-m2:  ; ./scripts/verify_member.sh m2
verify-m3:  ; ./scripts/verify_member.sh m3
verify-m4:  ; ./scripts/verify_member.sh m4
verify-all: ; uv run pytest -m integration
