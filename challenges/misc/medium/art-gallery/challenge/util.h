#pragma once

#include <stdbool.h>
#include <stddef.h>

struct mg_connection;

// Escapes `text` as the contents of a JSON string (without the surrounding
// quotes). Quotes, backslashes and control characters are escaped, and invalid
// UTF-8 is replaced by U+FFFD, so the output is always valid JSON.
//
// Like `snprintf`, this returns the length of the escaped text without the NUL
// terminator. It is written (NUL terminated) only if it fits into `out_size`,
// otherwise `out` starts with a NUL byte. Call with `out` NULL and `out_size` 0
// to get the required size.
size_t util_json_escape(const char* text, char* out, size_t out_size);

typedef enum {
    UTIL_PARAM_OK,
    UTIL_PARAM_MISSING,
    UTIL_PARAM_TOO_LONG,
    UTIL_PARAM_INVALID, // e.g. the decoded value contains a NUL byte
} util_param_status_t;

// Extracts and URL-decodes the variable `name` from `application/x-www-form-urlencoded`
// data, such as a request body or a query string. The value is NUL terminated and
// has to fit into `out_size` bytes including the terminator.
util_param_status_t util_form_param(const char* data, size_t data_len, const char* name, char* out, size_t out_size);

// The same for the query string of a request.
util_param_status_t util_query_param(const struct mg_connection* conn, const char* name, char* out, size_t out_size);

typedef enum {
    UTIL_BODY_OK,
    UTIL_BODY_TOO_LARGE,
    UTIL_BODY_ERROR,
} util_body_status_t;

// Reads the request body of at most `max_len` bytes. On success, `*body` is a
// NUL terminated buffer that the caller has to free, with `*length` bytes of data.
util_body_status_t util_read_body(struct mg_connection* conn, size_t max_len, char** body, size_t* length);

// Extracts the cookie `name` from the `Cookie` header. Returns `UTIL_PARAM_MISSING`
// if there is no such cookie, and `UTIL_PARAM_TOO_LONG` if it does not fit.
util_param_status_t util_get_cookie(const struct mg_connection* conn, const char* name, char* out, size_t out_size);

// Returns true if the `Content-Type` header has the media type `type` (case
// insensitive), optionally followed by parameters such as `; charset=utf-8`.
bool util_has_content_type(const struct mg_connection* conn, const char* type);
