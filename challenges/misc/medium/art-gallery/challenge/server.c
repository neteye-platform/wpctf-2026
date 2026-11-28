#include <civetweb.h>
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <time.h>

#include "image.h"
#include "png_load.h"
#include "store.h"
#include "util.h"

#define DEFAULT_PORT "5000"
#define LISTEN_ADDRESS "127.0.0.1"
#define NUM_THREADS "8"
#define REQUEST_TIMEOUT_MS "10000"

#define MAX_USERS 1024
#define MAX_SESSIONS 1024
#define REAP_INTERVAL_SECONDS 30

// Generate endpoint limits and defaults.
#define MAX_PNG_BODY_SIZE ((size_t) 8 * 1024 * 1024)
#define MAX_IMAGE_SIDE 512
#define MIN_TRIANGLES 1
#define MAX_TRIANGLES 2000
#define DEFAULT_TRIANGLES 100
#define MIN_TRIES 1
#define MAX_TRIES 500
#define DEFAULT_TRIES 100

// A generation can take over 10 seconds, and only one runs at a time. Requests that wait for
// it occupy a CivetWeb worker each, so too many of them would starve the rest of the API.
// At most this many generate requests are in flight (one running, the others queued).
#define MAX_GENERATE_INFLIGHT 3
#define GENERATE_RETRY_AFTER_SECONDS 5

static store_t store;

// `srand` and `rand` are global, and decoding a large PNG needs a lot of memory.
// So only one image is decoded and generated at a time.
static pthread_mutex_t generate_mutex = PTHREAD_MUTEX_INITIALIZER;

// The number of generate requests that are running or waiting, guarded by its own mutex.
static pthread_mutex_t inflight_mutex = PTHREAD_MUTEX_INITIALIZER;
static unsigned generate_inflight = 0;

// Responses

static void send_json_with_headers(struct mg_connection* conn, int status, const char* extra_headers, const char* body);

static void send_json(struct mg_connection* conn, int status, const char* body) {
    send_json_with_headers(conn, status, "", body);
}

// `extra_headers` is either empty or consists of complete lines ending in "\r\n".
static void send_json_with_headers(struct mg_connection* conn, int status, const char* extra_headers, const char* body) {
    size_t length = strlen(body);
    mg_printf(
        conn,
        "HTTP/1.1 %d %s\r\n"
        "Content-Type: application/json\r\n"
        "Content-Length: %zu\r\n"
        "Cache-Control: no-store\r\n"
        "X-Content-Type-Options: nosniff\r\n"
        "Connection: close\r\n"
        "%s"
        "\r\n",
        status, mg_get_response_code_text(conn, status), length, extra_headers
    );
    mg_write(conn, body, length);
}

static void send_error_with_headers(struct mg_connection* conn, int status, const char* extra_headers, const char* message) {
    char escaped[256];
    if (util_json_escape(message, escaped, sizeof(escaped)) >= sizeof(escaped)) {
        escaped[0] = '\0';
    }

    char body[320];
    snprintf(body, sizeof(body), "{\"error\":\"%s\"}", escaped);
    send_json_with_headers(conn, status, extra_headers, body);
}

static void send_error(struct mg_connection* conn, int status, const char* message) {
    send_error_with_headers(conn, status, "", message);
}

// Routes

typedef void (*route_fn)(struct mg_connection* conn, const struct mg_request_info* request);

typedef struct {
    const char* method;
    const char* path;
    route_fn handler;
} route_t;

static void route_health(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    send_json(conn, 200, "{\"ok\":true}");
}

// Request helpers

#define MAX_FORM_BODY_SIZE (4 * 1024)
#define SESSION_COOKIE "session"
#define SET_SESSION_COOKIE_FORMAT "Set-Cookie: " SESSION_COOKIE "=%s; HttpOnly; SameSite=Strict; Path=/\r\n"
#define CLEAR_SESSION_COOKIE "Set-Cookie: " SESSION_COOKIE "=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/\r\n"

