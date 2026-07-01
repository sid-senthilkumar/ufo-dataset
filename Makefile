.PHONY: schema fetch ingest viz test all

schema:
	uv run python -m spine.store

fetch:
	uv run python -m adapters.hf_mirror fetch

ingest:
	uv run python -m adapters.hf_mirror

viz:
	uv run python -m viz.build

test:
	uv run pytest tests/ -v

all: schema fetch ingest viz test
