# House flags of docs/adr/0001 minus -z now (ADR-0003 drops it: partial RELRO,
# writable GOT, lazy binding on — that is the point). No PIE, canary, not
# stripped.
CC      = gcc
CFLAGS  = -Wall -no-pie -fstack-protector-all -O0
LDFLAGS = -Wl,-z,relro

all: cellarkeeper

cellarkeeper: src/cellarkeeper.c
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)

clean:
	rm -f cellarkeeper

.PHONY: all clean
