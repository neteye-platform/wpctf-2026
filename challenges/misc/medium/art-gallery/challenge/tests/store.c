#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../store.h"

static atomic_int failures = 0;

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            atomic_fetch_add(&failures, 1); \
        } \
    } while (0)

static _Atomic time_t fake_time = 1000000;

static time_t fake_now(void) {
    return fake_time;
}

static void setup(store_t* store, size_t max_users, size_t max_sessions) {
    fake_time = 1000000;
    CHECK(store_init(store, max_users, max_sessions, fake_now) == STORE_OK);
}

static int is_token(const char* token) {
    if (strlen(token) != 32) return 0;
    for (size_t i = 0; i < 32; i++) {
        if (strchr("0123456789abcdef", token[i]) == NULL) return 0;
    }
    return 1;
}

static void test_register(void) {
    store_t store;
    setup(&store, 8, 8);

    CHECK(store_register(&store, "alice", "secret") == STORE_OK);
    CHECK(store_register(&store, "alice", "other") == STORE_EXISTS);
    CHECK(store_register(&store, "Alice", "secret") == STORE_OK);

    // Invalid usernames.
    CHECK(store_register(&store, NULL, "secret") == STORE_INVALID);
    CHECK(store_register(&store, "", "secret") == STORE_INVALID);
    CHECK(store_register(&store, "has space", "secret") == STORE_INVALID);
    CHECK(store_register(&store, "slash/", "secret") == STORE_INVALID);
    CHECK(store_register(&store, "new\nline", "secret") == STORE_INVALID);
    CHECK(store_register(&store, "caf\xc3\xa9", "secret") == STORE_INVALID);
    CHECK(store_register(&store, "1234567890123456789012345678901", "secret") == STORE_OK);   // 31 bytes
    CHECK(store_register(&store, "12345678901234567890123456789012", "secret") == STORE_INVALID); // 32 bytes
    CHECK(store_register(&store, "a_b.c-d", "secret") == STORE_OK);

    // Invalid passwords.
    CHECK(store_register(&store, "bob", NULL) == STORE_INVALID);
    CHECK(store_register(&store, "bob", "") == STORE_INVALID);
    char long_password[65];
    memset(long_password, 'p', 64);
    long_password[64] = '\0';
    CHECK(store_register(&store, "bob", long_password) == STORE_INVALID);
    long_password[63] = '\0';
    CHECK(store_register(&store, "bob", long_password) == STORE_OK);

    store_destroy(&store);
}

static void test_login(void) {
    store_t store;
    setup(&store, 8, 8);
    CHECK(store_register(&store, "alice", "secret") == STORE_OK);

    char token[STORE_TOKEN_SIZE], other[STORE_TOKEN_SIZE];
    CHECK(store_login(&store, "alice", "wrong", token) == STORE_BAD_CREDENTIALS);
    CHECK(store_login(&store, "alice", "secre", token) == STORE_BAD_CREDENTIALS);
    CHECK(store_login(&store, "alice", "secret!", token) == STORE_BAD_CREDENTIALS);
    CHECK(store_login(&store, "nobody", "secret", token) == STORE_BAD_CREDENTIALS);
    CHECK(store_login(&store, NULL, "secret", token) == STORE_INVALID);
    CHECK(store_login(&store, "alice", NULL, token) == STORE_INVALID);
    CHECK(store_login(&store, "alice", "secret", NULL) == STORE_INVALID);
    CHECK(store_login(&store, "bad name", "secret", token) == STORE_INVALID);

    CHECK(store_login(&store, "alice", "secret", token) == STORE_OK);
    CHECK(is_token(token));
    CHECK(store_login(&store, "alice", "secret", other) == STORE_OK);
    CHECK(is_token(other));
    CHECK(strcmp(token, other) != 0);

    char username[STORE_USERNAME_SIZE];
    CHECK(store_touch(&store, token, username) == STORE_OK);
    CHECK(strcmp(username, "alice") == 0);
    CHECK(store_touch(&store, other, NULL) == STORE_OK);

    // Unknown and malformed tokens.
    CHECK(store_touch(&store, "00000000000000000000000000000000", username) == STORE_NOT_FOUND);
    CHECK(store_touch(&store, "short", username) == STORE_INVALID);
    CHECK(store_touch(&store, "0000000000000000000000000000000G", username) == STORE_INVALID);
    CHECK(store_touch(&store, "0000000000000000000000000000000000", username) == STORE_INVALID);
    CHECK(store_touch(&store, NULL, username) == STORE_INVALID);

    store_destroy(&store);
}

