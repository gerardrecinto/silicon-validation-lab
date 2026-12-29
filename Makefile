# make demo   build and run everything in Docker, then open http://127.0.0.1:8096
# make test   unit and scheduler tests on a throwaway Postgres
DB = postgresql://postgres:test@127.0.0.1:55432/postgres
PY = .venv/bin/python

.env:
	@printf 'LAB_TOKEN=%s\nPOSTGRES_PASSWORD=%s\nWEB_PORT=8096\n' $$(openssl rand -hex 24) $$(openssl rand -hex 16) > .env
	@echo "wrote .env"

.venv:
	python3 -m venv .venv && .venv/bin/pip install -q -r requirements-dev.txt

demo: .env
	docker compose up -d --build --wait
	docker compose run --rm --build agent
	@. ./.env; echo "dashboard: http://127.0.0.1:$$WEB_PORT   stop: make down"

down:
	docker compose down -v

test: .venv
	@docker rm -f svl-pg >/dev/null 2>&1 || true
	docker run -d --rm --name svl-pg -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:17-alpine >/dev/null
	until docker exec svl-pg pg_isready -q -h 127.0.0.1; do sleep 1; done
	TEST_DATABASE_URL=$(DB) $(PY) -m pytest -q; rc=$$?; docker rm -f svl-pg >/dev/null; exit $$rc

.PHONY: demo down test