// Maps a store status to a response. Only used for statuses that are not success.
static void send_store_error(struct mg_connection* conn, store_status_t status) {
    switch (status) {
        case STORE_INVALID: send_error(conn, 400, "invalid input"); break;
        case STORE_EXISTS: send_error(conn, 409, "already exists"); break;
        case STORE_NOT_FOUND: send_error(conn, 404, "not found"); break;
        case STORE_BAD_CREDENTIALS: send_error(conn, 401, "invalid username or password"); break;
        case STORE_EXPIRED: send_error(conn, 401, "session expired"); break;
        case STORE_FULL: send_error(conn, 503, "server is full, try again later"); break;
        case STORE_LIMIT: send_error(conn, 409, "limit reached"); break;
        case STORE_OK:
        case STORE_ERROR:
        default: send_error(conn, 500, "internal error"); break;
    }
}

// A request body of `application/x-www-form-urlencoded`. The password in it is wiped on release.
typedef struct {
    char* data;
    size_t length;
} form_body_t;

static void form_body_release(form_body_t* body) {
    if (body->data != NULL) {
        explicit_bzero(body->data, body->length);
        free(body->data);
    }
    *body = (form_body_t) {0};
}

// Reads a small form body. Sends the error response and returns false on failure.
static bool read_form_body(struct mg_connection* conn, form_body_t* body) {
    *body = (form_body_t) {0};
    if (!util_has_content_type(conn, "application/x-www-form-urlencoded")) {
        send_error(conn, 415, "expected content type application/x-www-form-urlencoded");
        return false;
    }

    switch (util_read_body(conn, MAX_FORM_BODY_SIZE, &body->data, &body->length)) {
        case UTIL_BODY_OK: return true;
        case UTIL_BODY_TOO_LARGE: send_error(conn, 413, "request body too large"); return false;
        case UTIL_BODY_ERROR: send_error(conn, 400, "could not read request body"); return false;
    }
    send_error(conn, 500, "internal error");
    return false;
}

// Reads a required field of the form. Sends the error response and returns false on failure.
static bool get_form_field(struct mg_connection* conn, const form_body_t* body, const char* name, char* out, size_t out_size) {
    util_param_status_t status = util_form_param(body->data, body->length, name, out, out_size);
    if (status == UTIL_PARAM_OK) return true;

    char message[64];
    snprintf(message, sizeof(message), "%s field '%s'", status == UTIL_PARAM_MISSING ? "missing" : "invalid", name);
    send_error(conn, 400, message);
    return false;
}

// Requires a valid session. On success, refreshes it and copies the username (and optionally
// the token). Otherwise sends a 401, and clears the cookie unless there was none.
static bool require_session(struct mg_connection* conn, char username[STORE_USERNAME_SIZE], char token[STORE_TOKEN_SIZE]) {
    char cookie[STORE_TOKEN_SIZE];
    util_param_status_t cookie_status = util_get_cookie(conn, SESSION_COOKIE, cookie, sizeof(cookie));
    if (cookie_status == UTIL_PARAM_MISSING) {
        send_error(conn, 401, "not logged in");
        return false;
    }

    store_status_t status = cookie_status == UTIL_PARAM_OK ? store_touch(&store, cookie, username) : STORE_INVALID;
    if (status == STORE_OK) {
        if (token != NULL) memcpy(token, cookie, STORE_TOKEN_SIZE);
        return true;
    }

    const char* message = status == STORE_EXPIRED ? "session expired" : "not logged in";
    send_error_with_headers(conn, 401, CLEAR_SESSION_COOKIE, message);
    return false;
}

// Requires a valid session and returns a borrowed pointer to its tree node.
static bool require_session_ref(struct mg_connection* conn, store_session_t** session) {
    char cookie[STORE_TOKEN_SIZE];
    util_param_status_t cookie_status = util_get_cookie(conn, SESSION_COOKIE, cookie, sizeof(cookie));
    if (cookie_status == UTIL_PARAM_MISSING) {
        send_error(conn, 401, "not logged in");
        return false;
    }

    store_status_t status = cookie_status == UTIL_PARAM_OK ? store_session_borrow(&store, cookie, session) : STORE_INVALID;
    if (status == STORE_OK) return true;

    const char* message = status == STORE_EXPIRED ? "session expired" : "not logged in";
    send_error_with_headers(conn, 401, CLEAR_SESSION_COOKIE, message);
    return false;
}

