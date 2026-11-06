.DEFAULT_GOAL := help
PYTHON ?= python3
P4C ?= p4c-bm2-ss

.PHONY: help check-env runtime-g1a validate-config static-contract compile-p4 test pytest test-g0 toolchain-apt-simulate toolchain-apt-investigate-systemd toolchain-verify clean

help:
	@printf '%s\n' 'Targets: check-env runtime-g1a validate-config static-contract compile-p4 test test-g0 toolchain-apt-simulate toolchain-apt-investigate-systemd toolchain-verify clean'

check-env:
	$(PYTHON) -I tools/check_environment.py --output artifacts/environment.json --check-network-namespace

runtime-g1a:
	sudo $(PYTHON) -I tools/run_g1a_runtime_acceptance.py --pipeline-json build/load_balancer.json

validate-config:
	$(PYTHON) -I tools/validate_config.py

static-contract:
	$(PYTHON) -I tools/check_p4_source.py

compile-p4:
	P4C=$(P4C) sh tools/compile_p4.sh

test:
	$(PYTHON) -I -m unittest discover -s tests -t . -p 'test_*.py' -v

pytest:
	$(PYTHON) -I -m pytest


test-g0: validate-config static-contract test

toolchain-apt-simulate:
	bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-simulate

toolchain-apt-investigate-systemd:
	@printf '%s\n' 'Provide REPORT_DIR=/path/to/report; this target performs only read-only APT metadata queries and simulations.'
	@test -n "$(REPORT_DIR)"
	bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-investigate-systemd --report-dir "$(REPORT_DIR)"

toolchain-verify:
	$(PYTHON) -I tools/verify_p4_toolchain.py --root /opt/p4-lab --output /opt/p4-lab/toolchains/p4-2025-jun-01/manifest/verification.json

clean:
	rm -rf build artifacts .pytest_cache
