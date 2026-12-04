# Regenerate every table and figure from results/raw/ (Week 5 rule: one command).
# Windows without make:  python analysis/reproduce.py
PY ?= python

results:
	$(PY) analysis/reproduce.py

# Experiments themselves (slow): ML on the frozen M2 configuration, then on-chain scripts (see README)
experiments:
	$(PY) experiments/run_ml.py

.PHONY: results experiments
