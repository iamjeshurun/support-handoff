.PHONY: test m1
test:
	python -m pytest -q
m1:
	PYTHONPATH=src python -m support_handoff.baseline
