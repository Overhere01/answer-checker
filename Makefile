.PHONY: test eval

test:
	uv run pytest -q

eval:
	uv run python evaluate.py
