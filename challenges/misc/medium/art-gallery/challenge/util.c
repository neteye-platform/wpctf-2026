#include <civetweb.h>
#include <strings.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "util.h"

// Decodes one UTF-8 sequence, returns the number of bytes consumed (at least 1).
// The code point is 0xFFFFFFFF if the sequence is invalid (overlong, surrogate,
// out of range or truncated).
static size_t utf8_decode(const unsigned char* text, size_t remaining, uint32_t* code_point) {
    *code_point = 0xFFFFFFFF;
    unsigned char first = text[0];
    if (first < 0x80) {
        *code_point = first;
        return 1;
    }

    size_t length;
    uint32_t value;
    uint32_t minimum;
    if ((first & 0xE0) == 0xC0) {
        length = 2; value = first & 0x1F; minimum = 0x80;
    } else if ((first & 0xF0) == 0xE0) {
        length = 3; value = first & 0x0F; minimum = 0x800;
    } else if ((first & 0xF8) == 0xF0) {
        length = 4; value = first & 0x07; minimum = 0x10000;
    } else {
        return 1;
    }

    if (remaining < length) return 1;
    for (size_t i = 1; i < length; i++) {
        if ((text[i] & 0xC0) != 0x80) return 1;
        value = (value << 6) | (text[i] & 0x3F);
    }
    if (value < minimum || value > 0x10FFFF || (value >= 0xD800 && value <= 0xDFFF)) return 1;

    *code_point = value;
    return length;
}

typedef struct {
    char* out;
    size_t out_size;
    size_t length;
} json_writer_t;

static void json_write(json_writer_t* writer, const char* text, size_t length) {
    // Only write what fits completely, but always keep counting.
    if (writer->out != NULL && writer->length < writer->out_size && length < writer->out_size - writer->length) {
        memcpy(writer->out + writer->length, text, length);
    }
    writer->length += length;
}

size_t util_json_escape(const char* text, char* out, size_t out_size) {
    json_writer_t writer = {.out = out_size > 0 ? out : NULL, .out_size = out_size};
    if (text == NULL) text = "";

    const unsigned char* bytes = (const unsigned char*) text;
    size_t remaining = strlen(text);
    while (remaining > 0) {
        uint32_t code_point;
        size_t consumed = utf8_decode(bytes, remaining, &code_point);

        switch (code_point) {
            case '"': json_write(&writer, "\\\"", 2); break;
            case '\\': json_write(&writer, "\\\\", 2); break;
            case '\b': json_write(&writer, "\\b", 2); break;
            case '\f': json_write(&writer, "\\f", 2); break;
            case '\n': json_write(&writer, "\\n", 2); break;
            case '\r': json_write(&writer, "\\r", 2); break;
            case '\t': json_write(&writer, "\\t", 2); break;
            default:
                if (code_point < 0x20) {
                    static const char hex[] = "0123456789abcdef";
                    char escaped[6] = {'\\', 'u', '0', '0', hex[code_point >> 4], hex[code_point & 0xf]};
                    json_write(&writer, escaped, sizeof(escaped));
                } else if (code_point == 0xFFFFFFFF || code_point == 0xFFFE || code_point == 0xFFFF) {
                    json_write(&writer, "\xEF\xBF\xBD", 3);
                } else {
                    json_write(&writer, (const char*) bytes, consumed);
                }
        }

        bytes += consumed;
        remaining -= consumed;
    }

    if (out_size > 0) {
        if (writer.length < out_size) {
            out[writer.length] = '\0';
        } else {
            out[0] = '\0';
        }
    }
    return writer.length;
}

util_param_status_t util_form_param(const char* data, size_t data_len, const char* name, char* out, size_t out_size) {
    if (data == NULL || name == NULL || out == NULL || out_size == 0) {
        return UTIL_PARAM_INVALID;
    }
    out[0] = '\0';

    int length = mg_get_var2(data, data_len, name, out, out_size, 0);
    if (length == -1) return UTIL_PARAM_MISSING;
    if (length < 0) return UTIL_PARAM_TOO_LONG;

    // A value like `%00` would silently truncate the string.
    if (strlen(out) != (size_t) length) {
        out[0] = '\0';
        return UTIL_PARAM_INVALID;
    }
    return UTIL_PARAM_OK;
}

