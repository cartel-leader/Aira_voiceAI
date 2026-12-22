PY = .venv/bin/python
.PHONY: setup check build run cloud test-call

MODE ?= rehearsal

.PHONY: demo
demo:
	@uv sync --locked --quiet
	@$(PY) -m scripts.demo "$(MODE)"

.PHONY: share-demo
share-demo: build
	@$(PY) -m scripts.share_demo

setup:
	uv sync --locked
	npm --prefix web ci --no-audit --no-fund
	sh scripts/install-livekit.sh
	$(PY) -m aira.audio

check:
	.venv/bin/ruff check aira scripts tests
	$(PY) -m pytest -q
	$(MAKE) build

build:
	npm --prefix web run build

run: build
	$(PY) scripts/run.py

cloud: build
	$(PY) scripts/run.py --cloud

test-call:
	npm --prefix web run test:call

.PHONY: rehearsal live
rehearsal: build
	$(PY) scripts/run.py --pipeline rehearsal

live: build
	$(PY) scripts/run.py --pipeline live --llm $(or $(LLM),sarvam)

.PHONY: test-rehearsal test-live vad
test-rehearsal:
	cd web && node test-conversation.mjs

test-live:
	cd web && node test-conversation.mjs --live

vad:
	$(PY) -m scripts.vad_check

.PHONY: test-interrupt
test-interrupt:
	cd web && node test-conversation.mjs --interrupt

.PHONY: lab demo-lab
lab: build
	$(PY) scripts/run.py --pipeline live --lab --llm $(or $(LLM),sarvam)

demo-lab:
	$(PY) -m scripts.lab_demo

.PHONY: benchmark-live benchmark-stt benchmark-digits record-prompts
BENCH_TLS = SSL_CERT_FILE="$${SSL_CERT_FILE:-$$($(PY) -m certifi)}"
benchmark-live:
	$(BENCH_TLS) $(PY) -m scripts.bench_audio --live

benchmark-stt:
	$(BENCH_TLS) $(PY) -m scripts.bench_audio --suite

benchmark-digits:
	$(BENCH_TLS) $(PY) -m scripts.bench_audio --digits

record-prompts:
	$(PY) -m scripts.bench_audio --record $(or $(SPLIT),dev)

.PHONY: benchmark benchmark-fast
benchmark: build
	$(PY) -m scripts.bench_report --browser

benchmark-fast:
	$(PY) -m scripts.bench_report

.PHONY: human-check benchmark-repair
human-check:
	$(PY) -m scripts.bench_audio --check-recordings

benchmark-repair:
	$(BENCH_TLS) $(PY) -m scripts.bench_audio --repair
