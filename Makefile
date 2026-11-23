# Top-level convenience targets. Node builds live in node/Makefile.

.PHONY: test node-test rig-test lint clean

test: node-test rig-test lint

node-test:
	$(MAKE) -C node HOST=linux test

rig-test:
	cd rig && python3 -m pytest -q

lint:
	cd rig && ruff check . && ruff format --check .

clean:
	$(MAKE) -C node clean
