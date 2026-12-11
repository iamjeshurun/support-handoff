.PHONY: test m1 m2 m3
test:
	python -m pytest -q
m1:
	PYTHONPATH=src python -m support_handoff.baseline
m2:
	PYTHONPATH=src python -m support_handoff.eval_m2
m3:
	PYTHONPATH=src python -m support_handoff.eval_m3
