#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../util.h"

static int failures = 0;

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
            failures++; \
        } \
    } while (0)

static void expect_escaped(const char* input, const char* expected) {
    char out[256];
    size_t length = util_json_escape(input, out, sizeof(out));
    if (strcmp(out, expected) != 0 || length != strlen(expected)) {
        fprintf(stderr, "escaping '%s': expected '%s', got '%s' (%zu)\n", input, expected, out, length);
        failures++;
    }
}

static void test_json_escape(void) {
    expect_escaped("", "");
    expect_escaped("plain text 123", "plain text 123");
    expect_escaped("say \"hi\"", "say \\\"hi\\\"");
    expect_escaped("back\\slash", "back\\\\slash");
    expect_escaped("a\nb\rc\td\be\ff", "a\\nb\\rc\\td\\be\\ff");
    expect_escaped("\x01\x1f", "\\u0001\\u001f");
    expect_escaped("</script>'&", "</script>'&");
    expect_escaped("\x7f", "\x7f");

    // Valid UTF-8 stays as it is.
    expect_escaped("caf\xc3\xa9 \xe2\x9c\x93 \xf0\x9f\x98\x80", "caf\xc3\xa9 \xe2\x9c\x93 \xf0\x9f\x98\x80");

    // Invalid UTF-8 is replaced by U+FFFD: stray continuation byte, truncated sequence,
    // overlong encoding, surrogate, out of range, and the noncharacters.
    expect_escaped("a\x80z", "a\xEF\xBF\xBDz");
    expect_escaped("a\xc3", "a\xEF\xBF\xBD");
    expect_escaped("\xc0\xaf", "\xEF\xBF\xBD\xEF\xBF\xBD");
    expect_escaped("\xed\xa0\x80", "\xEF\xBF\xBD\xEF\xBF\xBD\xEF\xBF\xBD");
    expect_escaped("\xf4\x90\x80\x80", "\xEF\xBF\xBD\xEF\xBF\xBD\xEF\xBF\xBD\xEF\xBF\xBD");
    expect_escaped("\xff", "\xEF\xBF\xBD");
    expect_escaped("\xef\xbf\xbe\xef\xbf\xbf", "\xEF\xBF\xBD\xEF\xBF\xBD");

    // NULL is treated as an empty string.
    char out[8] = "x";
    CHECK(util_json_escape(NULL, out, sizeof(out)) == 0);
    CHECK(out[0] == '\0');
}

static void test_json_escape_sizes(void) {
    // Returns the required length, also when nothing is written.
    CHECK(util_json_escape("a\"b", NULL, 0) == 4);
    CHECK(util_json_escape("\x01", NULL, 0) == 6);

    // Exactly fitting, one byte short, and a buffer with no room at all.
    char exact[6];
    CHECK(util_json_escape("a\"bc", exact, sizeof(exact)) == 5);
    CHECK(strcmp(exact, "a\\\"bc") == 0);

    char tight[5];
    CHECK(util_json_escape("a\"bc", tight, sizeof(tight)) == 5);
    CHECK(tight[0] == '\0');

    // A big escape followed by small characters must not leave a gap.
    char small[4];
    memset(small, 'x', sizeof(small));
    CHECK(util_json_escape("\x01zz", small, sizeof(small)) == 8);
    CHECK(small[0] == '\0');

    char one[1] = {'x'};
    CHECK(util_json_escape("abc", one, sizeof(one)) == 3);
    CHECK(one[0] == '\0');
}

static void test_form_param(void) {
    const char* form = "username=alice&password=p%40ss+word%26&empty=&nul=a%00b&long=0123456789&a=1&a=2";
    char out[16];

    CHECK(util_form_param(form, strlen(form), "username", out, sizeof(out)) == UTIL_PARAM_OK);
    CHECK(strcmp(out, "alice") == 0);
    CHECK(util_form_param(form, strlen(form), "password", out, sizeof(out)) == UTIL_PARAM_OK);
    CHECK(strcmp(out, "p@ss word&") == 0);
    CHECK(util_form_param(form, strlen(form), "empty", out, sizeof(out)) == UTIL_PARAM_OK);
    CHECK(strcmp(out, "") == 0);
    CHECK(util_form_param(form, strlen(form), "a", out, sizeof(out)) == UTIL_PARAM_OK);
    CHECK(strcmp(out, "1") == 0);

    CHECK(util_form_param(form, strlen(form), "missing", out, sizeof(out)) == UTIL_PARAM_MISSING);
    CHECK(out[0] == '\0');
    CHECK(util_form_param(form, strlen(form), "nul", out, sizeof(out)) == UTIL_PARAM_INVALID);
    CHECK(out[0] == '\0');

    char tiny[10];
    CHECK(util_form_param(form, strlen(form), "long", tiny, sizeof(tiny)) == UTIL_PARAM_TOO_LONG);
    CHECK(util_form_param(form, strlen(form), "long", out, sizeof(out)) == UTIL_PARAM_OK);

    // Respects the data length, even if more data follows in memory.
    CHECK(util_form_param(form, 14, "password", out, sizeof(out)) == UTIL_PARAM_MISSING);

    // Invalid arguments.
    CHECK(util_form_param(NULL, 0, "a", out, sizeof(out)) == UTIL_PARAM_INVALID);
    CHECK(util_form_param(form, strlen(form), NULL, out, sizeof(out)) == UTIL_PARAM_INVALID);
    CHECK(util_form_param(form, strlen(form), "a", NULL, 0) == UTIL_PARAM_INVALID);
    CHECK(util_form_param(form, strlen(form), "a", out, 0) == UTIL_PARAM_INVALID);
}

int main(void) {
    test_json_escape();
    test_json_escape_sizes();
    test_form_param();
    return failures > 0 ? 1 : 0;
}
