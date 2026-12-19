export MODAL_PROFILE ?= sitthaveet

.PHONY: setup password test smoke deploy sessions kick
setup:
	uv sync --frozen
	uv run python -m cloud.setup
password:
	uv run python -m cloud.password
test:
	uv run python -m pytest -q
	uv run ruff check classroom cloud tests
	uv run ruff format --check classroom cloud tests
smoke:
	uv run modal run -m cloud.smoke::check
deploy:
	uv run modal deploy -m cloud.app
sessions:
	uv run python -m cloud.admin sessions
kick:
	uv run python -m cloud.admin kick "$(SESSION)"
