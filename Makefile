# gitops-mcp — developer Makefile
#
# Convenience wrappers around pip + pytest + ruff/black/isort + skill
# generation. End users do NOT need this Makefile; they install via:
#   pipx install gitops-mcp
#
# First-time setup:   make dev-install
# Run tests:          make test
# Format code:        make format
# Generate skills:    make skills

.PHONY: help dev-install reload format test test-integration skills clean

PYTHON ?= python3
PIP ?= $(PYTHON) -m pip
SKILLS_OUT ?= build/skills

help:  ## Show this help menu
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

dev-install:  ## Install the package in editable mode with dev dependencies
	$(info [+] Installing gitops-mcp in editable mode with dev dependencies...)
	@$(PIP) install -e ".[dev]"
	@$(PIP) list | grep -iE "^gitops-mcp " || (echo "Error: gitops-mcp did not install correctly"; exit 1)
	@echo "  Done. Run 'gitops-mcp --help' or 'pytest tests/'"

reload:  ## Reinstall (editable, in place) after code changes
	$(info [+] Reinstalling gitops-mcp with latest source changes...)
	@$(PIP) install -e ".[dev]" --force-reinstall --no-deps --quiet

format:  ## Format with black + isort
	$(info [+] Formatting code...)
	@black gitops_mcp/ tests/
	@isort gitops_mcp/ tests/

test:  ## Run unit tests
	$(info [+] Running tests...)
	@pytest tests/ -v

test-integration:  ## Run integration tests (requires GITOPS_INTEGRATION=1 + configured backends)
	$(info [+] Running integration tests...)
	@GITOPS_INTEGRATION=1 pytest tests/integration/ -v

skills:  ## Regenerate operation skills from MCP tool docstrings into $(SKILLS_OUT)
	$(info [+] Regenerating skills into $(SKILLS_OUT)/ ...)
	@rm -rf $(SKILLS_OUT)
	@mkdir -p $(SKILLS_OUT)
	@$(PYTHON) scripts/gen-operation-skills.py --out $(SKILLS_OUT)
	@echo "  Done. Skills written to $(SKILLS_OUT)/"
	@echo "  The gitops-plugins repo consumes this output during release packaging."

clean:  ## Remove build artifacts
	$(info [+] Cleaning build artifacts...)
	@rm -rf build/ dist/ *.egg-info/ .pytest_cache/ .mypy_cache/ $(SKILLS_OUT)
	@find . -type d -name '__pycache__' -prune -exec rm -rf {} +
