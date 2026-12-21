.PHONY: test test-fast lint format
test:
	PYTHONPATH=src python -m pytest -q
test-fast:
	PYTHONPATH=src python -m pytest -q -m "not slow"
lint:
	black --check src tests scripts
	flake8 src tests scripts
format:
	black src tests scripts