static void test_expiry(void) {
    store_t store;
    setup(&store, 8, 8);
    CHECK(store_register(&store, "alice", "secret") == STORE_OK);

    char token[STORE_TOKEN_SIZE], username[STORE_USERNAME_SIZE];
    CHECK(store_login(&store, "alice", "secret", token) == STORE_OK);

    // 4:59 after login is fine and extends the session, 5:00 exactly as well.
    fake_time += 299;
    CHECK(store_touch(&store, token, username) == STORE_OK);
    fake_time += 299;
    CHECK(store_touch(&store, token, username) == STORE_OK);
    fake_time += 300;
    CHECK(store_touch(&store, token, username) == STORE_OK);

    // 5:01 without activity expires the session, which is removed.
    fake_time += 301;
    CHECK(store_touch(&store, token, username) == STORE_EXPIRED);
    CHECK(store_touch(&store, token, username) == STORE_NOT_FOUND);

    // A fresh session that is never touched.
    CHECK(store_login(&store, "alice", "secret", token) == STORE_OK);
    fake_time += 301;
    CHECK(store_touch(&store, token, username) == STORE_EXPIRED);

    store_destroy(&store);
}

static void test_logout(void) {
    store_t store;
    setup(&store, 8, 8);
    CHECK(store_register(&store, "alice", "secret") == STORE_OK);

    char first[STORE_TOKEN_SIZE], second[STORE_TOKEN_SIZE], username[STORE_USERNAME_SIZE];
    CHECK(store_login(&store, "alice", "secret", first) == STORE_OK);
    CHECK(store_login(&store, "alice", "secret", second) == STORE_OK);

    CHECK(store_logout(&store, first) == STORE_OK);
    CHECK(store_touch(&store, first, username) == STORE_NOT_FOUND);
    CHECK(store_logout(&store, first) == STORE_NOT_FOUND);
    CHECK(store_logout(&store, "nonsense") == STORE_INVALID);
    CHECK(store_logout(&store, NULL) == STORE_INVALID);

    // The other session is unaffected.
    CHECK(store_touch(&store, second, username) == STORE_OK);

    store_destroy(&store);
}

static void test_reap_and_list(void) {
    store_t store;
    setup(&store, 8, 256);
    CHECK(store_register(&store, "alice", "secret") == STORE_OK);
    CHECK(store_register(&store, "bob", "secret") == STORE_OK);

    char old_token[STORE_TOKEN_SIZE], kept_token[STORE_TOKEN_SIZE], new_token[STORE_TOKEN_SIZE];
    CHECK(store_login(&store, "alice", "secret", old_token) == STORE_OK);
    fake_time += 100;
    CHECK(store_login(&store, "bob", "secret", kept_token) == STORE_OK);
    fake_time += 100;
    CHECK(store_login(&store, "bob", "secret", new_token) == STORE_OK);

    store_session_info_t sessions[8];
    size_t count = 0;
    CHECK(store_sessions_list(&store, sessions, 8, &count) == STORE_OK);
    CHECK(count == 3);

    // Only the first session is older than 5 minutes now.
    fake_time += 150;
    CHECK(store_sessions_list(&store, sessions, 8, &count) == STORE_OK);
    CHECK(count == 2);
    for (size_t i = 0; i < count; i++) {
        CHECK(strcmp(sessions[i].username, "bob") == 0);
        CHECK(sessions[i].created > 1000000);
        CHECK(sessions[i].last_seen == sessions[i].created);
    }

    // Listing does not touch sessions, and respects the capacity.
    CHECK(store_sessions_list(&store, sessions, 1, &count) == STORE_OK);
    CHECK(count == 1);
    CHECK(store_sessions_list(&store, NULL, 0, &count) == STORE_OK);
    CHECK(count == 0);
    CHECK(store_sessions_list(&store, NULL, 1, &count) == STORE_INVALID);
    CHECK(store_sessions_list(&store, sessions, 8, NULL) == STORE_INVALID);

    // Keep one of the remaining sessions alive, then let the other expire.
    CHECK(store_touch(&store, kept_token, NULL) == STORE_OK);
    fake_time += 200;
    CHECK(store_reap(&store) == 2); // old_token and new_token
    CHECK(store_touch(&store, old_token, NULL) == STORE_NOT_FOUND);
    CHECK(store_touch(&store, new_token, NULL) == STORE_NOT_FOUND);
    CHECK(store_touch(&store, kept_token, NULL) == STORE_OK);
    CHECK(store_reap(&store) == 0);

    // Reaping in more than one batch.
    for (int i = 0; i < 200; i++) {
        CHECK(store_login(&store, "alice", "secret", old_token) == STORE_OK);
    }
    fake_time += 301;
    CHECK(store_reap(&store) == 201); // 200 new ones and kept_token
    CHECK(store_sessions_list(&store, sessions, 8, &count) == STORE_OK);
    CHECK(count == 0);
    CHECK(store.sessions.root == NULL);

    store_destroy(&store);
}