static void send_username(struct mg_connection* conn, int status, const char* extra_headers, const char* username) {
    char escaped[STORE_USERNAME_SIZE * 6 + 1];
    char body[sizeof(escaped) + 32];
    if (util_json_escape(username, escaped, sizeof(escaped)) >= sizeof(escaped)) {
        send_error(conn, 500, "internal error");
        return;
    }
    snprintf(body, sizeof(body), "{\"username\":\"%s\"}", escaped);
    send_json_with_headers(conn, status, extra_headers, body);
}

// Reads `username` and `password` from the form. Sends the error response and returns false on failure.
static bool read_credentials(struct mg_connection* conn, char username[STORE_USERNAME_SIZE], char password[STORE_PASSWORD_SIZE]) {
    form_body_t body;
    if (!read_form_body(conn, &body)) return false;

    bool ok = get_form_field(conn, &body, "username", username, STORE_USERNAME_SIZE) &&
              get_form_field(conn, &body, "password", password, STORE_PASSWORD_SIZE);
    form_body_release(&body);
    if (!ok) explicit_bzero(password, STORE_PASSWORD_SIZE);
    return ok;
}

// Auth routes

static void route_register(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE], password[STORE_PASSWORD_SIZE];
    if (!read_credentials(conn, username, password)) return;

    store_status_t status = store_register(&store, username, password);
    explicit_bzero(password, sizeof(password));
    if (status != STORE_OK) {
        send_store_error(conn, status);
        return;
    }
    send_username(conn, 201, "", username);
}

static void route_login(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE], password[STORE_PASSWORD_SIZE];
    if (!read_credentials(conn, username, password)) return;

    char token[STORE_TOKEN_SIZE];
    store_status_t status = store_login(&store, username, password, token);
    explicit_bzero(password, sizeof(password));
    if (status != STORE_OK) {
        // A well-formed request with an invalid username (e.g. markup) is just a failed login.
        send_store_error(conn, status == STORE_INVALID ? STORE_BAD_CREDENTIALS : status);
        return;
    }

    char headers[128];
    int length = snprintf(headers, sizeof(headers), SET_SESSION_COOKIE_FORMAT, token);
    explicit_bzero(token, sizeof(token));
    if (length < 0 || (size_t) length >= sizeof(headers)) {
        send_error(conn, 500, "internal error");
    } else {
        send_username(conn, 200, headers, username);
    }
    explicit_bzero(headers, sizeof(headers));
}

static void route_logout(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE], token[STORE_TOKEN_SIZE];
    if (!require_session(conn, username, token)) return;

    store_status_t status = store_logout(&store, token);
    explicit_bzero(token, sizeof(token));
    // Someone else (the reaper, another logout request) may have removed it first, which is fine.
    if (status != STORE_OK && status != STORE_NOT_FOUND) {
        send_store_error(conn, status);
        return;
    }
    send_json_with_headers(conn, 200, CLEAR_SESSION_COOKIE, "{\"ok\":true}");
}

// Builds JSON into a buffer of a size that is known up front. Every append is bounds-checked, and
// after the first failure all further appends are no-ops (`ok` stays false).
typedef struct {
    char* data;
    size_t size;
    size_t used;
    bool ok;
} json_builder_t;

static void json_text(json_builder_t* builder, const char* text) {
    size_t length = strlen(text);
    if (builder->ok && length < builder->size - builder->used) {
        memcpy(builder->data + builder->used, text, length);
        builder->used += length;
    } else {
        builder->ok = false;
    }
}

static void json_escaped(json_builder_t* builder, const char* text) {
    size_t needed = util_json_escape(text, builder->ok ? builder->data + builder->used : NULL, builder->ok ? builder->size - builder->used : 0);
    if (builder->ok && needed < builder->size - builder->used) {
        builder->used += needed;
    } else {
        builder->ok = false;
    }
}

