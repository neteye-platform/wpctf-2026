#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>

#include "store.h"

#define TOKEN_LENGTH (STORE_TOKEN_SIZE - 1)
#define TOKEN_RANDOM_BYTES (TOKEN_LENGTH / 2)
#define TOKEN_ATTEMPTS 8
#define REAP_BATCH 64

// The tree compares two nodes on insert, but a key and a node on get and remove.
static int user_cmp(const store_user_t* lhs, const store_user_t* rhs) {
    return strcmp(lhs->username, rhs->username);
}

static int user_key_cmp(const char* key, const store_user_t* node) {
    return strcmp(key, node->username);
}

static int session_cmp(const store_session_t* lhs, const store_session_t* rhs) {
    return strcmp(lhs->token, rhs->token);
}

static int session_key_cmp(const char* key, const store_session_t* node) {
    return strcmp(key, node->token);
}

// Validation of the inputs. The strings are untrusted, so lengths are bound by `strnlen`.

static bool is_valid_username(const char* username) {
    if (username == NULL) return false;
    size_t length = strnlen(username, STORE_USERNAME_SIZE);
    if (length == 0 || length >= STORE_USERNAME_SIZE) return false;

    for (size_t i = 0; i < length; i++) {
        char c = username[i];
        bool valid = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                     c == '_' || c == '.' || c == '-';
        if (!valid) return false;
    }
    return true;
}

static bool is_valid_password(const char* password) {
    if (password == NULL) return false;
    size_t length = strnlen(password, STORE_PASSWORD_SIZE);
    return length > 0 && length < STORE_PASSWORD_SIZE;
}

