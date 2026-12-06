PY ?= python3
TOOL = $(PY) tools/arcforge_ref.py
EX = examples/hero.iron_knight.json

.PHONY: check check-slow lint test golden render list spec-check
check:
	$(PY) tests/run_tests.py
	$(PY) tests/check_rigs.py
check-slow:
	$(PY) tests/test_l1_pilot.py --slow
	$(PY) tests/test_art_t_tier2.py --slow
spec-check:
	$(PY) spec-next/check_spec.py
lint:
	$(TOOL) lint
test:
	$(TOOL) test $(EX)
golden:
	$(TOOL) golden $(EX) --update
render:
	$(TOOL) render $(EX) --out out --scale 10
list:
	$(TOOL) list
