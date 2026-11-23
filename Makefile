# Top-level convenience targets. Node builds live in node/Makefile.

.PHONY: test node-test rig-test lint e2e clean

test: node-test rig-test lint

node-test:
	$(MAKE) -C node HOST=linux test

rig-test:
	cd rig && python3 -m pytest -q

lint:
	cd rig && ruff check . && ruff format --check .

# Full suite, gauntlet and baseline demo against two local (Linux) nodes. About 3 minutes.
e2e:
	cd rig && python3 -m rig local --run suite gauntlet demo_baseline

clean:
	$(MAKE) -C node clean