static void test_metadata(void) {
    store_t store;
    setup(&store, 8, 8);
    CHECK(store_register(&store, "alice", "secret") == STORE_OK);
    CHECK(store_register(&store, "bob", "secret") == STORE_OK);

    char list[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE];
    size_t count = 99;
    CHECK(store_metadata_list(&store, "alice", list, &count) == STORE_OK);
    CHECK(count == 0);

    // Limits on the value.
    char value[200];
    memset(value, 'x', sizeof(value));
    value[127] = '\0';
    CHECK(store_metadata_add(&store, "alice", value) == STORE_OK); // 127 bytes
    value[127] = 'x';
    value[128] = '\0';
    CHECK(store_metadata_add(&store, "alice", value) == STORE_INVALID); // 128 bytes
    CHECK(store_metadata_add(&store, "alice", "") == STORE_INVALID);
    CHECK(store_metadata_add(&store, "alice", NULL) == STORE_INVALID);
    CHECK(store_metadata_add(&store, "nobody", "x") == STORE_NOT_FOUND);
    CHECK(store_metadata_add(&store, "bad name", "x") == STORE_INVALID);

    // At most 8 entries.
    for (int i = 1; i < 8; i++) {
        char text[16];
        snprintf(text, sizeof(text), "entry %d", i);
        CHECK(store_metadata_add(&store, "alice", text) == STORE_OK);
    }
    CHECK(store_metadata_add(&store, "alice", "one too many") == STORE_LIMIT);
    CHECK(store_metadata_list(&store, "alice", list, &count) == STORE_OK);
    CHECK(count == 8);
    CHECK(strlen(list[0]) == 127);
    CHECK(strcmp(list[7], "entry 7") == 0);

    // Other users are unaffected.
    CHECK(store_metadata_list(&store, "bob", list, &count) == STORE_OK);
    CHECK(count == 0);

    // Removal shifts the later entries down.
    CHECK(store_metadata_remove(&store, "alice", 8) == STORE_NOT_FOUND);
    CHECK(store_metadata_remove(&store, "alice", (size_t) -1) == STORE_NOT_FOUND);
    CHECK(store_metadata_remove(&store, "nobody", 0) == STORE_NOT_FOUND);
    CHECK(store_metadata_remove(&store, "alice", 0) == STORE_OK);
    CHECK(store_metadata_list(&store, "alice", list, &count) == STORE_OK);
    CHECK(count == 7);
    CHECK(strcmp(list[0], "entry 1") == 0);
    CHECK(strcmp(list[6], "entry 7") == 0);
    CHECK(store_metadata_remove(&store, "alice", 3) == STORE_OK);
    CHECK(store_metadata_list(&store, "alice", list, &count) == STORE_OK);
    CHECK(count == 6);
    CHECK(strcmp(list[3], "entry 5") == 0);
    CHECK(store_metadata_add(&store, "alice", "again") == STORE_OK);

    // Metadata belongs to the user, so it survives logging out and in again.
    char token[STORE_TOKEN_SIZE];
    CHECK(store_login(&store, "alice", "secret", token) == STORE_OK);
    CHECK(store_logout(&store, token) == STORE_OK);
    CHECK(store_login(&store, "alice", "secret", token) == STORE_OK);
    CHECK(store_metadata_list(&store, "alice", list, &count) == STORE_OK);
    CHECK(count == 7);
    CHECK(strcmp(list[6], "again") == 0);

    CHECK(store_metadata_list(&store, "alice", list, NULL) == STORE_INVALID);
    CHECK(store_metadata_list(&store, "nobody", list, &count) == STORE_NOT_FOUND);

    store_destroy(&store);
}

