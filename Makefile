-include .env
export

OLLAMA_MODEL ?= qwen2.5-coder:3b
SAMPLE ?= 01-payroll
TARGET ?= python
MODE ?= expressions
BENCH_MODELS ?= qwen2.5-coder:3b,qwen2.5-coder:1.5b,llama3.2:3b
BENCH_MODES ?= paragraphs,expressions
BENCH_RUNS ?= 3
BENCH_UNLOAD ?= llama3.2:3b
BENCH_ID ?=
SAMPLES := $(sort $(notdir $(wildcard samples/[0-9]*)))
ENGINE := uv run --project engine
# First recipe line of a target that needs an existing benchmark.
REQUIRE_BENCH_ID = @test -n "$(BENCH_ID)" || { echo "BENCH_ID is missing: make $@ BENCH_ID=<id>, the id after bench- in .work/" >&2; exit 2; }
# PHP tools run in the app container (PHP 8.3), as the host user so files stay theirs.
APP := docker compose run --rm -T --user $(shell id -u):$(shell id -g) -e HOME=/tmp -e COMPOSER_HOME=/tmp/composer app

.PHONY: up down build pull-model poc poc-all explain explain-all worker app-install migrate import-samples test test-engine test-app lint lint-engine lint-app format bench bench-summary bench-import help

up:            ## start Ollama, PostgreSQL, Redis and the web app (http://127.0.0.1:8080)
	docker compose up -d

down:          ## stop and remove the containers (data volumes are kept)
	docker compose down

build:         ## build the sandbox images and the app image
	docker compose --profile sandbox build
	docker compose build app engine-api

pull-model:    ## download $(OLLAMA_MODEL) into the Ollama container
	docker compose exec ollama ollama pull $(OLLAMA_MODEL)

poc:           ## translate and check one sample: make poc SAMPLE=02-savings TARGET=php [MODE=paragraphs|program]
	$(ENGINE) python engine/poc.py --target $(TARGET) --mode $(MODE) samples/$(SAMPLE)

poc-all:       ## run the proof of concept on every sample, keep going on failure
	@status=0; for s in $(SAMPLES); do \
		$(ENGINE) python engine/poc.py --target $(TARGET) --mode $(MODE) samples/$$s || status=1; echo; \
	done; exit $$status

explain:       ## explain one sample in plain language: make explain SAMPLE=03-invoice
	$(ENGINE) python engine/explain.py samples/$(SAMPLE)

explain-all:   ## explain every sample, keep going on failure
	@status=0; for s in $(SAMPLES); do \
		$(ENGINE) python engine/explain.py samples/$$s || status=1; echo; \
	done; exit $$status

worker:        ## run queued jobs from the web app (on the host; Ctrl+C stops after the current job)
	$(ENGINE) python -m engine.jobs.worker

app-install:   ## composer install for the web app
	$(APP) composer install --no-interaction --no-progress

migrate:       ## apply pending SQL migrations (app/migrations)
	$(APP) php bin/migrate.php

import-samples:  ## load the samples into the "Demo samples" project (safe to run again)
	docker compose run --rm -T --user $(shell id -u):$(shell id -g) -e APP_PORT=$${APP_PORT:-8080} \
		-v "$(CURDIR)/samples:/samples:ro" app php bin/import-samples.php /samples

test: test-engine test-app   ## pytest (engine) + phpunit (app)

test-engine:   ## pytest (engine) only
	cd engine && uv run pytest

test-app:      ## phpunit (app, in the app container) only
	$(APP) vendor/bin/phpunit

lint: lint-engine lint-app   ## ruff + mypy (engine), php-cs-fixer + phpstan (app)

lint-engine:   ## ruff + mypy (engine) only
	cd engine && uv run ruff check . && uv run ruff format --check . && uv run mypy

lint-app:      ## php-cs-fixer + phpstan (app, in the app container) only
	$(APP) vendor/bin/php-cs-fixer check --diff --show-progress=none
	$(APP) vendor/bin/phpstan analyse --no-progress --memory-limit=512M

format:        ## fix formatting: ruff (engine), php-cs-fixer (app)
	cd engine && uv run ruff format . && uv run ruff check --fix .
	$(APP) vendor/bin/php-cs-fixer fix

bench:         ## benchmark models: make bench [BENCH_MODELS=a,b] [BENCH_MODES=paragraphs,expressions] [BENCH_RUNS=3] [BENCH_ID=id to resume]
	$(ENGINE) python engine/bench.py --models $(BENCH_MODELS) --modes $(BENCH_MODES) --runs $(BENCH_RUNS) $(if $(BENCH_UNLOAD),--unload-models $(BENCH_UNLOAD)) $(if $(BENCH_ID),--id $(BENCH_ID))

bench-summary: ## write summary.md of a stopped benchmark: make bench-summary BENCH_ID=...
	$(REQUIRE_BENCH_ID)
	$(ENGINE) python engine/bench.py --summary --id $(BENCH_ID)

bench-import:  ## load a benchmark into PostgreSQL (again): make bench-import BENCH_ID=...
	$(REQUIRE_BENCH_ID)
	$(ENGINE) python engine/bench.py --import --id $(BENCH_ID)

help:          ## list the make targets with their description
	@grep -E '^[a-zA-Z_-]+:.*## ' $(firstword $(MAKEFILE_LIST)) | \
		awk 'BEGIN { FS = ":.*## " } { printf "  %-15s %s\n", $$1, $$2 }'
