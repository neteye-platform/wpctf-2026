# Local development build. The handout is built by build.sh in a pinned
# container (Dockerfile.build), which runs this same Makefile.
#
#   make                                  build build/morphvm from flag.txt
#   make GEN_ARGS="--seed 0x1234"         rebuild with another layout seed
#   make test                             run the organizer test harness

PYTHON ?= python3
CC ?= gcc
CFLAGS ?= -O2 -std=c11 -Wall -Wextra -Wpedantic -fno-ident -fvisibility=hidden
LDFLAGS ?= -Wl,--build-id=none -s

.PHONY: all clean test
all: build/morphvm

# Regenerated whenever the flag or the generator changes. A changed seed in
# GEN_ARGS is not tracked: use `make -B GEN_ARGS=...` to force a rebuild.
vm/program.h: compiler/build.py compiler/isa.py flag.txt
	$(PYTHON) compiler/build.py $(GEN_ARGS)

build/morphvm: vm/vm.c vm/program.h
	@mkdir -p build
	$(CC) $(CFLAGS) vm/vm.c -o $@ $(LDFLAGS)

test: all
	$(PYTHON) tools/test_morphvm.py

clean:
	rm -rf build vm/program.h