static void test_full(void) {
    store_t store;
    setup(&store, 2, 2);

    CHECK(store_register(&store, "alice", "secret") == STORE_OK);
    CHECK(store_register(&store, "bob", "secret") == STORE_OK);
    CHECK(store_register(&store, "carol", "secret") == STORE_FULL);
    CHECK(store_register(&store, "alice", "secret") == STORE_EXISTS); // a duplicate never uses a slot

    char first[STORE_TOKEN_SIZE], second[STORE_TOKEN_SIZE], third[STORE_TOKEN_SIZE];
    CHECK(store_login(&store, "alice", "secret", first) == STORE_OK);
    fake_time += 200;
    CHECK(store_login(&store, "bob", "secret", second) == STORE_OK);
    CHECK(store_login(&store, "bob", "secret", third) == STORE_FULL);

    // A failed login does not touch the existing sessions.
    CHECK(store_touch(&store, first, NULL) == STORE_OK);

    // Once the first session is expired, logging in reaps it to make room.
    fake_time += 301;
    CHECK(store_touch(&store, second, NULL) == STORE_EXPIRED);
    CHECK(store_login(&store, "alice", "secret", third) == STORE_OK);
    CHECK(store_login(&store, "alice", "secret", second) == STORE_OK);
    CHECK(store_login(&store, "alice", "secret", first) == STORE_FULL);

    // Logging out frees a slot again.
    CHECK(store_logout(&store, second) == STORE_OK);
    CHECK(store_login(&store, "alice", "secret", first) == STORE_OK);

    store_destroy(&store);

    // Invalid capacities.
    CHECK(store_init(&store, 0, 4, NULL) == STORE_INVALID);
    CHECK(store_init(&store, 4, 0, NULL) == STORE_INVALID);
    CHECK(store_init(&store, (size_t) -1, 4, NULL) == STORE_INVALID);
    CHECK(store_init(NULL, 4, 4, NULL) == STORE_INVALID);

    // The default clock is the real time.
    CHECK(store_init(&store, 4, 4, NULL) == STORE_OK);
    CHECK(store_register(&store, "alice", "secret") == STORE_OK);
    CHECK(store_login(&store, "alice", "secret", first) == STORE_OK);
    store_session_info_t info;
    size_t count = 0;
    CHECK(store_sessions_list(&store, &info, 1, &count) == STORE_OK);
    CHECK(count == 1);
    CHECK(llabs((long long) (info.created - time(NULL))) < 5);
    store_destroy(&store);
}

#define STRESS_THREADS 8
#define STRESS_ITERATIONS 300
#define STRESS_USERS 6
#define STRESS_SESSIONS 12

typedef struct {
    store_t* store;
    unsigned int id;
} stress_arg_t;

static int is_one_of(store_status_t status, const store_status_t* allowed, size_t count) {
    for (size_t i = 0; i < count; i++) {
        if (status == allowed[i]) return 1;
    }
    return 0;
}

#define ALLOWED(status, ...) \
    is_one_of(status, (const store_status_t[]) {__VA_ARGS__}, sizeof((const store_status_t[]) {__VA_ARGS__}) / sizeof(store_status_t))

