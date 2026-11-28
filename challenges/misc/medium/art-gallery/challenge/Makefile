TESTS=$(patsubst tests/%.c,tests/%,$(wildcard tests/*.c))
# -MMD -MP writes header dependencies to target/**/*.d, so a changed header rebuilds what includes it.
CC_FLAGS=-Wall -Wextra -MMD -MP

.PHONY: test clean server ${TESTS}

test: ${TESTS}

clean:
	rm -rf target/

${TESTS}: tests/%: target/tests/%
	@mkdir -p target/valgrind/$$PPID
	@echo -n 'Running test `$*` ... '
	@valgrind \
		--log-file=target/valgrind/$$PPID/$*.log \
		--leak-check=full \
		--error-exitcode=1 \
		$<
	@echo Success

target/tests/rb_tree: target/rb_tree.o tests/rb_tree.c
	@mkdir -p target/tests/
	gcc ${CC_FLAGS} $(filter %.o %.c,$^) -o $@

target/tests/image: target/image.o target/repr.o target/png_load.o tests/image.c
	@mkdir -p target/tests/
	gcc ${CC_FLAGS} $(filter %.o %.c,$^) -lpng -lz -lm -o $@

target/tests/store: target/store.o target/rb_tree.o tests/store.c
	@mkdir -p target/tests/
	gcc ${CC_FLAGS} $(filter %.o %.c,$^) -pthread -o $@

target/store.o: store.c
	@mkdir -p target
	gcc ${CC_FLAGS} $< -c -o $@

target/tests/util: target/util.o tests/util.c
	@mkdir -p target/tests/
	gcc ${CC_FLAGS} $(filter %.o %.c,$^) -lcivetweb -o $@

server: target/server

SERVER_OBJECTS=target/server.o target/store.o target/rb_tree.o target/png_load.o target/image.o target/repr.o target/util.o

target/server: ${SERVER_OBJECTS}
	gcc ${CC_FLAGS} $^ -lcivetweb -lpng -lz -lm -pthread -o $@

target/server.o: server.c
	@mkdir -p target
	gcc ${CC_FLAGS} $< -c -o $@

target/util.o: util.c
	@mkdir -p target
	gcc ${CC_FLAGS} $< -c -o $@

target/rb_tree.o: rb_tree.c
	@mkdir -p target
	gcc ${CC_FLAGS} $< -c -o $@

target/repr.o: repr.c
	@mkdir -p target
	gcc ${CC_FLAGS} $< -c -o $@

target/png_load.o: png_load.c
	@mkdir -p target
	gcc ${CC_FLAGS} $< -c -o $@

target/image.o: image.c
	@mkdir -p target
	gcc ${CC_FLAGS} -O3 $< -c -o $@

-include $(wildcard target/*.d target/tests/*.d)