// Sends the metadata strings as a JSON array. If `username` is not NULL, the response
// is instead the object `{"username":…,"metadata":[…]}`.
static void send_metadata(
    struct mg_connection* conn,
    const char* username,
    char metadata[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE],
    size_t count
) {
    static const char prefix[] = "{\"username\":\"";
    static const char middle[] = "\",\"metadata\":";
    static const char suffix[] = "}";

    // The fixed text, the username, and every entry with its quotes and comma. The sizeof()s
    // include the NUL terminators, which leaves room for the final one.
    size_t size = sizeof(prefix) + sizeof(middle) + sizeof(suffix) + 2;
    if (username != NULL) size += util_json_escape(username, NULL, 0);
    for (size_t i = 0; i < count; i++) {
        size += util_json_escape(metadata[i], NULL, 0) + 3;
    }

    json_builder_t builder = {.data = malloc(size), .size = size, .ok = true};
    if (builder.data == NULL) {
        send_error(conn, 500, "internal error");
        return;
    }

    if (username != NULL) {
        json_text(&builder, prefix);
        json_escaped(&builder, username);
        json_text(&builder, middle);
    }
    json_text(&builder, "[");
    for (size_t i = 0; i < count; i++) {
        if (i > 0) json_text(&builder, ",");
        json_text(&builder, "\"");
        json_escaped(&builder, metadata[i]);
        json_text(&builder, "\"");
    }
    json_text(&builder, "]");
    if (username != NULL) json_text(&builder, suffix);

    if (builder.ok) {
        builder.data[builder.used] = '\0';
        send_json(conn, 200, builder.data);
    } else {
        send_error(conn, 500, "internal error");
    }
    free(builder.data);
}

// Sends the current list of the user, either as the plain array or inside the `me` object.
static void send_metadata_of(struct mg_connection* conn, const char* username, bool with_username) {
    char metadata[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE];
    size_t count = 0;
    store_status_t status = store_metadata_list(&store, username, metadata, &count);
    if (status != STORE_OK) {
        send_store_error(conn, status);
        return;
    }
    send_metadata(conn, with_username ? username : NULL, metadata, count);
}

static void route_me(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE];
    if (!require_session(conn, username, NULL)) return;

    send_metadata_of(conn, username, true);
}

// Profile metadata routes

static void route_metadata_list(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE];
    if (!require_session(conn, username, NULL)) return;

    send_metadata_of(conn, username, false);
}

// Appends the form field `value`, and responds (with 200) with the updated list.
static void route_metadata_add(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE];
    if (!require_session(conn, username, NULL)) return;

    form_body_t body;
    if (!read_form_body(conn, &body)) return;
    char value[STORE_METADATA_SIZE];
    bool ok = get_form_field(conn, &body, "value", value, sizeof(value));
    form_body_release(&body);
    if (!ok) return;

    store_status_t status = store_metadata_add(&store, username, value);
    if (status != STORE_OK) {
        send_store_error(conn, status);
        return;
    }
    send_metadata_of(conn, username, false);
}

// Parses a strict decimal number of at most 4 digits: no sign, no whitespace, no other characters.
static bool parse_index(const char* text, size_t* index) {
    size_t length = strlen(text);
    if (length == 0 || length > 4) return false;

    size_t value = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] < '0' || text[i] > '9') return false;
        value = value * 10 + (size_t) (text[i] - '0');
    }
    *index = value;
    return true;
}

// Removes the entry at the query parameter `index`, and responds (with 200) with the updated list.
static void route_metadata_delete(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE];
    if (!require_session(conn, username, NULL)) return;

    char text[16];
    size_t index = 0;
    if (util_query_param(conn, "index", text, sizeof(text)) != UTIL_PARAM_OK || !parse_index(text, &index)) {
        send_error(conn, 400, "invalid or missing 'index'");
        return;
    }

    store_status_t status = store_metadata_remove(&store, username, index);
    if (status != STORE_OK) {
        send_store_error(conn, status);
        return;
    }
    send_metadata_of(conn, username, false);
}

// Sessions route

static void json_integer(json_builder_t* builder, intmax_t value) {
    char text[32];
    int length = snprintf(text, sizeof(text), "%" PRIdMAX, value);
    if (length < 0 || (size_t) length >= sizeof(text)) {
        builder->ok = false;
        return;
    }
    json_text(builder, text);
}

