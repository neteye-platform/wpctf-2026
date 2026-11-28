#pragma once

#include <pthread.h>
#include <stdbool.h>
#include <stddef.h>
#include <time.h>

#include "rb_tree.h"

// Sizes of the buffers that the API fills in or reads from, including the NUL terminator.
#define STORE_USERNAME_SIZE 32
#define STORE_PASSWORD_SIZE 64
#define STORE_TOKEN_SIZE 33
#define STORE_METADATA_MAX_ENTRIES 8
#define STORE_METADATA_SIZE 128

// A session expires if it was idle for more than this many seconds.
#define STORE_SESSION_TIMEOUT 300

typedef enum {
    STORE_OK,
    STORE_INVALID,          // A NULL or malformed argument.
    STORE_EXISTS,           // The user already exists.
    STORE_NOT_FOUND,        // Unknown user, session or metadata index.
    STORE_BAD_CREDENTIALS,  // Unknown user or wrong password.
    STORE_EXPIRED,          // The session was idle for too long and is now removed.
    STORE_FULL,             // No room for another user or session.
    STORE_LIMIT,            // Too many metadata entries.
    STORE_ERROR,            // Internal error (random source, initialization).
} store_status_t;

typedef struct {
    rb_tree_node_t node;
    char username[STORE_USERNAME_SIZE];
    char password[STORE_PASSWORD_SIZE]; // plaintext for now, zero padded
    char metadata[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE];
    size_t metadata_count;
} store_user_t;

typedef struct {
    rb_tree_node_t node;
    char token[STORE_TOKEN_SIZE];
    char username[STORE_USERNAME_SIZE];
    time_t created;
    time_t last_seen;
} store_session_t;

// A copy of a session without its token.
typedef struct {
    char username[STORE_USERNAME_SIZE];
    time_t created;
    time_t last_seen;
} store_session_info_t;

// The store is thread-safe. `store_mutex` guards both trees and is only held
// briefly. Treat the fields as private.
typedef struct {
    pthread_mutex_t store_mutex;
    rb_tree_t users;    // keyed by username
    rb_tree_t sessions; // keyed by token
    time_t (*now)(void);
} store_t;

// `max_users` and `max_sessions` are fixed capacities. `now` returns the
// current time in seconds and can be injected for tests, NULL uses `time`.
store_status_t store_init(store_t* store, size_t max_users, size_t max_sessions, time_t (*now)(void));
void store_destroy(store_t* store);

// Usernames are 1..31 bytes of [A-Za-z0-9_.-], passwords are 1..63 bytes.
store_status_t store_register(store_t* store, const char* username, const char* password);

// Creates a session and writes its token (32 hex characters) to `token`.
// If the session store is full, expired sessions are reaped first.
store_status_t store_login(store_t* store, const char* username, const char* password, char token[STORE_TOKEN_SIZE]);
store_status_t store_logout(store_t* store, const char* token);

// Refreshes `last_seen` of a session and copies the username (optional).
// Returns STORE_EXPIRED and removes the session if it was idle for too long.
store_status_t store_touch(store_t* store, const char* token, char username[STORE_USERNAME_SIZE]);

// Refreshes a session and returns its tree node through `session`. The pointer
// refers to storage owned by the session tree and is returned after unlocking.
// It may be removed or reused by another request as soon as this function returns.
store_status_t store_session_borrow(store_t* store, const char* token, store_session_t** session);

// Profile strings of a user: 1..127 bytes each, at most 8 entries.
store_status_t store_metadata_add(store_t* store, const char* username, const char* value);
store_status_t store_metadata_remove(store_t* store, const char* username, size_t index);
store_status_t store_metadata_list(store_t* store, const char* username, char out[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE], size_t* count);

// Copies the sessions that have not expired (at most `capacity`) to `out`.
store_status_t store_sessions_list(store_t* store, store_session_info_t* out, size_t capacity, size_t* count);

// Removes all expired sessions and returns how many there were.
size_t store_reap(store_t* store);
