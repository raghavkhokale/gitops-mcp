# p1as-mcp — developer Makefile
#
# Convenience wrappers around pip + pytest + ruff/black/isort. No pipenv.
#
# First-time setup:   make dev-install
# Run tests:          make test
# Format code:        make format
#
# End users do NOT need this Makefile. They install via:
#   pipx install "git+ssh://git@github.com/ping-internal/p1as-mcp.git"

.PHONY: help dev-install reload format test test-integration clean

PYTHON ?= python3
PIP ?= $(PYTHON) -m pip

help:  ## Show this help menu
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

dev-install:  ## Install the package in editable mode with dev dependencies
	$(info [+] Installing p1as in editable mode with dev dependencies...)
	@$(PIP) install -e ".[dev]"
	@$(PIP) list | grep -E "^p1as " || (echo "Error: p1as did not install correctly"; exit 1)
	@echo "  Done. Run 'p1as --help' or 'pytest tests/'"

reload:  ## Reinstall (editable, in place) after code changes
	$(info [+] Reinstalling p1as with latest source changes...)
	@$(PIP) install -e ".[dev]" --force-reinstall --no-deps --quiet

format:  ## Format with black + isort
	$(info [+] Formatting code...)
	@black p1as/ tests/
	@isort p1as/ tests/

test:  ## Run unit tests
	$(info [+] Running tests...)
	@pytest tests/ -v

test-integration:  ## Run integration tests (requires P1AS_INTEGRATION=1 + active Teleport session)
	$(info [+] Running integration tests...)
	@P1AS_INTEGRATION=1 pytest tests/integration/ -v

clean:  ## Remove build artifacts
	$(info [+] Cleaning build artifacts...)
	@rm -rf build/ dist/ *.egg-info/ .pytest_cache/ .mypy_cache/
	@find . -type d -name '__pycache__' -prune -exec rm -rf {} +