// Most recently seen first. Ties are broken by username and creation time, so the order is deterministic.
static int compare_sessions(const void* lhs_ptr, const void* rhs_ptr) {
    const store_session_info_t* lhs = lhs_ptr;
    const store_session_info_t* rhs = rhs_ptr;
    if (lhs->last_seen != rhs->last_seen) return lhs->last_seen < rhs->last_seen ? 1 : -1;

    int by_name = strcmp(lhs->username, rhs->username);
    if (by_name != 0) return by_name;
    if (lhs->created != rhs->created) return lhs->created < rhs->created ? 1 : -1;
    return 0;
}

// Lists the active sessions, without their tokens.
static void route_sessions(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    char username[STORE_USERNAME_SIZE];
    if (!require_session(conn, username, NULL)) return;

    store_session_info_t* sessions = malloc(MAX_SESSIONS * sizeof(*sessions));
    if (sessions == NULL) {
        send_error(conn, 500, "internal error");
        return;
    }
    size_t count = 0;
    store_status_t status = store_sessions_list(&store, sessions, MAX_SESSIONS, &count);
    if (status != STORE_OK) {
        free(sessions);
        send_store_error(conn, status);
        return;
    }
    qsort(sessions, count, sizeof(*sessions), compare_sessions);

    // Per entry: the fixed text (about 50 bytes), two numbers of at most 20 characters, the
    // escaped username, and a comma. Plus the brackets and the NUL terminator.
    size_t size = 3;
    for (size_t i = 0; i < count; i++) {
        size += 128 + util_json_escape(sessions[i].username, NULL, 0);
    }

    json_builder_t builder = {.data = malloc(size), .size = size, .ok = true};
    if (builder.data == NULL) {
        free(sessions);
        send_error(conn, 500, "internal error");
        return;
    }

    json_text(&builder, "[");
    for (size_t i = 0; i < count; i++) {
        if (i > 0) json_text(&builder, ",");
        json_text(&builder, "{\"username\":\"");
        json_escaped(&builder, sessions[i].username);
        json_text(&builder, "\",\"session_created\":");
        json_integer(&builder, (intmax_t) sessions[i].created);
        json_text(&builder, ",\"last_seen\":");
        json_integer(&builder, (intmax_t) sessions[i].last_seen);
        json_text(&builder, "}");
    }
    json_text(&builder, "]");
    free(sessions);

    if (builder.ok) {
        builder.data[builder.used] = '\0';
        send_json(conn, 200, builder.data);
    } else {
        send_error(conn, 500, "internal error");
    }
    free(builder.data);
}

// Generate route

static void send_svg(struct mg_connection* conn, const char* svg) {
    size_t length = strlen(svg);
    mg_printf(
        conn,
        "HTTP/1.1 200 OK\r\n"
        "Content-Type: image/svg+xml\r\n"
        "Content-Length: %zu\r\n"
        "Content-Disposition: inline; filename=\"art-gallery.svg\"\r\n"
        "Cache-Control: no-store\r\n"
        "X-Content-Type-Options: nosniff\r\n"
        "Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; sandbox\r\n"
        "Connection: close\r\n"
        "\r\n",
        length
    );
    mg_write(conn, svg, length);
}

// Parses a strict decimal number: 1 to 10 digits, no sign, no whitespace, no other characters.
static bool parse_u32(const char* text, uint32_t* value) {
    size_t length = strlen(text);
    if (length == 0 || length > 10) return false;

    uint64_t result = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] < '0' || text[i] > '9') return false;
        result = result * 10 + (uint64_t) (text[i] - '0');
    }
    if (result > UINT32_MAX) return false;
    *value = (uint32_t) result;
    return true;
}