util_param_status_t util_query_param(const struct mg_connection* conn, const char* name, char* out, size_t out_size) {
    const struct mg_request_info* info = mg_get_request_info(conn);
    if (info == NULL || info->query_string == NULL) {
        if (out != NULL && out_size > 0) out[0] = '\0';
        return UTIL_PARAM_MISSING;
    }
    return util_form_param(info->query_string, strlen(info->query_string), name, out, out_size);
}

util_body_status_t util_read_body(struct mg_connection* conn, size_t max_len, char** body, size_t* length) {
    if (conn == NULL || body == NULL || length == NULL) return UTIL_BODY_ERROR;
    *body = NULL;
    *length = 0;

    const struct mg_request_info* info = mg_get_request_info(conn);
    if (info == NULL) return UTIL_BODY_ERROR;
    // Negative if unknown (chunked), then the limit is enforced while reading.
    if (info->content_length > 0 && (uint64_t) info->content_length > max_len) {
        return UTIL_BODY_TOO_LARGE;
    }

    // Never start above max_len, so the limit also holds for small unknown-length bodies.
    size_t capacity = info->content_length > 0 ? (size_t) info->content_length : (max_len < 256 ? max_len : 256);
    char* buffer = malloc(capacity + 1);
    if (buffer == NULL) return UTIL_BODY_ERROR;

    size_t used = 0;
    for (;;) {
        if (used == capacity) {
            if (capacity >= max_len) {
                // Full: only OK if nothing more follows.
                char extra;
                int more = mg_read(conn, &extra, 1);
                if (more == 0) break;
                free(buffer);
                return more < 0 ? UTIL_BODY_ERROR : UTIL_BODY_TOO_LARGE;
            }
            size_t grown = capacity > max_len / 2 ? max_len : capacity * 2;
            char* resized = realloc(buffer, grown + 1);
            if (resized == NULL) {
                free(buffer);
                return UTIL_BODY_ERROR;
            }
            buffer = resized;
            capacity = grown;
        }

        int read = mg_read(conn, buffer + used, capacity - used);
        if (read < 0) {
            free(buffer);
            return UTIL_BODY_ERROR;
        }
        if (read == 0) break;
        used += (size_t) read;
    }

    // A client that stalls or stops early must not produce a partial body.
    if (info->content_length > 0 && used != (size_t) info->content_length) {
        free(buffer);
        return UTIL_BODY_ERROR;
    }

    buffer[used] = '\0';
    *body = buffer;
    *length = used;
    return UTIL_BODY_OK;
}

util_param_status_t util_get_cookie(const struct mg_connection* conn, const char* name, char* out, size_t out_size) {
    if (conn == NULL || name == NULL || out == NULL || out_size == 0) return UTIL_PARAM_INVALID;
    out[0] = '\0';

    const char* header = mg_get_header(conn, "Cookie");
    if (header == NULL) return UTIL_PARAM_MISSING;

    int length = mg_get_cookie(header, name, out, out_size);
    if (length == -1) return UTIL_PARAM_MISSING;
    if (length < 0) return UTIL_PARAM_TOO_LONG;
    return UTIL_PARAM_OK;
}

bool util_has_content_type(const struct mg_connection* conn, const char* type) {
    if (conn == NULL || type == NULL) return false;

    const char* header = mg_get_header(conn, "Content-Type");
    if (header == NULL) return false;

    while (*header == ' ' || *header == '\t') header++;
    size_t type_length = strlen(type);
    if (strncasecmp(header, type, type_length) != 0) return false;

    // Nothing may follow the media type except optional whitespace and parameters.
    const char* rest = header + type_length;
    while (*rest == ' ' || *rest == '\t') rest++;
    return *rest == '\0' || *rest == ';';
}
