# Teddy Boy - Modern Edition -- build / packaging utilities.
#
# Every target is a thin wrapper around the headless tools in tools/, so the
# same work can be done on machines without Make (e.g. plain Windows):
#
#   python3 tools/package.py -o ../teddyboy_final.zip   # == make zip
#   python3 tools/package.py --list                     # == make list
#   python3 tools/package.py --clean                    # == make clean
#
# Overridable variables:
#   PYTHON=...        interpreter                  (default python3)
#   ZIP=...           output archive; relative to the repo root
#                                                  (default ../teddyboy_final.zip)
#   ARGS="..."        extra main.py arguments      (default empty, e.g. --crt)
#   SMOKE_FRAMES=...  replay smoke-run length      (default 600)
#   TEST_TIMEOUT=...  per-test timeout in seconds  (default 300)
#   TEST_FILES=...    override the discovered tools/test_*.py list
#
# Examples:
#   make                 # help
#   make zip ZIP=/tmp/teddyboy.zip
#   make test            # all headless tools/test_*.py
#   make test-jump       # one suite: make test-render, make test-package, ...
#   make verify          # tests + audio band test + replay smoke run
#   make run ARGS="--scale 3 --crt"

PYTHON ?= python3
ZIP ?= ../teddyboy_final.zip
ARGS ?=
SMOKE_FRAMES ?= 600
TEST_TIMEOUT ?= 300

# SDL must stay headless for tests/replays: no window, no real audio device.
HEADLESS = SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy

# Discovered at make time, so suites added by later merges are picked up
# automatically and a missing optional test is never an error.
# NOTE: tools/test_bonus_round.py drives the bonus round's unseeded item
# randomiser, so it can fail intermittently (pre-existing, on master too);
# `make test` keeps going and names the failing suite in the summary.
TEST_FILES ?= $(wildcard tools/test_*.py)

# `timeout` is optional (not available everywhere); tests still run without it.
TIMEOUT_BIN := $(shell command -v timeout 2>/dev/null)
RUN_LIMIT := $(if $(strip $(TIMEOUT_BIN)),$(TIMEOUT_BIN) $(TEST_TIMEOUT))

.DEFAULT_GOAL := help
.PHONY: all help zip package list test audio replay-smoke verify verify-zip \
        run clean clean-all

all: zip

help:
	@echo "Teddy Boy - Modern Edition: build / packaging targets"
	@echo ""
	@echo "  make zip             package the source -> $(ZIP)"
	@echo "                       (ZIP is relative to the repo root;"
	@echo "                        default ../teddyboy_final.zip)"
	@echo "  make list            show the files that would be packaged"
	@echo "  make verify-zip      validate an existing zip (layout + contents)"
	@echo "  make test            run every headless tools/test_*.py"
	@echo "  make test-<name>     run one suite, e.g. make test-jump,"
	@echo "                       test-render, test-jump, test-package"
	@echo "  make audio           audio decode + spectral band verification"
	@echo "  make replay-smoke    headless $(SMOKE_FRAMES)-frame replay (title -> play)"
	@echo "  make verify          test + audio + replay-smoke"
	@echo "  make run             launch the game (ARGS=\"--scale 3 --crt\")"
	@echo "  make clean           delete Python caches and build output"
	@echo "  make clean-all       clean + delete the packaged zip"
	@echo ""
	@echo "Variables: PYTHON=$(PYTHON)  ZIP=$(ZIP)"
	@echo "           SMOKE_FRAMES=$(SMOKE_FRAMES)  TEST_TIMEOUT=$(TEST_TIMEOUT)"
	@echo "No Make on this machine?  python3 tools/package.py --help"

zip package: ## package the source tree into $(ZIP)
	@$(PYTHON) tools/package.py --output "$(ZIP)"

list: ## show what would be packaged
	@$(PYTHON) tools/package.py --list

verify-zip: ## validate an existing zip
	@$(PYTHON) tools/package.py --check --output "$(ZIP)"

test: ## run every headless tools/test_*.py
	@echo "== headless test suite ($(PYTHON)) =="
	@rc=0; n=0; fails=""; \
	for t in $(TEST_FILES); do \
		[ -f "$$t" ] || continue; \
		n=$$((n + 1)); \
		echo ""; echo "--- $$t"; \
		if $(HEADLESS) $(RUN_LIMIT) $(PYTHON) "$$t"; then :; \
		else rc=1; fails="$$fails $$t"; fi; \
	done; \
	echo ""; \
	if [ "$$n" -eq 0 ]; then \
		echo "== no tools/test_*.py found =="; exit 1; \
	elif [ $$rc -eq 0 ]; then \
		echo "== $$n/$$n test files passed =="; \
	else \
		echo "== FAILED:$$fails =="; \
	fi; \
	exit $$rc

# Single suite: make test-jump -> tools/test_jump.py
test-%:
	@f="tools/test_$*.py"; \
	if [ ! -f "$$f" ]; then \
		echo "no such suite: $$f"; \
		echo "available: $(TEST_FILES)"; exit 1; \
	fi; \
	echo "--- $$f"; \
	$(HEADLESS) $(RUN_LIMIT) $(PYTHON) "$$f"

audio: ## audio decode + spectral band verification
	@$(PYTHON) -c "import importlib.util, shutil, sys; miss = [n for n, ok in (('numpy', importlib.util.find_spec('numpy')), ('ffmpeg', shutil.which('ffmpeg'))) if not ok]; sys.exit('error: tools/verify_audio.py needs ' + ', '.join(miss) + ' (pip install numpy, or ffmpeg from your package manager)') if miss else None"
	@$(HEADLESS) $(PYTHON) tools/verify_audio.py

replay-smoke: ## headless replay of the real game loop
	@tmp=$$($(PYTHON) -c 'import tempfile; print(tempfile.mkdtemp(prefix="teddyboy-smoke-"))') || exit 1; \
	rc=0; \
	echo "--- replay smoke: $(SMOKE_FRAMES) frames ($$tmp)"; \
	$(HEADLESS) $(RUN_LIMIT) $(PYTHON) tools/replay.py $(SMOKE_FRAMES) "$$tmp" --shot 0 --trace || rc=$$?; \
	if [ $$rc -eq 0 ]; then \
		$(PYTHON) -c 'import json, sys; \
t = json.load(open(sys.argv[1])); \
scenes = sorted({r["scene"] for r in t}); \
print("trace: %d frames, scenes=%s" % (len(t), scenes)); \
sys.exit(0 if len(t) >= int(sys.argv[2]) and "play" in scenes else 1)' "$$tmp/trace.json" $(SMOKE_FRAMES) || rc=$$?; \
	fi; \
	$(PYTHON) -c 'import shutil, sys; shutil.rmtree(sys.argv[1], ignore_errors=True)' "$$tmp"; \
	exit $$rc

verify: test audio replay-smoke ## test + audio + replay smoke

run: ## launch the game
	$(PYTHON) main.py $(ARGS)

clean: ## delete Python caches and build output
	@$(PYTHON) tools/package.py --clean

clean-all: ## clean + delete the packaged zip
	@$(PYTHON) tools/package.py --clean --clean-zip --output "$(ZIP)"