// Reads the optional query parameter `name` within [minimum, maximum]. Sends a 400 and returns false if invalid.
static bool get_u32_param(struct mg_connection* conn, const char* name, uint32_t fallback, uint32_t minimum, uint32_t maximum, uint32_t* out) {
    char text[16];
    util_param_status_t status = util_query_param(conn, name, text, sizeof(text));
    *out = fallback;
    if (status == UTIL_PARAM_MISSING) return true;

    if (status != UTIL_PARAM_OK || !parse_u32(text, out) || *out < minimum || *out > maximum) {
        char message[96];
        snprintf(message, sizeof(message), "invalid '%s', expected a number from %u to %u", name, minimum, maximum);
        send_error(conn, 400, message);
        return false;
    }
    return true;
}

// A random non-zero seed (zero means "do not seed" for the generator).
static uint32_t random_seed(void) {
    uint32_t seed = 0;
    if (getrandom(&seed, sizeof(seed), 0) != (ssize_t) sizeof(seed)) {
        seed = (uint32_t) time(NULL);
    }
    return seed != 0 ? seed : 1;
}

static void send_png_error(struct mg_connection* conn, const char* error) {
    if (error == NULL) {
        send_error(conn, 400, "invalid PNG");
    } else if (strcmp(error, "PNG has too many pixels") == 0) {
        send_error(conn, 413, error);
    } else if (strcmp(error, "out of memory") == 0) {
        send_error(conn, 503, "server is out of memory, try again later");
    } else {
        // The messages of the PNG loader are static strings.
        send_error(conn, 400, error);
    }
}

// Takes one of the in-flight slots, returns false if all of them are in use.
static bool generate_slot_acquire(void) {
    pthread_mutex_lock(&inflight_mutex);
    bool acquired = generate_inflight < MAX_GENERATE_INFLIGHT;
    if (acquired) generate_inflight++;
    pthread_mutex_unlock(&inflight_mutex);
    return acquired;
}

static void generate_slot_release(void) {
    pthread_mutex_lock(&inflight_mutex);
    generate_inflight--;
    pthread_mutex_unlock(&inflight_mutex);
}

// Reads the PNG, generates the SVG and responds. Runs while holding an in-flight slot.
static void generate_admitted(struct mg_connection* conn, store_session_t* session, uint32_t seed, uint32_t tries, uint32_t triangles) {
    // Read the body before taking the generate lock, so a slow upload does not block others.
    char* body = NULL;
    size_t body_length = 0;
    switch (util_read_body(conn, MAX_PNG_BODY_SIZE, &body, &body_length)) {
        case UTIL_BODY_OK: break;
        case UTIL_BODY_TOO_LARGE: send_error(conn, 413, "request body too large"); return;
        case UTIL_BODY_ERROR: send_error(conn, 400, "could not read request body"); return;
    }

    pthread_mutex_lock(&generate_mutex);
    image_t image = {0};
    uint32_t original_width = 0, original_height = 0;
    const char* error = NULL;
    bool loaded = png_load_from_memory((const unsigned char*) body, body_length, MAX_IMAGE_SIDE, &image, &original_width, &original_height, &error);
    free(body);
    if (!loaded) {
        pthread_mutex_unlock(&generate_mutex);
        send_png_error(conn, error);
        return;
    }

    canvas_t canvas = generate_image_triangles(&image, seed, tries, triangles);
    image_free(&image);
    canvas.output_dimensions = (point_t) {.x = (float) original_width, .y = (float) original_height};

    // Load the account's profile strings after generation completes.
    char metadata[STORE_METADATA_MAX_ENTRIES][STORE_METADATA_SIZE];
    size_t metadata_count = 0;
    store_status_t status = store_metadata_list(&store, session->username, metadata, &metadata_count);
    if (status != STORE_OK) {
        canvas_free(&canvas);
        pthread_mutex_unlock(&generate_mutex);
        send_store_error(conn, status);
        return;
    }
    const char* metadata_pointers[STORE_METADATA_MAX_ENTRIES];
    for (size_t i = 0; i < metadata_count; i++) metadata_pointers[i] = metadata[i];

    char* svg = render_image_to_svg(&canvas, metadata_pointers, metadata_count);
    canvas_free(&canvas);
    pthread_mutex_unlock(&generate_mutex);

    // Sending can be slow, so it happens outside of the lock.
    if (svg == NULL) {
        send_error(conn, 500, "could not render the image");
        return;
    }
    send_svg(conn, svg);
    free(svg);
}

