.PHONY: venv test run status docker-build docker-run clean

# Creates .env from .env.example. Never overwrites an existing .env: it holds
# your secrets, and a careless `make setup` must not erase them.
# docker compose reads that .env by itself, since it sits next to the compose.
# The inference network is shared by the three gateways and declared as external
# in all three composes -- external precisely so that none of the stacks owns
# it: any one can come up first, and taking one down does not take the network
# with it. The price is that it must exist before the first `up`, and compose
# only says "network declared as external, but could not be found".
inference-network:
	@docker network inspect rtk-inference-net >/dev/null 2>&1 \
		|| docker network create rtk-inference-net >/dev/null \
		&& echo "network rtk-inference-net ready."

# legacy-name: the old target still works
rede-de-inferencia: inference-network

setup: inference-network
	@if [ -f .env ]; then \
		echo ".env already exists — preserved."; \
	else \
		cp .env.example .env; \
		echo ".env created from .env.example."; \
	fi
	@echo ""
	@echo "Fill in these in .env before bringing up the stack:"
	@grep -nE '^[A-Z_]+=$$' .env | sed 's/^/   line /' || echo "   (nothing required left blank)"
	@echo ""
	@echo "The dashboard uses DASHBOARD_USER and DASHBOARD_PASSWORD. With no password set,"
	@echo "the first sign-in uses the recovery credential generated at boot."


VENV ?= .venv
PYTHON ?= $(shell which $(VENV)/bin/python3 2>/dev/null || which python3)

venv:
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install --upgrade pip
	$(VENV)/bin/pip install -e .

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -p "test_*.py"

run:
	PYTHONPATH=src $(PYTHON) -m litellm_rtksync.cli --daemon

status:
	PYTHONPATH=src $(PYTHON) -m litellm_rtksync.cli --status

docker-build:
	docker build -t litellmrtksync:latest -t ghcr.io/pathbit/litellmrtksync:latest .

# 9093 is this dashboard's host port (9091 belongs to 9RTKSync, 9092 to
# OmniRTKSync). Publishing on 9092 took the sibling's port and showed this
# dashboard at the address the documentation assigns to the other product.
# Comment OUTSIDE the recipe: a line starting with # inside a target goes to the
# shell and shows up in the output.
docker-run:
	docker run --rm -it --name litellmrtk-sync -p 127.0.0.1:9093:9090 litellmrtksync:latest

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