static bool is_valid_token(const char* token) {
    if (token == NULL || strnlen(token, STORE_TOKEN_SIZE) != TOKEN_LENGTH) return false;

    for (size_t i = 0; i < TOKEN_LENGTH; i++) {
        char c = token[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

static bool is_valid_metadata(const char* value) {
    if (value == NULL) return false;
    size_t length = strnlen(value, STORE_METADATA_SIZE);
    return length > 0 && length < STORE_METADATA_SIZE;
}

// Storage

static size_t aligned_size(size_t size) {
    size_t alignment = _Alignof(max_align_t);
    size_t remainder = size % alignment;
    return remainder ? size + alignment - remainder : size;
}

// The backing store has room for exactly `capacity` nodes of `node_size`.
static bool tree_init(rb_tree_t* tree, size_t capacity, size_t node_size) {
    size_t slot = aligned_size(node_size);
    if (capacity == 0 || capacity > SIZE_MAX / slot) return false;

    rb_tree_alloc(tree, capacity * slot);
    return true;
}

static time_t system_now(void) {
    return time(NULL);
}

// Fresh memory from the backing store is uninitialized, so clear everything but the node header.
static void zero_node_body(rb_tree_node_t* node, size_t size) {
    rb_tree_node_t header = *node;
    memset(node, 0, size);
    *node = header;
}

static bool is_expired(const store_session_t* session, time_t now) {
    return now - session->last_seen > STORE_SESSION_TIMEOUT;
}

store_status_t store_init(store_t* store, size_t max_users, size_t max_sessions, time_t (*now)(void)) {
    if (store == NULL) return STORE_INVALID;

    *store = (store_t) {.now = now != NULL ? now : system_now};
    if (!tree_init(&store->users, max_users, sizeof(store_user_t))) {
        return STORE_INVALID;
    }
    if (!tree_init(&store->sessions, max_sessions, sizeof(store_session_t))) {
        rb_tree_free(&store->users);
        return STORE_INVALID;
    }
    if (pthread_mutex_init(&store->store_mutex, NULL) != 0) {
        rb_tree_free(&store->users);
        rb_tree_free(&store->sessions);
        return STORE_ERROR;
    }
    return STORE_OK;
}

void store_destroy(store_t* store) {
    if (store == NULL || store->users.backing_store == NULL) return;

    pthread_mutex_destroy(&store->store_mutex);
    // The nodes hold passwords, so wipe the storage before releasing it.
    memset(store->users.backing_store, 0, store->users.buffer_size);
    memset(store->sessions.backing_store, 0, store->sessions.buffer_size);
    rb_tree_free(&store->users);
    rb_tree_free(&store->sessions);
}

// Everything below with a `_locked` suffix expects `store_mutex` to be held.

static store_user_t* find_user_locked(store_t* store, const char* username) {
    return (store_user_t*) rb_tree_node_get(&store->users, username, (compare_fn) user_key_cmp);
}

static store_session_t* find_session_locked(store_t* store, const char* token) {
    return (store_session_t*) rb_tree_node_get(&store->sessions, token, (compare_fn) session_key_cmp);
}

typedef struct {
    char tokens[REAP_BATCH][STORE_TOKEN_SIZE];
    size_t count;
    time_t now;
} reap_ctx_t;

static void collect_expired(rb_tree_node_t* node, void* ctx_ptr) {
    reap_ctx_t* ctx = ctx_ptr;
    const store_session_t* session = (const store_session_t*) node;
    if (ctx->count < REAP_BATCH && is_expired(session, ctx->now)) {
        memcpy(ctx->tokens[ctx->count++], session->token, STORE_TOKEN_SIZE);
    }
}

static size_t reap_locked(store_t* store, time_t now) {
    size_t reaped = 0;
    size_t collected;
    size_t removed;
    do {
        // The tree must not change during the traversal, so only collect first.
        reap_ctx_t ctx = {.now = now};
        rb_tree_for_each(&store->sessions, collect_expired, &ctx);
        removed = 0;
        for (size_t i = 0; i < ctx.count; i++) {
            if (rb_tree_node_remove(&store->sessions, ctx.tokens[i], (compare_fn) session_key_cmp)) {
                removed++;
            }
        }
        reaped += removed;
        collected = ctx.count;
        // Stop if a full batch made no progress, so we never spin under the lock.
    } while (collected == REAP_BATCH && removed > 0);
    return reaped;
}

static bool random_token(char token[STORE_TOKEN_SIZE]) {
    unsigned char bytes[TOKEN_RANDOM_BYTES];
    size_t filled = 0;
    while (filled < sizeof(bytes)) {
        ssize_t result = getrandom(bytes + filled, sizeof(bytes) - filled, 0);
        if (result < 0) {
            if (errno == EINTR) continue;
            return false;
        }
        filled += (size_t) result;
    }

    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < sizeof(bytes); i++) {
        token[2 * i] = hex[bytes[i] >> 4];
        token[2 * i + 1] = hex[bytes[i] & 0xf];
    }
    token[TOKEN_LENGTH] = '\0';
    memset(bytes, 0, sizeof(bytes));
    return true;
}

// Compares the whole zero padded buffer, so the time does not depend on where the passwords differ.
static bool password_matches(const store_user_t* user, const char* password) {
    size_t length = strnlen(password, STORE_PASSWORD_SIZE);
    unsigned char difference = 0;
    for (size_t i = 0; i < STORE_PASSWORD_SIZE; i++) {
        unsigned char given = i < length ? (unsigned char) password[i] : 0;
        difference |= given ^ (unsigned char) user->password[i];
    }
    return difference == 0;
}

store_status_t store_register(store_t* store, const char* username, const char* password) {
    if (store == NULL || !is_valid_username(username) || !is_valid_password(password)) {
        return STORE_INVALID;
    }

    store_status_t status = STORE_OK;
    pthread_mutex_lock(&store->store_mutex);
    if (find_user_locked(store, username) != NULL) {
        status = STORE_EXISTS;
    } else {
        store_user_t* user = (store_user_t*) rb_tree_node_alloc(&store->users, sizeof(store_user_t));
        if (user == NULL) {
            status = STORE_FULL;
        } else {
            zero_node_body(&user->node, sizeof(*user));
            strncpy(user->username, username, STORE_USERNAME_SIZE - 1);
            strncpy(user->password, password, STORE_PASSWORD_SIZE - 1);
            if (!rb_tree_node_insert(&store->users, (rb_tree_node_t*) user, (compare_fn) user_cmp)) {
                // Do not leak the slot.
                rb_tree_node_free(&store->users, (rb_tree_node_t*) user);
                status = STORE_EXISTS;
            }
        }
    }
    pthread_mutex_unlock(&store->store_mutex);
    return status;
}

store_status_t store_login(store_t* store, const char* username, const char* password, char token[STORE_TOKEN_SIZE]) {
    if (store == NULL || token == NULL || !is_valid_username(username) || !is_valid_password(password)) {
        return STORE_INVALID;
    }

    store_status_t status = STORE_OK;
    pthread_mutex_lock(&store->store_mutex);
    time_t now = store->now();

    const store_user_t* user = find_user_locked(store, username);
    if (user == NULL || !password_matches(user, password)) {
        status = STORE_BAD_CREDENTIALS;
        goto done;
    }

    store_session_t* session = (store_session_t*) rb_tree_node_alloc(&store->sessions, sizeof(store_session_t));
    if (session == NULL) {
        // Maybe there is room after dropping the expired sessions.
        reap_locked(store, now);
        session = (store_session_t*) rb_tree_node_alloc(&store->sessions, sizeof(store_session_t));
    }
    if (session == NULL) {
        status = STORE_FULL;
        goto done;
    }

    zero_node_body(&session->node, sizeof(*session));
    strncpy(session->username, username, STORE_USERNAME_SIZE - 1);
    session->created = now;
    session->last_seen = now;

    status = STORE_ERROR;
    for (int attempt = 0; attempt < TOKEN_ATTEMPTS; attempt++) {
        if (!random_token(session->token)) break;
        if (rb_tree_node_insert(&store->sessions, (rb_tree_node_t*) session, (compare_fn) session_cmp)) {
            status = STORE_OK;
            break;
        }
    }
    if (status != STORE_OK) {
        rb_tree_node_free(&store->sessions, (rb_tree_node_t*) session);
        goto done;
    }
    memcpy(token, session->token, STORE_TOKEN_SIZE);

done:
    pthread_mutex_unlock(&store->store_mutex);
    return status;
}

store_status_t store_logout(store_t* store, const char* token) {
    if (store == NULL || !is_valid_token(token)) return STORE_INVALID;

    pthread_mutex_lock(&store->store_mutex);
    int removed = rb_tree_node_remove(&store->sessions, token, (compare_fn) session_key_cmp);
    pthread_mutex_unlock(&store->store_mutex);
    return removed ? STORE_OK : STORE_NOT_FOUND;
}

store_status_t store_touch(store_t* store, const char* token, char username[STORE_USERNAME_SIZE]) {
    if (store == NULL || !is_valid_token(token)) return STORE_INVALID;

    store_status_t status = STORE_OK;
    pthread_mutex_lock(&store->store_mutex);
    time_t now = store->now();
    store_session_t* session = find_session_locked(store, token);
    if (session == NULL) {
        status = STORE_NOT_FOUND;
    } else if (is_expired(session, now)) {
        rb_tree_node_remove(&store->sessions, token, (compare_fn) session_key_cmp);
        status = STORE_EXPIRED;
    } else {
        session->last_seen = now;
        if (username != NULL) {
            memcpy(username, session->username, STORE_USERNAME_SIZE);
        }
    }
    pthread_mutex_unlock(&store->store_mutex);
    return status;
}

store_status_t store_session_borrow(store_t* store, const char* token, store_session_t** borrowed) {
    if (borrowed != NULL) *borrowed = NULL;
    if (store == NULL || borrowed == NULL || !is_valid_token(token)) return STORE_INVALID;

    store_status_t status = STORE_OK;
    pthread_mutex_lock(&store->store_mutex);
    time_t now = store->now();
    store_session_t* session = find_session_locked(store, token);
    if (session == NULL) {
        status = STORE_NOT_FOUND;
    } else if (is_expired(session, now)) {
        rb_tree_node_remove(&store->sessions, token, (compare_fn) session_key_cmp);
        status = STORE_EXPIRED;
    } else {
        session->last_seen = now;
        *borrowed = session;
    }
    pthread_mutex_unlock(&store->store_mutex);
    return status;
}

store_status_t store_metadata_add(store_t* store, const char* username, const char* value) {
    if (store == NULL || !is_valid_username(username) || !is_valid_metadata(value)) {
        return STORE_INVALID;
    }

    store_status_t status = STORE_OK;
    pthread_mutex_lock(&store->store_mutex);
    store_user_t* user = find_user_locked(store, username);
    if (user == NULL) {
        status = STORE_NOT_FOUND;
    } else if (user->metadata_count >= STORE_METADATA_MAX_ENTRIES) {
        status = STORE_LIMIT;
    } else {
        strncpy(user->metadata[user->metadata_count], value, STORE_METADATA_SIZE - 1);
        user->metadata_count++;
    }
    pthread_mutex_unlock(&store->store_mutex);
    return status;
}

store_status_t store_metadata_remove(store_t* store, const char* username, size_t index) {
    if (store == NULL || !is_valid_username(username)) return STORE_INVALID;

    store_status_t status = STORE_OK;
    pthread_mutex_lock(&store->store_mutex);
    store_user_t* user = find_user_locked(store, username);
    if (user == NULL || index >= user->metadata_count) {
        status = STORE_NOT_FOUND;
    } else {
        for (size_t i = index; i + 1 < user->metadata_count; i++) {
            memcpy(user->metadata[i], user->metadata[i + 1], STORE_METADATA_SIZE);
        }
        user->metadata_count--;
        memset(user->metadata[user->metadata_count], 0, STORE_METADATA_SIZE);
    }
    pthread_mutex_unlock(&store->store_mutex);
    return status;
}

store_status_t store_metadata_list(store_t* store, const char* username, char out[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE], size_t* count) {
    if (store == NULL || out == NULL || count == NULL || !is_valid_username(username)) {
        return STORE_INVALID;
    }

    store_status_t status = STORE_OK;
    pthread_mutex_lock(&store->store_mutex);
    const store_user_t* user = find_user_locked(store, username);
    if (user == NULL) {
        status = STORE_NOT_FOUND;
    } else {
        memcpy(out, user->metadata, sizeof(user->metadata));
        *count = user->metadata_count;
    }
    pthread_mutex_unlock(&store->store_mutex);
    return status;
}

typedef struct {
    store_session_info_t* out;
    size_t capacity;
    size_t count;
    time_t now;
} list_ctx_t;

static void collect_session_info(rb_tree_node_t* node, void* ctx_ptr) {
    list_ctx_t* ctx = ctx_ptr;
    const store_session_t* session = (const store_session_t*) node;
    if (ctx->count < ctx->capacity && !is_expired(session, ctx->now)) {
        store_session_info_t* info = &ctx->out[ctx->count++];
        memcpy(info->username, session->username, STORE_USERNAME_SIZE);
        info->created = session->created;
        info->last_seen = session->last_seen;
    }
}

store_status_t store_sessions_list(store_t* store, store_session_info_t* out, size_t capacity, size_t* count) {
    if (store == NULL || count == NULL || (out == NULL && capacity > 0)) return STORE_INVALID;

    pthread_mutex_lock(&store->store_mutex);
    list_ctx_t ctx = {.out = out, .capacity = capacity, .now = store->now()};
    rb_tree_for_each(&store->sessions, collect_session_info, &ctx);
    pthread_mutex_unlock(&store->store_mutex);

    *count = ctx.count;
    return STORE_OK;
}

size_t store_reap(store_t* store) {
    if (store == NULL) return 0;

    pthread_mutex_lock(&store->store_mutex);
    size_t reaped = reap_locked(store, store->now());
    pthread_mutex_unlock(&store->store_mutex);
    return reaped;
}