// Turns the PNG in the request body into an SVG of triangles.
static void route_generate(struct mg_connection* conn, const struct mg_request_info* request) {
    (void) request;
    store_session_t* session = NULL;
    if (!require_session_ref(conn, &session)) return;

    if (!util_has_content_type(conn, "image/png")) {
        send_error(conn, 415, "expected content type image/png");
        return;
    }

    uint32_t triangles, tries, seed;
    if (!get_u32_param(conn, "triangles", DEFAULT_TRIANGLES, MIN_TRIANGLES, MAX_TRIANGLES, &triangles) ||
        !get_u32_param(conn, "tries", DEFAULT_TRIES, MIN_TRIES, MAX_TRIES, &tries) ||
        !get_u32_param(conn, "seed", 0, 0, UINT32_MAX, &seed)) {
        return;
    }
    if (seed == 0) seed = random_seed();

    // Admission control happens before the body is read, so rejected requests are cheap.
    // Everything after this point goes through `generate_admitted`, so the slot is always released.
    if (!generate_slot_acquire()) {
        char headers[32];
        snprintf(headers, sizeof(headers), "Retry-After: %d\r\n", GENERATE_RETRY_AFTER_SECONDS);
        send_error_with_headers(conn, 503, headers, "busy, try again");
        return;
    }
    generate_admitted(conn, session, seed, tries, triangles);
    generate_slot_release();
}

// The route table.
static const route_t routes[] = {
    {"GET", "/api/health", route_health},
    {"POST", "/api/register", route_register},
    {"POST", "/api/login", route_login},
    {"POST", "/api/logout", route_logout},
    {"GET", "/api/me", route_me},
    {"GET", "/api/profile/metadata", route_metadata_list},
    {"POST", "/api/profile/metadata", route_metadata_add},
    {"DELETE", "/api/profile/metadata", route_metadata_delete},
    {"GET", "/api/sessions", route_sessions},
    {"POST", "/api/generate", route_generate},
};

static int api_handler(struct mg_connection* conn, void* cbdata) {
    (void) cbdata;
    const struct mg_request_info* request = mg_get_request_info(conn);
    const char* path = request->local_uri;
    if (path == NULL || request->request_method == NULL) {
        send_error(conn, 400, "bad request");
        return 1;
    }

    // A `%00` in the URL is decoded to a NUL byte, which ends the path for the
    // comparison below: `/api/health%00x` is handled as `/api/health`. Harmless,
    // since the rest of the path is never used.

    // Collect the allowed methods for the path, to answer with 405 if the method is wrong.
    char allow[64] = "";
    for (size_t i = 0; i < sizeof(routes) / sizeof(routes[0]); i++) {
        if (strcmp(routes[i].path, path) != 0) continue;

        if (strcmp(routes[i].method, request->request_method) == 0) {
            routes[i].handler(conn, request);
            return 1;
        }
        if (allow[0] != '\0') strncat(allow, ", ", sizeof(allow) - strlen(allow) - 1);
        strncat(allow, routes[i].method, sizeof(allow) - strlen(allow) - 1);
    }

    if (allow[0] != '\0') {
        char headers[128];
        snprintf(headers, sizeof(headers), "Allow: %s\r\n", allow);
        send_error_with_headers(conn, 405, headers, "method not allowed");
    } else {
        send_error(conn, 404, "not found");
    }
    return 1;
}

// Reaper: removes expired sessions periodically, and stops promptly on shutdown.

typedef struct {
    pthread_mutex_t mutex;
    pthread_cond_t wakeup;
    bool stop;
} reaper_t;

static void* reaper_thread(void* ptr) {
    reaper_t* reaper = ptr;

    pthread_mutex_lock(&reaper->mutex);
    while (!reaper->stop) {
        struct timespec deadline;
        clock_gettime(CLOCK_MONOTONIC, &deadline);
        deadline.tv_sec += REAP_INTERVAL_SECONDS;

        int result = 0;
        while (!reaper->stop && result != ETIMEDOUT) {
            result = pthread_cond_timedwait(&reaper->wakeup, &reaper->mutex, &deadline);
        }
        if (reaper->stop) break;

        pthread_mutex_unlock(&reaper->mutex);
        size_t reaped = store_reap(&store);
        if (reaped > 0) fprintf(stderr, "reaped %zu expired sessions\n", reaped);
        pthread_mutex_lock(&reaper->mutex);
    }
    pthread_mutex_unlock(&reaper->mutex);
    return NULL;
}

