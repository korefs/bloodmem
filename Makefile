export PATH := $(HOME)/.blood/bin:$(PATH)

BLOOD := ./scripts/blood 0.0.30

PREFIX ?= $(HOME)/.local

.PHONY: install
install: build
	install -d "$(DESTDIR)$(PREFIX)/bin"
	install -m 755 bin/bloodmem "$(DESTDIR)$(PREFIX)/bin/bloodmem"

.PHONY: build test consistency probe verify
build:
	mkdir -p bin
	$(BLOOD) build cli.main -o bin/bloodmem

test: build
	$(BLOOD) check
	$(BLOOD) lint
	$(BLOOD) test
	python3 tests/integration.py
	python3 tests/harness.py
	python3 tests/embedding_service.py
	./tests/runtime.sh

consistency: build
	python3 tests/consistency.py

probe:
	cd tests/probe && ../../scripts/blood 0.0.30 run

verify: test consistency probe

.PHONY: eval eval-vectors eval-multilingual eval-observer eval-public eval-prompts clients
clients: build
	python3 tests/clients.py --continuity
eval: build
	python3 tests/retrieval.py --check
	python3 tests/continuity.py
	python3 tests/continuity.py --brief
eval-vectors: build
	python3 tests/retrieval.py --check --vectors
	python3 tests/continuity.py --vectors
eval-multilingual: build
	python3 tests/multilingual.py --vectors --check
eval-observer: build
	python3 tests/observer.py
	python3 tests/continuity.py --model
	python3 tests/retrieval.py --check --selector
eval-public: build
	python3 tests/public_retrieval.py --vectors --check
eval-prompts: build
	python3 tests/prompt_retrieval.py --check
	python3 tests/prompt_retrieval.py --pooled --check

.PHONY: cloud cloud-test
cloud:
	./scripts/build-cloud

cloud-test: cloud
	npm test
	npm run check

.PHONY: ax demo
ax:
	./integrations/ax.sh
demo:
	./integrations/ax.sh demo