static void* stress_thread(void* ptr) {
    stress_arg_t* arg = ptr;
    store_t* store = arg->store;
    unsigned int seed = arg->id * 7919 + 1;

    char tokens[4][STORE_TOKEN_SIZE] = {{0}};
    for (int i = 0; i < STRESS_ITERATIONS; i++) {
        char name[STORE_USERNAME_SIZE];
        // Half of the operations are on a user of their own, the other half on shared users.
        if (rand_r(&seed) % 2) snprintf(name, sizeof(name), "user%u", arg->id);
        else snprintf(name, sizeof(name), "shared%u", rand_r(&seed) % 3);
        char* password = "password";

        int slot = (int) (rand_r(&seed) % 4);
        switch (rand_r(&seed) % 10) {
            case 0:
                CHECK(ALLOWED(store_register(store, name, password), STORE_OK, STORE_EXISTS, STORE_FULL));
                break;
            case 1:
            case 2: {
                char token[STORE_TOKEN_SIZE];
                store_status_t status = store_login(store, name, password, token);
                CHECK(ALLOWED(status, STORE_OK, STORE_BAD_CREDENTIALS, STORE_FULL));
                if (status == STORE_OK) {
                    CHECK(is_token(token));
                    memcpy(tokens[slot], token, STORE_TOKEN_SIZE);
                }
                break;
            }
            case 3:
            case 4:
                if (tokens[slot][0]) {
                    char username[STORE_USERNAME_SIZE];
                    store_status_t status = store_touch(store, tokens[slot], username);
                    CHECK(ALLOWED(status, STORE_OK, STORE_EXPIRED, STORE_NOT_FOUND));
                    if (status == STORE_OK) CHECK(strncmp(username, "user", 4) == 0 || strncmp(username, "shared", 6) == 0);
                }
                break;
            case 5:
                if (tokens[slot][0]) {
                    CHECK(ALLOWED(store_logout(store, tokens[slot]), STORE_OK, STORE_NOT_FOUND));
                    tokens[slot][0] = '\0';
                }
                break;
            case 6:
                CHECK(ALLOWED(store_metadata_add(store, name, "some profile text"), STORE_OK, STORE_NOT_FOUND, STORE_LIMIT));
                break;
            case 7:
                CHECK(ALLOWED(store_metadata_remove(store, name, rand_r(&seed) % 8), STORE_OK, STORE_NOT_FOUND));
                break;
            case 8: {
                char list[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE];
                size_t count = 0;
                store_status_t status = store_metadata_list(store, name, list, &count);
                CHECK(ALLOWED(status, STORE_OK, STORE_NOT_FOUND));
                if (status == STORE_OK) {
                    CHECK(count <= STORE_METADATA_MAX_ENTRIES);
                    for (size_t j = 0; j < count; j++) CHECK(strcmp(list[j], "some profile text") == 0);
                }
                break;
            }
            case 9: {
                store_session_info_t sessions[STRESS_SESSIONS];
                size_t count = 0;
                CHECK(store_sessions_list(store, sessions, STRESS_SESSIONS, &count) == STORE_OK);
                CHECK(count <= STRESS_SESSIONS);
                if (rand_r(&seed) % 4 == 0) store_reap(store);
                break;
            }
        }

        // Move the clock forward, so sessions expire while the other threads use them.
        if (rand_r(&seed) % 8 == 0) fake_time += (time_t) (rand_r(&seed) % 150);
    }
    return NULL;
}

static void count_node(rb_tree_node_t* node, void* ctx) {
    (void) node;
    (*(size_t*) ctx)++;
}

static void test_stress(void) {
    store_t store;
    setup(&store, STRESS_USERS, STRESS_SESSIONS);

    pthread_t threads[STRESS_THREADS];
    stress_arg_t args[STRESS_THREADS];
    for (unsigned int i = 0; i < STRESS_THREADS; i++) {
        args[i] = (stress_arg_t) {.store = &store, .id = i};
        CHECK(pthread_create(&threads[i], NULL, stress_thread, &args[i]) == 0);
    }
    for (unsigned int i = 0; i < STRESS_THREADS; i++) {
        pthread_join(threads[i], NULL);
    }

    // After everything expired, no session is left.
    fake_time += 1000;
    store_reap(&store);
    store_session_info_t sessions[STRESS_SESSIONS];
    size_t count = 1;
    CHECK(store_sessions_list(&store, sessions, STRESS_SESSIONS, &count) == STORE_OK);
    CHECK(count == 0);
    size_t nodes = 0;
    rb_tree_for_each(&store.sessions, count_node, &nodes);
    CHECK(nodes == 0);

    nodes = 0;
    rb_tree_for_each(&store.users, count_node, &nodes);
    CHECK(nodes <= STRESS_USERS);

    store_destroy(&store);
}

int main(void) {
    test_register();
    test_login();
    test_expiry();
    test_logout();
    test_reap_and_list();
    test_metadata();
    test_full();
    test_stress();
    return failures > 0 ? 1 : 0;
}