static bool reaper_start(reaper_t* reaper, pthread_t* thread) {
    pthread_condattr_t attributes;
    if (pthread_condattr_init(&attributes) != 0) return false;
    if (pthread_condattr_setclock(&attributes, CLOCK_MONOTONIC) != 0) {
        pthread_condattr_destroy(&attributes);
        return false;
    }

    *reaper = (reaper_t) {.mutex = PTHREAD_MUTEX_INITIALIZER};
    int result = pthread_cond_init(&reaper->wakeup, &attributes);
    pthread_condattr_destroy(&attributes);
    if (result != 0) return false;

    if (pthread_create(thread, NULL, reaper_thread, reaper) != 0) {
        pthread_cond_destroy(&reaper->wakeup);
        return false;
    }
    return true;
}

static void reaper_stop(reaper_t* reaper, pthread_t thread) {
    pthread_mutex_lock(&reaper->mutex);
    reaper->stop = true;
    pthread_cond_signal(&reaper->wakeup);
    pthread_mutex_unlock(&reaper->mutex);

    pthread_join(thread, NULL);
    pthread_cond_destroy(&reaper->wakeup);
    pthread_mutex_destroy(&reaper->mutex);
}

// Startup and shutdown

static bool get_port(char* port, size_t size) {
    const char* env = getenv("API_PORT");
    if (env == NULL || env[0] == '\0') env = DEFAULT_PORT;

    char* end = NULL;
    errno = 0;
    long value = strtol(env, &end, 10);
    if (errno != 0 || *end != '\0' || value < 1 || value > 65535) {
        fprintf(stderr, "Invalid API_PORT '%s'\n", env);
        return false;
    }
    snprintf(port, size, "%ld", value);
    return true;
}

int main(void) {
    char port[16];
    if (!get_port(port, sizeof(port))) return 1;
    char listening_ports[64];
    snprintf(listening_ports, sizeof(listening_ports), "%s:%s", LISTEN_ADDRESS, port);

    // Block the signals in all threads, `sigwait` below picks them up in the main thread.
    sigset_t signals;
    sigemptyset(&signals);
    sigaddset(&signals, SIGINT);
    sigaddset(&signals, SIGTERM);
    pthread_sigmask(SIG_BLOCK, &signals, NULL);

    if (store_init(&store, MAX_USERS, MAX_SESSIONS, NULL) != STORE_OK) {
        fprintf(stderr, "Could not initialize the store\n");
        return 1;
    }

    mg_init_library(0);

    reaper_t reaper;
    pthread_t reaper_handle;
    if (!reaper_start(&reaper, &reaper_handle)) {
        fprintf(stderr, "Could not start the reaper thread\n");
        mg_exit_library();
        store_destroy(&store);
        return 1;
    }

    const char* options[] = {
        "listening_ports", listening_ports,
        "num_threads", NUM_THREADS,
        "request_timeout_ms", REQUEST_TIMEOUT_MS,
        NULL,
    };
    struct mg_callbacks callbacks = {0};
    struct mg_context* context = mg_start(&callbacks, NULL, options);
    if (context == NULL) {
        fprintf(stderr, "Could not start the server on %s\n", listening_ports);
        reaper_stop(&reaper, reaper_handle);
        mg_exit_library();
        store_destroy(&store);
        return 1;
    }
    mg_set_request_handler(context, "/api", api_handler, NULL);
    fprintf(stderr, "Listening on %s\n", listening_ports);

    int signal_number = 0;
    sigwait(&signals, &signal_number);
    fprintf(stderr, "Received signal %d, shutting down\n", signal_number);

    mg_stop(context);
    reaper_stop(&reaper, reaper_handle);
    mg_exit_library();
    store_destroy(&store);
    return 0;
}
