.DEFAULT_GOAL := help
PYTHON ?= python3
P4C ?= p4c-bm2-ss

.PHONY: help check-env preflight-g1a runtime-g1a preflight-g1b runtime-g1b preflight-g2 runtime-g2 validate-config static-contract compile-p4 test pytest test-g0 test-controller controller-dry-run toolchain-apt-simulate toolchain-apt-investigate-systemd toolchain-verify repair-venv-mininet clean

help:
	@printf '%s\n' 'Targets: check-env preflight-g1a runtime-g1a preflight-g1b runtime-g1b preflight-g2 runtime-g2 validate-config static-contract compile-p4 test test-g0 test-controller controller-dry-run toolchain-apt-simulate toolchain-apt-investigate-systemd toolchain-verify repair-venv-mininet clean'

check-env:
	$(PYTHON) -I tools/check_environment.py --output artifacts/environment.json --pipeline-json build/load_balancer.json

preflight-g1a:
	$(PYTHON) -I tools/check_environment.py --privileged-preflight --output artifacts/g1a-preflight.json --pipeline-json build/load_balancer.json

runtime-g1a:
	$(PYTHON) -I tools/run_g1a_runtime_acceptance.py --operator-approved-runtime --preflight artifacts/g1a-preflight.json --pipeline-json build/load_balancer.json

preflight-g1b:
	$(PYTHON) -I tools/run_g1b_runtime_acceptance.py --preflight-only --preflight artifacts/g1b-preflight.json

runtime-g1b:
	$(PYTHON) -I tools/run_g1b_runtime_acceptance.py --operator-approved-runtime --preflight artifacts/g1b-preflight.json

preflight-g2:
	$(PYTHON) -I tools/run_g2_runtime_acceptance.py --preflight-only --preflight artifacts/g2-preflight.json

runtime-g2:
	$(PYTHON) -I tools/run_g2_runtime_acceptance.py --operator-approved-runtime --preflight artifacts/g2-preflight.json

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


test-controller:
	$(PYTHON) -I -m unittest discover -s tests -t . -p 'test_controller*.py' -v
	$(PYTHON) -I -m unittest discover -s tests -t . -p 'test_desired_state.py' -v
	$(PYTHON) -I -m unittest discover -s tests -t . -p 'test_p4info_resolution.py' -v
	$(PYTHON) -I -m unittest discover -s tests -t . -p 'test_reconciler.py' -v
	$(PYTHON) -I -m unittest discover -s tests -t . -p 'test_health.py' -v
	$(PYTHON) -I -m unittest discover -s tests -t . -p 'test_checksum.py' -v

controller-dry-run:
	$(PYTHON) -I controller/cli.py dry-run-reconcile

test-g0: validate-config static-contract test

toolchain-apt-simulate:
	bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-simulate

toolchain-apt-investigate-systemd:
	@printf '%s\n' 'Provide REPORT_DIR=/path/to/report; this target performs only read-only APT metadata queries and simulations.'
	@test -n "$(REPORT_DIR)"
	bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-investigate-systemd --report-dir "$(REPORT_DIR)"

toolchain-verify:
	$(PYTHON) -I tools/verify_p4_toolchain.py --root /opt/p4-lab --output /opt/p4-lab/toolchains/p4-2025-jun-01/manifest/verification.json

repair-venv-mininet:
	@printf '%s\n' 'Target Ubuntu only: changes exactly the selected venv pyvenv.cfg bridge setting; never recreates or installs packages.'
	bash tools/bootstrap_ubuntu_p4_toolchain.sh --repair-venv-system-site-packages

clean:
	rm -rf build artifacts .pytest_cache
