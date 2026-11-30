# Top-level convenience targets. Node builds live in node/Makefile.

.PHONY: test node-test rig-test lint docs-check e2e check-env clean

test: node-test rig-test lint docs-check

node-test:
	$(MAKE) -C node HOST=linux test

rig-test:
	cd rig && python3 -m pytest -q

lint:
	cd rig && ruff check . && ruff format --check .
	cd rig && ruff check --config pyproject.toml ../scripts/video ../scripts/export_architecture_pdf.py ../scripts/check_tutorial.py && ruff format --config pyproject.toml --check ../scripts/video ../scripts/export_architecture_pdf.py ../scripts/check_tutorial.py

# docs/architecture.pdf must be exported from the current page and diagrams, and the
# tutorial page must quote its code and its recorded runs exactly.
docs-check:
	@cd docs && sha256sum --quiet --strict -c architecture.sources.sha256 || \
	  { echo "docs/architecture.pdf is out of date: run scripts/export_architecture_pdf.py and commit the PDF"; exit 1; }
	@python3 scripts/check_tutorial.py

# Full suite, gauntlet and baseline demo against two local (Linux) nodes. About 3 minutes.
e2e:
	cd rig && python3 -m rig local --run suite gauntlet demo_baseline

# M0 environment check on qnx-dev: QNX SDP, both QEMU nodes, network, faults (docs/06).
check-env:
	scripts/check_env.sh

clean:
	$(MAKE) -C node clean
