-include .env
export

OLLAMA_MODEL ?= qwen2.5-coder:3b
SAMPLE ?= 01-payroll
TARGET ?= python
MODE ?= paragraphs
SAMPLES := $(sort $(notdir $(wildcard samples/[0-9]*)))
ENGINE := uv run --project engine

.PHONY: up down build pull-model poc poc-all explain explain-all test lint format bench

up:            ## start Ollama
	docker compose up -d

down:
	docker compose down

build:         ## build the sandbox images
	docker compose --profile sandbox build

pull-model:    ## download $(OLLAMA_MODEL) into the Ollama container
	docker compose exec ollama ollama pull $(OLLAMA_MODEL)

poc:           ## translate and check one sample: make poc SAMPLE=02-savings TARGET=php [MODE=program]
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

test:          ## pytest (engine); phpunit joins when app/ exists
	cd engine && uv run pytest

lint:          ## ruff + mypy (engine); php-cs-fixer + phpstan join when app/ exists
	cd engine && uv run ruff check . && uv run ruff format --check . && uv run mypy

format:
	cd engine && uv run ruff format . && uv run ruff check --fix .

bench:
	@echo "The benchmark runner comes in Phase 4." && exit 1
